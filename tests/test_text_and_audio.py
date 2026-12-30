import pytest
from conftest import tone, tones_with_pauses

from services.audio import ffmpeg
from services.audio.chunking import plan_chunks
from services.stt.transcript import ChunkResult, Segment, merge_chunks, to_paragraphs, to_srt
from utils.errors import AudioError, BotError
from utils.text import chunk_text, decode_text, detect_language


def squash(text):
    return "".join(text.split())


@pytest.mark.parametrize("text", [
    "Hello world. " * 500,
    "नमस्ते दुनिया। यह एक लंबा वाक्य है॥ " * 300,
    "x" * 5000,
    "क्षत्रिय" * 700,
    "First paragraph.\n\nSecond one, with clauses; and more: done!\n" * 80,
])
def test_long_text_chunking_keeps_everything_in_order(text):
    chunks = chunk_text(text, 300, 800)
    assert squash("".join(chunks)) == squash(text)
    assert all(len(c) <= 300 and len(c.encode()) <= 800 for c in chunks)


def test_hard_split_does_not_orphan_vowel_signs():
    for chunk in chunk_text("की" * 400, 101):
        assert chunk.startswith("क")


def test_empty_and_punctuation_only_text():
    assert chunk_text("   \n ") == []
    assert chunk_text("... !!!") == []


def test_decode_and_language():
    assert decode_text("नमस्ते".encode("utf-8-sig")) == "नमस्ते"
    assert decode_text("hi".encode("utf-16")) == "hi"
    with pytest.raises(BotError):
        decode_text(b"\xff\x00\x81")
    assert detect_language("यह हिंदी है") == "hi"
    assert detect_language("This is English") == "en"


def test_audio_plan_covers_whole_recording():
    chunks = plan_chunks(1000, [(95, 97), (170, 172)], 100, overlap=2)
    assert chunks[0].keep_from == 0 and chunks[-1].keep_to == 1000
    assert all(a.keep_to == b.keep_from for a, b in zip(chunks, chunks[1:]))
    assert chunks[0].keep_to == 96          # cut at the pause, no overlap needed
    assert chunks[0].end == 96
    assert any(c.end > c.keep_to for c in chunks)   # forced cuts get overlap


def test_merge_orders_offsets_and_removes_overlap():
    chunks = plan_chunks(20, [], 10, overlap=2)
    results = [ChunkResult([Segment(1, 2, "one"), Segment(10.5, 11.5, "duplicate")]),
               ChunkResult([Segment(0, 1, "early duplicate"), Segment(2.5, 3.5, "two")])]
    merged = merge_chunks(chunks, results)
    assert [s.text for s in merged] == ["one", "two"]
    assert merged[1].start == pytest.approx(10.5)


def test_paragraphs_and_srt():
    segments = [Segment(0, 1, "Hello."), Segment(10, 3725.5, "Later.")]
    assert to_paragraphs(segments) == "Hello.\n\nLater."
    srt = to_srt(segments)
    assert "00:00:10,000 --> 01:02:05,500" in srt and srt.startswith("1\n")


async def test_merge_audio_preserves_duration(tmp_path):
    parts = [tone(tmp_path / f"{i}.flac", 1, 300 + i * 100) for i in range(4)]
    for fmt in ("mp3", "wav", "ogg"):
        out = tmp_path / fmt
        out.mkdir()
        files = await ffmpeg.merge(parts, out, fmt, 10_000_000, 60)
        assert len(files) == 1
        assert await ffmpeg.probe_duration(files[0]) == pytest.approx(4, abs=0.2)


async def test_oversized_output_is_split_not_cut(tmp_path):
    parts = [tone(tmp_path / f"{i}.flac", 5) for i in range(4)]
    out = tmp_path / "out"
    out.mkdir()
    files = await ffmpeg.merge(parts, out, "mp3", 60_000, 60)
    assert len(files) > 1
    total = sum([await ffmpeg.probe_duration(f) for f in files])
    assert total == pytest.approx(20, abs=0.5)
    assert all(f.stat().st_size <= 60_000 for f in files)


async def test_silence_detection(tmp_path):
    audio = tones_with_pauses(tmp_path / "a.wav", 3)
    assert len(await ffmpeg.detect_silences(audio, 60)) >= 2


async def test_invalid_and_playlist_files_are_rejected(tmp_path):
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not audio at all")
    playlist = tmp_path / "evil.mp3"
    playlist.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n")
    for path in (junk, playlist):
        with pytest.raises(AudioError):
            await ffmpeg.probe_duration(path)
