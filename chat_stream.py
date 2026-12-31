"""Bounded Chat Completions response decoder, independent of Qt."""
import codecs
import json

LIMIT = 1_048_576
MAX_REPLY_CHARS = 8000


def _content(payload, streaming=False):
    if not isinstance(payload, dict) or "error" in payload:
        raise ValueError
    choices = payload.get("choices")
    if streaming and choices == []:  # usage event
        return ""
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError
    choice = choices[0]
    message = choice.get("delta", choice.get("message")) if streaming else choice.get("message")
    if not isinstance(message, dict):
        raise ValueError
    text = message.get("content")
    if streaming and text is None:  # role or finish_reason
        return ""
    if not isinstance(text, str):
        raise ValueError
    return text


def parse_json_answer(raw):
    text = _content(json.loads(raw))
    if len(text) > MAX_REPLY_CHARS:
        return text.strip()[:MAX_REPLY_CHARS], True
    if not text.strip():
        raise ValueError
    return text.strip(), False


class ChatStream:
    def __init__(self):
        self.received = 0
        self.overflow = self.done = False
        self.text = ""
        self.mode = None
        self._raw = bytearray()
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._line = []
        self._data = []
        self._offset = 0
        self._scanned = self._depth = 0
        self._quoted = self._escaped = False

    def feed(self, chunk, media="", *, pending=False):
        self.received += len(chunk)
        if self.received > LIMIT:
            self.overflow = True
            return
        if self.done or self.overflow:
            return
        if pending or self.mode != "sse":
            self._raw.extend(chunk)
            if pending:
                return
            if self.mode is None:
                self.mode = self._detect(media.partition(";")[0].strip().lower())
            if self.mode != "sse":
                # A complete oversized JSON response may arrive ahead of EOF.
                if self.mode == "json" and self._object_complete():
                    _, self.overflow = parse_json_answer(self._raw)
                return
            chunk = bytes(self._raw)
            self._raw.clear()
        self._lines(self._decoder.decode(chunk))

    def _object_complete(self):
        # Scan each byte once even if a provider splits at every nested brace.
        for byte in self._raw[self._scanned:]:
            self._scanned += 1
            if self._escaped:
                self._escaped = False
            elif self._quoted and byte == ord("\\"):
                self._escaped = True
            elif byte == ord('"'):
                self._quoted = not self._quoted
            elif not self._quoted:
                if byte == ord("{"):
                    self._depth += 1
                elif byte == ord("}"):
                    self._depth -= 1
                    if self._depth == 0:
                        return True
        return False

    def _detect(self, media):
        if media == "application/json":
            return "json"
        if media == "text/event-stream":
            return "sse"
        raw = self._raw
        if not self._offset and raw.startswith(codecs.BOM_UTF8):
            self._offset = 3
        while self._offset < len(raw) and raw[self._offset] in b" \t\r\n":
            self._offset += 1
        if raw.startswith((b"data:", b":", b"event:", b"id:"), self._offset):
            return "sse"
        if raw.startswith(b"{", self._offset):
            return "json"
        return None

    def _lines(self, decoded):
        parts = decoded.split("\n")
        for part in parts[:-1]:
            self._line.append(part)
            line = "".join(self._line).rstrip("\r")
            self._line.clear()
            if not self.text and not self._data:
                line = line.lstrip("\ufeff \t")
            if not line:
                self._event()
            elif line.startswith("data:"):
                value = line[5:].removeprefix(" ")
                if value.strip() == "[DONE]" and not self._data:
                    self.done = True
                else:
                    self._data.append(value)
            if self.done or self.overflow:
                return
        if parts[-1]:
            self._line.append(parts[-1])

    def _event(self):
        if not self._data:
            return
        payload = "\n".join(self._data)
        self._data.clear()
        piece = _content(json.loads(payload), streaming=True)
        if len(self.text) + len(piece) > MAX_REPLY_CHARS:
            self.overflow = True
        else:
            self.text += piece

    def finish(self):
        if not self.done and not self.overflow:
            if self.mode == "sse":
                self._lines(self._decoder.decode(b"", final=True) + "\n\n")
            else:
                self.text, self.overflow = parse_json_answer(self._raw)
        if not self.overflow and not self.text.strip():
            raise ValueError
        return self.text.strip()
