"""Single-threaded desktop-pet action logic; no Qt, assets or real timers."""
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic_ns


Point = tuple[float, float]
HOLD_MS = 180


class Action(StrEnum):
    IDLE = "idle"
    INTERACTION = "interaction"
    STAR_DIAL = "star_dial"
    LIFT = "lift"
    HOVER = "hover"
    LAND = "land"


class Phase(StrEnum):
    IDLE = "idle"
    ARMED = "armed"
    PLAYING = "playing"
    LIFTING = "lifting"
    HOVERING = "hovering"
    LANDING = "landing"


@dataclass(frozen=True, slots=True)
class ActionState:
    action: Action
    phase: Phase
    progress: float
    animation_id: int
    land_from_lift_progress: float | None = None


def _now_ms() -> int:
    return monotonic_ns() // 1_000_000


class ActionMachine:
    """Call on the UI thread. Coordinates and drag threshold use the same units.

    The injected clock returns monotonic integer milliseconds. A press returns
    a gesture ID for move/release; finish_playback uses a separate animation ID.
    One recurring update() is enough; no per-gesture callbacks are necessary.
    """

    def __init__(self, *, drag_threshold: float, clock: Callable[[], int] = _now_ms,
                 lift_ms: int = 150, land_ms: int = 180, interaction_ms: int = 350):
        if drag_threshold < 0 or min(lift_ms, land_ms, interaction_ms) <= 0:
            raise ValueError("drag threshold must be non-negative and durations positive")
        self._clock = clock
        self._threshold_sq = drag_threshold ** 2
        self._lift_ms = lift_ms
        self._land_ms = land_ms
        self._interaction_ms = interaction_ms
        self._gesture = None
        self._gesture_serial = 0
        self._animation = 0
        self._begin(Action.IDLE, Phase.IDLE, clock())

    def _begin(self, action: Action, phase: Phase, now: int, duration: int = 0,
               *, land_from: float | None = None) -> None:
        self._action = action
        self._phase = phase
        self._started = now
        self._duration = duration
        self._land_from = land_from
        self._animation += 1

    def _lift(self, now: int) -> None:
        self._begin(Action.LIFT, Phase.LIFTING, now, self._lift_ms)

    def _advance(self, now: int) -> None:
        end = self._started + self._duration
        if self._phase == Phase.ARMED and now >= end:
            self._lift(end)
            end = self._started + self._duration
        if not self._duration or now < end:
            return
        if self._action == Action.LIFT:
            self._begin(Action.HOVER, Phase.HOVERING, end)
        elif self._phase in (Phase.LANDING, Phase.PLAYING):
            self._begin(Action.IDLE, Phase.IDLE, end)

    def _progress(self, now: int) -> float:
        if self._duration:
            return max(0.0, min(1.0, (now - self._started) / self._duration))
        return 1.0 if self._action == Action.HOVER else 0.0

    @property
    def deadline_ms(self):
        return self._started + self._duration if self._duration else None

    def update(self) -> ActionState:
        """Advance to the clock and return an immutable render snapshot."""
        now = self._clock()
        self._advance(now)
        return ActionState(self._action, self._phase, self._progress(now),
                           self._animation, self._land_from)

    def press(self, position: Point) -> int | None:
        """Start an input round; ignore duplicate downs until it is released."""
        if self._gesture is not None:
            return None
        now = self._clock()
        self._advance(now)
        self._gesture_serial += 1
        self._gesture = self._gesture_serial
        self._origin = position
        if self._action in (Action.STAR_DIAL, Action.LAND):
            self._lift(now)
        else:
            self._begin(Action.IDLE, Phase.ARMED, now, HOLD_MS)
        return self._gesture

    def _move_at(self, position: Point, now: int) -> None:
        if self._phase == Phase.ARMED:
            dx = position[0] - self._origin[0]
            dy = position[1] - self._origin[1]
            if dx * dx + dy * dy >= self._threshold_sq:
                self._lift(now)

    def move(self, gesture: int | None, position: Point) -> bool:
        if gesture is None or gesture != self._gesture:
            return False
        now = self._clock()
        self._advance(now)
        self._move_at(position, now)
        return True

    def release(self, gesture: int | None, position: Point | None = None, *, docking=False) -> bool:
        """End this input round; final coordinates cover a coalesced last move."""
        if gesture is None or gesture != self._gesture:
            return False
        now = self._clock()
        self._advance(now)
        if position is not None:
            self._move_at(position, now)
        self._gesture = None
        if self._phase == Phase.ARMED:
            self._begin(Action.INTERACTION, Phase.PLAYING, now, self._interaction_ms)
        else:
            self._begin(Action.LAND, Phase.LANDING, now, min(90,self._land_ms) if docking else self._land_ms,
                        land_from=self._progress(now))
        return True

    def play_star_dial(self, duration_ms: int) -> int | None:
        """Start a star-dial one-shot from idle and return its animation ID."""
        return self._play_once(Action.STAR_DIAL, duration_ms)

    def play_interaction(self, duration_ms: int) -> int | None:
        """Start a manually selected animation with normal drag priority."""
        return self._play_once(Action.INTERACTION, duration_ms)

    def set_interaction_duration(self, animation_id: int, duration_ms: int) -> bool:
        """Bind the chosen tap feedback's source duration to the accepted release."""
        if duration_ms <= 0:
            raise ValueError("animation duration must be positive")
        state = self.update()
        if (state.animation_id != animation_id or state.action != Action.INTERACTION
                or state.phase != Phase.PLAYING):
            return False
        self._duration = duration_ms
        return True

    def _play_once(self, action: Action, duration_ms: int) -> int | None:
        if duration_ms <= 0:
            raise ValueError("animation duration must be positive")
        now = self._clock()
        self._advance(now)
        if self._phase != Phase.IDLE:
            return None
        self._begin(action, Phase.PLAYING, now, duration_ms)
        return self._animation

    def finish_playback(self, animation_id: int) -> bool:
        """Optionally end the currently playing one-shot; reject old signals."""
        if animation_id != self._animation or self._phase != Phase.PLAYING:
            return False
        now = self._clock()
        self._advance(now)
        if animation_id != self._animation:
            return False
        self._begin(Action.IDLE, Phase.IDLE, now)
        return True
