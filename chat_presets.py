"""Plaintext provider presets. Credentials never belong in this schema."""
from dataclasses import asdict, dataclass
import json
from urllib.parse import urlsplit

from PySide6.QtCore import QUrl


def endpoint(text):
    value = text.strip().rstrip("/")
    if any(c.isspace() or c in "\\?#@" for c in value):
        raise ValueError
    parts = urlsplit(value)
    if not parts.hostname or parts.port == 0:
        raise ValueError
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError
    if parts.path.endswith(("/responses", "/messages", "/models")):
        raise ValueError
    return value if value.endswith("/chat/completions") else value + "/chat/completions"


def service_url(text):
    url = QUrl(endpoint(text), QUrl.StrictMode)
    if not url.isValid() or not url.host():
        raise ValueError
    return url


def service_id(text):
    url = service_url(text)
    return (url.scheme(), url.host().lower(), url.port(443 if url.scheme() == "https" else 80),
            url.path(QUrl.FullyEncoded))


@dataclass(frozen=True)
class ChatPreset:
    name: str
    url: str
    model: str

    def __post_init__(self):
        for field, limit in (("name", 32), ("url", 8192), ("model", 120)):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value.strip()) <= limit:
                raise ValueError
            object.__setattr__(self, field, value.strip())
        service_url(self.url)


def encode_presets(items):
    if len(items) > 12 or not all(isinstance(item, ChatPreset) for item in items):
        raise ValueError
    if len({item.name.casefold() for item in items}) != len(items):
        raise ValueError
    raw = json.dumps([asdict(item) for item in items], ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) > 8192:
        raise ValueError
    return raw


def decode_presets(raw):
    try:
        if not isinstance(raw, str) or len(raw) > 8192 or len(raw.encode()) > 8192:
            return ()
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 12:
            return ()
        if any(not isinstance(row, dict) or set(row) != {"name", "url", "model"} for row in rows):
            return ()
        items = tuple(ChatPreset(**row) for row in rows)
        encode_presets(items)
        return items
    except (ValueError, RecursionError):
        return ()


def upsert(items, preset):
    result = list(items)
    index = next((i for i, item in enumerate(items)
                  if item.name.casefold() == preset.name.casefold()), len(items))
    result[index:index + 1] = [preset]
    encode_presets(result)
    return tuple(result), index
