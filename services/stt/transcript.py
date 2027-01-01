"""Merge chunk results and render TXT / SRT."""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

from services.audio.chunking import AudioChunk


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class ChunkResult:
    segments: list[Segment]
    language: str = ""
    timestamps: bool = True


def merge_chunks(chunks: list[AudioChunk], results: list[ChunkResult]) -> list[Segment]:
    """Chronological merge. Times become absolute; overlap duplicates are dropped."""
    merged: list[Segment] = []
    for i, (chunk, result) in enumerate(sorted(zip(chunks, results), key=lambda p: p[0].index)):
        last = i == len(chunks) - 1
        for seg in result.segments:
            start, end = chunk.start + seg.start, min(chunk.start + seg.end, chunk.end)
            middle = (start + end) / 2
            if result.timestamps and (middle < chunk.keep_from or (not last and middle >= chunk.keep_to)):
                continue
            if seg.text.strip():
                merged.append(Segment(start, max(start, end), seg.text.strip()))
    return merged


def to_paragraphs(segments: list[Segment], gap: float = 2.0, max_sentences: int = 5) -> str:
    punctuated = sum(bool(re.search(r"[.!?।॥]", s.text)) for s in segments)
    if len(segments) > 3 and punctuated < len(segments) * 0.3:
        # Songs and poems have no sentences: keep one line per phrase, blank line at pauses.
        lines = [segments[0].text]
        for before, seg in zip(segments, segments[1:]):
            lines.append(("\n\n" if seg.start - before.end >= gap else "\n") + seg.text)
        return "".join(lines)
    paragraphs, current, sentences, previous_end = [], [], 0, None
    for seg in segments:
        if current and (seg.start - previous_end >= gap or sentences >= max_sentences or len(" ".join(current)) > 900):
            paragraphs.append(" ".join(current))
            current, sentences = [], 0
        current.append(seg.text)
        sentences += len(re.findall(r"[.!?।॥](?:\s|$)", seg.text))
        previous_end = seg.end
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


_SOUND_TAGS = re.compile(r"[\[(][^\])]*(?:music|applause|instrumental|संगीत)[^\])]*[\])]|[♪♫🎵🎶]+", re.I)


# Typical Whisper inventions during instrumental parts.
_VIDEO_PHRASES = re.compile(r"thanks? (you )?for watching|subscribe to|subtitles? by|amara\.org", re.I)


def to_lyrics(segments: list[Segment], stanza_gap: float = 2.5) -> str:
    """Only the sung words: one line per phrase, a blank line at musical breaks."""
    text, previous_end = "", None
    for seg in segments:
        lines = [x.strip(" -") for x in re.split(r"(?<=[.!?।॥])\s+", _SOUND_TAGS.sub("", seg.text))]
        lines = [x for x in lines if any(c.isalnum() for c in x) and not _VIDEO_PHRASES.search(x)]
        if not lines:
            continue
        if text:
            text += "\n\n" if seg.start - previous_end >= stanza_gap else "\n"
        text += "\n".join(lines)
        previous_end = seg.end
    return text


def _stamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def to_srt(segments: list[Segment]) -> str:
    blocks = []
    for seg in segments:
        # Long segments become several subtitles with proportional timing.
        lines = textwrap.wrap(seg.text, 84, break_long_words=False) or [seg.text]
        total = sum(len(x) for x in lines)
        start = seg.start
        for line in lines:
            end = start + (seg.end - seg.start) * len(line) / total
            blocks.append(f"{len(blocks) + 1}\n{_stamp(start)} --> {_stamp(end)}\n{line}\n")
            start = end
    return "\n".join(blocks)
