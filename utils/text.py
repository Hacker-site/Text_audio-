"""Order-preserving text chunking and TXT decoding."""
from __future__ import annotations

import codecs
import re
import unicodedata

from utils.errors import BotError

# Split points from most to least natural. Each pattern keeps the delimiter on the left part.
_SPLITTERS = (
    re.compile(r"(?<=\n)\s*\n"),                          # paragraphs
    re.compile(r"\n"),                                    # lines
    re.compile(r"(?<=[.!?।॥…])[\"'”’)\]]*\s+|(?<=[。！？])"),  # sentences
    re.compile(r"(?<=[,;:—–])\s+|(?<=[，；：])"),            # clauses
    re.compile(r"\s+"),                                   # words
)


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "")
    # Drop control characters; keep newlines, tabs and joiners used by Indic scripts.
    text = "".join(c for c in text if c in "\n\t\u200c\u200d" or unicodedata.category(c) not in {"Cc", "Cs"})
    return text.strip()


def decode_text(data: bytes) -> str:
    try:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BotError("bad_encoding") from exc
    if "\x00" in text:
        raise BotError("bad_encoding")
    return text


def _fits(text: str, max_chars: int, max_bytes: int | None) -> bool:
    return len(text) <= max_chars and (max_bytes is None or len(text.encode("utf-8")) <= max_bytes)


def _hard_split(text: str, max_chars: int, max_bytes: int | None) -> list[str]:
    """Last resort for a single huge token; never separates a letter from its matras."""
    parts, current = [], ""
    clusters: list[str] = []
    for ch in text:
        if clusters and (unicodedata.category(ch).startswith("M") or ch in "\u200c\u200d"
                         or clusters[-1][-1] in "\u094d\u200d"):
            clusters[-1] += ch
        else:
            clusters.append(ch)
    for cluster in clusters:
        pieces = [cluster] if _fits(cluster, max_chars, max_bytes) else list(cluster)
        for piece in pieces:
            if current and not _fits(current + piece, max_chars, max_bytes):
                parts.append(current)
                current = ""
            current += piece
    if current:
        parts.append(current)
    return parts


def _atoms(text: str, max_chars: int, max_bytes: int | None, level: int = 0) -> list[str]:
    """Break text into pieces that each fit; ''.join(result) == text."""
    if _fits(text, max_chars, max_bytes):
        return [text]
    if level >= len(_SPLITTERS):
        return _hard_split(text, max_chars, max_bytes)
    pieces, start = [], 0
    for match in _SPLITTERS[level].finditer(text):
        if match.end() > start:
            pieces.append(text[start:match.end()])
            start = match.end()
    if start < len(text):
        pieces.append(text[start:])
    if len(pieces) == 1:
        return _atoms(text, max_chars, max_bytes, level + 1)
    return [a for p in pieces for a in _atoms(p, max_chars, max_bytes, level + 1)]


def chunk_text(text: str, max_chars: int = 2500, max_bytes: int | None = None) -> list[str]:
    """Split text into ordered chunks without losing anything except edge whitespace."""
    text = clean_text(text)
    if not text:
        return []
    chunks, current = [], ""
    for atom in _atoms(text, max_chars, max_bytes):
        if current and not _fits((current + atom).strip(), max_chars, max_bytes):
            chunks.append(current.strip())
            current = ""
        current += atom
    if current.strip():
        chunks.append(current.strip())
    # Chunks without a letter or digit make no sound and make some TTS services fail.
    return [c for c in chunks if any(ch.isalnum() for ch in c)]


_SCRIPTS = {
    "hi": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "gu": (0x0A80, 0x0AFF), "pa": (0x0A00, 0x0A7F),
    "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F), "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F),
    "ur": (0x0600, 0x06FF), "ru": (0x0400, 0x04FF), "ja": (0x3040, 0x30FF), "zh": (0x4E00, 0x9FFF),
}


def detect_language(text: str) -> str:
    """Script-based guess used to pick a voice when the user chose 'auto'."""
    sample = text[:5000]
    letters = sum(c.isalpha() for c in sample) or 1
    counts = {lang: sum(lo <= ord(c) <= hi for c in sample) for lang, (lo, hi) in _SCRIPTS.items()}
    lang, count = max(counts.items(), key=lambda kv: kv[1])
    # Hinglish text with some Devanagari should still use a Hindi voice.
    return lang if count / letters >= 0.25 else "en"
