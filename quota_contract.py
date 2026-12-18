"""Validate the legacy /usage JSON shape observed in V0.0 and retain good data."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math


@dataclass(frozen=True)
class Bucket:
    window: str
    remaining_fraction: float
    resets_at: datetime | None


def parse_usage(payload):
    envelope = json.loads(payload)
    if envelope.get("status", "SUCCESS") != "SUCCESS":
        raise ValueError("Unsuccessful usage result")
    command = envelope.get("command")
    if command is not None:
        if command.get("name", "usage") != "usage":
            raise ValueError("Unexpected usage result")
        envelope = command["data"]
    data = envelope["groups"]
    if not isinstance(data, list) or not data:
        raise ValueError("Missing quota groups")
    groups = {}
    for group in data:
        title, buckets = group["name"], group["buckets"]
        if not isinstance(title, str) or not title.strip() or title in groups:
            raise ValueError("Invalid quota group")
        if not isinstance(buckets, list) or not buckets:
            raise ValueError("Missing quota buckets")
        new_buckets = []
        for row in buckets:
            fraction, window = row["remaining_fraction"], row["window"]
            if (type(fraction) not in (int, float) or not math.isfinite(fraction) or
                    not 0 <= fraction <= 1 or not isinstance(window, str) or not window.strip()):
                raise ValueError("Invalid quota reading")
            # AG 1.5.30 omits reset_time for some unused windows.
            reset = None
            if fraction != 1 or row.get("reset_time") is not None:
                reset = datetime.fromisoformat(row["reset_time"])
                if reset.tzinfo is None:
                    raise ValueError("Missing reset time zone")
            new_buckets.append(Bucket(window, fraction, reset))
        groups[title] = tuple(new_buckets)
    return groups


class QuotaState:
    def __init__(self, clock=lambda: datetime.now(timezone.utc)):
        self.status = "empty"
        self.groups = {}
        self.updated_at = None
        self.clock = clock

    def refresh(self, fetch):
        try:
            groups = parse_usage(fetch())
        except PermissionError:
            self.status = "signed_out"
        except TimeoutError:
            self.status = "timeout"
        except ConnectionError:
            self.status = "offline"
        except (ValueError, KeyError, TypeError, AttributeError):
            self.status = "unsupported_response"
        else:
            self.groups = groups
            self.updated_at = self.clock()
            self.status = "fresh"
            return True
        return False
