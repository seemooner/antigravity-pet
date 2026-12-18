"""Single-threaded tap feedback and manual star-dial policy; no Qt or timers."""
from collections.abc import Callable, Collection

from action_state import Action, ActionState, Phase


_COMBO_MS = 4000
_REGULAR_TRACKS = ("pat", "happy", "tail_glance")


def _is_tap_playback(state: ActionState) -> bool:
    return state.action == Action.INTERACTION and state.phase == Phase.PLAYING


def _track_or_idle(track: str, available_tracks: Collection[str]) -> str:
    return track if track in available_tracks else "idle"


class GesturePolicy:
    """Use one policy per ActionMachine, with the same monotonic ms clock."""

    def __init__(self, *, clock: Callable[[], int]):
        self._clock = clock
        self._last_gesture_id = 0
        self._recent_taps: list[int] = []
        self._next_regular = 0
        self._pending: tuple[int, str] | None = None

    def on_release(self, gesture_id: int | None, *, accepted: bool,
                   state: ActionState) -> None:
        """Report release() and its immediate update() snapshot in event order."""
        if not accepted or gesture_id is None or gesture_id <= self._last_gesture_id:
            return
        self._last_gesture_id = gesture_id
        if not _is_tap_playback(state):
            self.cancel_feedback()
            return

        now = self._clock()
        self._recent_taps = [t for t in self._recent_taps if now - t <= _COMBO_MS]
        self._recent_taps.append(now)
        if len(self._recent_taps) == 3:
            self._recent_taps.clear()
            track = "shy"
        else:
            track = _REGULAR_TRACKS[self._next_regular]
            self._next_regular = (self._next_regular + 1) % len(_REGULAR_TRACKS)
        self._pending = (state.animation_id, track)

    def take_feedback(self, state: ActionState,
                      available_tracks: Collection[str]) -> str | None:
        """Consume one request, only if the current snapshot still owns it."""
        if self._pending is None:
            return None
        animation_id, track = self._pending
        if state.animation_id < animation_id:
            return None  # An old snapshot cannot discard a newer request.
        self._pending = None
        if state.animation_id != animation_id or not _is_tap_playback(state):
            return None
        return _track_or_idle(track, available_tracks)

    def cancel_feedback(self) -> None:
        """Discard a waiting request upon lift/drag; keep confirmed tap history."""
        self._pending = None

    def request_star_dial(self, state: ActionState,
                          available_tracks: Collection[str], *, manual: bool) -> str | None:
        """Request quota playback only for manual queries while truly idle."""
        if not manual or state.action != Action.IDLE or state.phase != Phase.IDLE:
            return None
        return _track_or_idle("quota", available_tracks)
