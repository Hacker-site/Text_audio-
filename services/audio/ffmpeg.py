"""FFmpeg wrappers. No shell is used; inputs are restricted to local files."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from utils.errors import AudioError

# Only plain local files: blocks playlist tricks that read URLs or other files.
_SAFE_INPUT = ["-protocol_whitelist", "file,pipe"]
_BLOCKED_FORMATS = {"hls", "concat", "dash", "applehttp", "tty", "image2", "lavfi"}


async def _run(args: list[str], timeout: int) -> tuple[bytes, bytes]:
    try:
        process = await asyncio.create_subprocess_exec(
            *args, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError as exc:
        raise AudioError("ffmpeg", f"{args[0]} is not installed") from exc
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError as exc:
        raise AudioError("job_timeout", f"{args[0]} timed out") from exc
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        raise AudioError("ffmpeg", err.decode("utf-8", "replace")[-800:])
    return out, err


async def _ffmpeg(args: list[str], timeout: int) -> bytes:
    _, err = await _run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *args], timeout)
    return err


async def probe_duration(path: Path, timeout: int = 120) -> float:
    """Validate that a file holds audio and return its length in seconds."""
    try:
        out, _ = await _run(
            ["ffprobe", "-v", "error", *_SAFE_INPUT, "-show_entries",
             "format=duration,format_name:stream=codec_type", "-of", "json", str(path)], timeout)
    except AudioError as exc:
        raise AudioError("invalid_audio", str(exc)) from exc
    info = json.loads(out or b"{}")
    fmt = info.get("format", {})
    if _BLOCKED_FORMATS & set(fmt.get("format_name", "").split(",")):
        raise AudioError("unsupported_format")
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        raise AudioError("invalid_audio")
    try:
        duration = float(fmt.get("duration", 0))
    except ValueError:
        duration = 0.0
    return duration


# Cut rumble and bass drum, and lift quiet singing.
SONG_FILTER = "highpass=f=100,dynaudnorm=f=250:g=15"


async def normalize_for_stt(source: Path, target: Path, timeout: int, audio_filter: str = "") -> float:
    """Convert anything to 16 kHz mono FLAC and return the exact duration."""
    await probe_duration(source)
    try:
        await _ffmpeg([*_SAFE_INPUT, "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "1",
                       "-ar", "16000", *(["-af", audio_filter] if audio_filter else []),
                       "-c:a", "flac", str(target)], timeout)
    except AudioError as exc:
        raise AudioError("invalid_audio" if exc.code == "ffmpeg" else exc.code, str(exc)) from exc
    duration = await probe_duration(target)
    if duration <= 0:
        raise AudioError("invalid_audio")
    return duration


async def detect_silences(path: Path, timeout: int, noise_db: int = -35,
                          min_silence: float = 0.4) -> list[tuple[float, float]]:
    err = await _ffmpeg([*_SAFE_INPUT, "-i", str(path), "-af",
                         f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"], timeout)
    text = err.decode("utf-8", "replace")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", text)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", text)]
    return [(max(0.0, s), e) for s, e in zip(starts, ends)]


async def extract_segment(source: Path, target: Path, start: float, end: float, timeout: int) -> None:
    await _ffmpeg([*_SAFE_INPUT, "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(source),
                   "-c:a", "flac", str(target)], timeout)


async def to_segment(source: Path, target: Path, timeout: int) -> None:
    """Normalise one TTS chunk so all chunks can be joined without gaps or speed changes."""
    await _ffmpeg([*_SAFE_INPUT, "-i", str(source), "-ac", "1", "-ar", "24000",
                   "-c:a", "flac", str(target)], timeout)


_ENCODERS = {
    "mp3": ["-c:a", "libmp3lame", "-b:a", "64k"],
    "wav": ["-c:a", "pcm_s16le"],
    "ogg": ["-c:a", "libopus", "-b:a", "48k"],
}
# Approximate output size, used to split results that exceed the upload limit.
BYTES_PER_SECOND = {"mp3": 8_200, "wav": 48_100, "ogg": 7_500}


async def merge(segments: list[Path], out_dir: Path, fmt: str, max_bytes: int, timeout: int) -> list[Path]:
    """Join segments in list order and return one file, or numbered parts if too large."""
    if not segments:
        raise AudioError("ffmpeg", "nothing to merge")
    listing = out_dir / "concat.txt"
    listing.write_text("".join(f"file '{_quote(p)}'\n" for p in segments), encoding="utf-8")
    base = ["-f", "concat", "-safe", "0", *_SAFE_INPUT, "-i", str(listing), *_ENCODERS[fmt]]

    total = 0.0
    for segment in segments:
        total += await probe_duration(segment)
    part_seconds = max(1, int(max_bytes * 0.9 / BYTES_PER_SECOND[fmt]))
    if total <= part_seconds:
        target = out_dir / f"output.{fmt}"
        await _ffmpeg([*base, str(target)], timeout)
        outputs = [target]
    else:
        for old in out_dir.glob(f"part_*.{fmt}"):
            old.unlink()
        await _ffmpeg([*base, "-f", "segment", "-segment_time", str(part_seconds),
                       "-reset_timestamps", "1", str(out_dir / f"part_%03d.{fmt}")], timeout)
        outputs = sorted(out_dir.glob(f"part_*.{fmt}"))
    if any(p.stat().st_size > max_bytes for p in outputs):
        raise AudioError("ffmpeg", "an output part exceeds the upload limit")
    return outputs


def _quote(path: Path) -> str:
    return str(path.resolve()).replace("'", "'\\''")
