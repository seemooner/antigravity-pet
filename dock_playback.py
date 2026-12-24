"""Presentation of the measured edge tracks. Policy supplies dock and peek requests."""
from dataclasses import dataclass


SIDES = ("left", "right")
SLIDE_MS = 330
FRAME_COUNT = {"enter": 21, "peek": 78}
EXTEND_END = 20
RETURN_START = 53


def supports_docking(tracks, sides=SIDES):
    return all((track := tracks.get(f"edge_{phase}_{side}")) is not None
               and len(track.frames) == count
               for side in sides for phase, count in FRAME_COUNT.items())


@dataclass(frozen=True)
class DockFrame:
    track: str
    index: int
    phase: str
    slide: float = 0.0


class DockPlayback:
    def __init__(self, side, now_ms):
        if side not in SIDES:
            raise ValueError(f"Invalid dock side: {side}")
        self.side = side
        self.started = now_ms
        self.peek_started = None

    def request_peek(self, tracks, now_ms):
        if self.sample(tracks, now_ms).phase != "rest":
            return False
        self.peek_started = now_ms
        return True

    def sample(self, tracks, now_ms):
        enter = f"edge_enter_{self.side}"
        peek = f"edge_peek_{self.side}"
        elapsed = max(0, now_ms - self.started)
        if getattr(self,"compact",False):
            elapsed *= 2.5
            if elapsed>=SLIDE_MS:
                elapsed += tracks[enter].ends[-1]
            elapsed=int(elapsed)
        if elapsed < SLIDE_MS:
            progress = elapsed / SLIDE_MS
            shift = progress * progress * (3 - 2 * progress)
            index = tracks["idle"].frame_at(elapsed, loop=True)
            return DockFrame("idle", index, "slide", shift)
        elapsed -= SLIDE_MS
        if elapsed < tracks[enter].ends[-1]:
            return DockFrame(enter, tracks[enter].frame_at(elapsed), "enter")
        if self.peek_started is not None:
            elapsed = max(0, now_ms - self.peek_started)
            if elapsed < tracks[peek].ends[-1]:
                index = tracks[peek].frame_at(elapsed)
                phase = "extend" if index <= EXTEND_END else "peek"
                if index >= RETURN_START:
                    phase = "return"
                return DockFrame(peek, index, phase)
        return DockFrame(enter, FRAME_COUNT["enter"] - 1, "rest")
