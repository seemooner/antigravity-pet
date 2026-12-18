"""Single-threaded edge-dock policy, independent of the player and window."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from random import randint as random_int
from time import monotonic_ns
from typing import Literal


Side = Literal["left", "right"]
MIN_WAIT_MS = 8_000
MAX_WAIT_MS = 18_000


class DockPhase(StrEnum):
    IDLE = "idle"
    ENTER = "enter"
    WAIT = "wait"
    PEEK = "peek"
    RETRACT = "retract"


class PlaybackIntent(StrEnum):
    DESKTOP_IDLE = "desktop_idle"
    PLAY_ENTER = "play_enter"
    HOLD_DOCKED = "hold_docked"
    PEEK_OUT = "peek_out"
    RETRACT = "retract"


@dataclass(frozen=True, slots=True)
class DockRequest:
    sequence: int
    phase: DockPhase
    side: Side | None
    track: str
    intent: PlaybackIntent


def _now_ms() -> int:
    return monotonic_ns() // 1_000_000


class EdgeDockPolicy:
    def __init__(
        self,
        tracks: Iterable[str],
        *,
        clock: Callable[[], int] = _now_ms,
        randint: Callable[[int, int], int] = random_int,
    ) -> None:
        self._tracks = frozenset(tracks)
        self._clock = clock
        self._randint = randint
        self._current = DockRequest(
            0, DockPhase.IDLE, None, "idle", PlaybackIntent.DESKTOP_IDLE
        )
        self._due_at_ms: int | None = None
        self._quota_active = False

    @property
    def current(self) -> DockRequest:
        return self._current

    @property
    def side(self) -> Side | None:
        return self.current.side

    @property
    def phase(self) -> DockPhase:
        return self.current.phase

    @property
    def due_at_ms(self) -> int | None:
        return self._due_at_ms

    def _emit(
        self, phase: DockPhase, side: Side | None, track: str, intent: PlaybackIntent
    ) -> DockRequest:
        self._due_at_ms = None
        self._current = DockRequest(self.current.sequence + 1, phase, side, track, intent)
        return self.current

    def _has_side(self, side: Side) -> bool:
        return f"edge_enter_{side}" in self._tracks and f"edge_peek_{side}" in self._tracks

    def _idle(self) -> DockRequest:
        self._quota_active = False
        return self._emit(DockPhase.IDLE, None, "idle", PlaybackIntent.DESKTOP_IDLE)

    def dock(self, side: Side) -> DockRequest:
        """Commit a new dock operation. Call for docking events, not for hover."""
        if side not in ("left", "right"):
            raise ValueError(f"unsupported dock side: {side!r}")
        if not self._has_side(side):
            return self._idle()
        self._quota_active = False
        return self._emit(
            DockPhase.ENTER, side, f"edge_enter_{side}", PlaybackIntent.PLAY_ENTER
        )

    def set_available_tracks(self, tracks: Iterable[str]) -> DockRequest | None:
        self._tracks = frozenset(tracks)
        side = self.side
        if side is not None and not self._has_side(side):
            return self._idle()
        return None

    def _arm_wait(self) -> None:
        if self.phase == DockPhase.WAIT and not self._quota_active:
            delay = self._randint(MIN_WAIT_MS, MAX_WAIT_MS)
            if not MIN_WAIT_MS <= delay <= MAX_WAIT_MS:
                raise ValueError("random wait was outside 8000–18000 ms")
            self._due_at_ms = self._clock() + delay

    def _wait(self, side: Side) -> DockRequest:
        request = self._emit(
            DockPhase.WAIT, side, f"edge_enter_{side}", PlaybackIntent.HOLD_DOCKED
        )
        self._arm_wait()
        return request

    def request_peek(self) -> DockRequest | None:
        """Explicit request, separate from clicking or moving over quota."""
        side = self.side
        if self.phase != DockPhase.WAIT or side is None:
            return None
        return self._emit(
            DockPhase.PEEK, side, f"edge_peek_{side}", PlaybackIntent.PEEK_OUT
        )

    def update(self) -> DockRequest | None:
        due_at = self._due_at_ms
        if due_at is not None and self._clock() >= due_at:
            return self.request_peek()
        return None

    def playback_finished(self, sequence: int) -> DockRequest | None:
        side = self.side
        if side is None or sequence != self.current.sequence:
            return None
        if self.phase in (DockPhase.ENTER, DockPhase.RETRACT):
            return self._wait(side)
        if self.phase == DockPhase.PEEK:
            return self._emit(
                DockPhase.RETRACT, side, f"edge_peek_{side}", PlaybackIntent.RETRACT
            )
        return None

    def set_quota_active(self, active: bool) -> None:
        """Set the aggregate hover/dialog flag. Never start a motion."""
        if self._quota_active == active:
            return
        self._quota_active = active
        if active:
            self._due_at_ms = None
        else:
            self._arm_wait()

    def quota_click(self) -> bool:
        """Return whether the docked UI can open quota details in place."""
        if self.phase in (DockPhase.WAIT, DockPhase.PEEK, DockPhase.RETRACT):
            self.set_quota_active(True)
            return True
        return False

    def cancel(self) -> DockRequest | None:
        if self.phase == DockPhase.IDLE:
            return None
        return self._idle()

    def start_drag(self) -> DockRequest | None:
        return self.cancel()

    def geometry_changed(self) -> DockRequest | None:
        return self.cancel()
