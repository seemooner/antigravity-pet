"""Consume fresh quota transitions once, independently of delivery policy."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from quota_card_state import QuotaSnapshot, project_quota_card


@dataclass
class Cycle:
    remaining: float
    bound_reset_utc: datetime | None
    cycle_seq: int = 0
    low_alerted_cycle: int = -1
    reset_alerted_cycle: int = -1

    def __post_init__(self):
        self.was_below_half = self.remaining <= .50

    def advance(self, value, reset):
        previous = self.remaining
        self.remaining = value
        recovered = self.was_below_half and value >= .95
        if value <= .50:
            self.was_below_half = True
        elif value >= .95:
            self.was_below_half = False
        if reset is None:
            moved = recovered
        elif self.bound_reset_utc is None:
            self.bound_reset_utc = reset
            moved = False
        else:
            moved = reset - self.bound_reset_utc >= timedelta(seconds=120)
        if moved:
            self.cycle_seq += 1
            self.was_below_half = value <= .50
            self.bound_reset_utc = reset
            if recovered:
                self.reset_alerted_cycle = self.cycle_seq
                return "reset"
        if previous > .20 >= value and self.low_alerted_cycle != self.cycle_seq:
            self.low_alerted_cycle = self.cycle_seq
            return "low"


class QuotaAlerts:
    def __init__(self):
        self.group = None
        self.windows = {}

    def select(self, group):
        if group != self.group:
            self.windows.clear()
            self.group = group

    def consume(self, client, preferred, *, live_quota=True):
        if not live_quota or client.busy or client.state.status != "fresh":
            return None
        state = client.state
        history = {name for snap in client.history for name in snap.groups}
        if preferred not in state.groups and preferred not in history:
            preferred = next((g for g in state.groups if "gemini" in g.casefold()), None)
        card = project_quota_card(
            refresh_status="fresh", latest_success=QuotaSnapshot(state.updated_at, state.groups),
            selected_group=preferred, history_groups=history, now=datetime.now(timezone.utc))
        self.select(card.selected_group)
        current = {}
        alerts = {"low": [], "reset": []}
        for bucket in card.selected.buckets if card.selected else ():
            name, value = bucket.window, bucket.remaining_fraction
            reset = bucket.resets_at.astimezone(timezone.utc) if bucket.resets_at else None
            cycle = self.windows.get(name)
            if cycle is None:
                cycle = Cycle(value, reset)
            elif event := cycle.advance(value, reset):
                alerts[event].append(name)
            current[name] = cycle
        self.windows = current
        if alerts["low"]:
            return "、".join(alerts["low"]) + " 额度剩余不多啦。"
        if alerts["reset"]:
            return "、".join(alerts["reset"]) + " 额度已恢复。"
