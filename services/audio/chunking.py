"""Plan where to cut long recordings."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AudioChunk:
    index: int
    start: float       # extraction range
    end: float
    keep_from: float   # transcript owned by this chunk
    keep_to: float


def plan_chunks(duration: float, silences: list[tuple[float, float]], target: float,
                overlap: float = 0.0) -> list[AudioChunk]:
    """Cut at a pause in the last 40% of each window, else at the window edge.

    Owned ranges are contiguous and cover the whole recording. `overlap` is added
    only at forced cuts, and needs a provider that returns timestamps.
    """
    if duration <= 0:
        return []
    cuts: list[tuple[float, bool]] = [(0.0, False)]
    pos = 0.0
    while duration - pos > target:
        window_start, window_end = pos + target * 0.6, pos + target
        candidates = [(s + e) / 2 for s, e in silences if window_start <= (s + e) / 2 <= window_end]
        cut, forced = (max(candidates), False) if candidates else (window_end, True)
        cuts.append((cut, forced))
        pos = cut
    cuts.append((duration, False))

    chunks = []
    for i, ((start, start_forced), (end, end_forced)) in enumerate(zip(cuts, cuts[1:])):
        chunks.append(AudioChunk(
            index=i,
            start=max(0.0, start - (overlap if start_forced else 0.0)),
            end=min(duration, end + (overlap if end_forced else 0.0)),
            keep_from=start, keep_to=end))
    return chunks
