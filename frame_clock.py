"""Convert a source frame boundary to the next monotonic playback delay."""
from math import ceil


def next_delay(ends, index, elapsed, *, loop=False, start=0, blend_ms=0):
    total = ends[-1]
    remaining = ends[index] - (elapsed % total if loop else elapsed)
    if start or blend_ms:
        # Entry.sample and interrupted landings compress a suffix into the clock.
        remaining *= (total - blend_ms) / max(1, total - start)
    return max(1, ceil(remaining - 1e-8))
