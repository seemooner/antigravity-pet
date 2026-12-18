import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from chat_dialog import answer, endpoint
from token_audit import audit, fields, generation


class ChatTests(unittest.TestCase):
    def test_endpoint(self):
        self.assertEqual(endpoint("https://example.org/v1/"), "https://example.org/v1/chat/completions")
        self.assertEqual(endpoint("http://[::1]:9010/v1/chat/completions"), "http://[::1]:9010/v1/chat/completions")
        for url in ("http://example.org/v1", "file:///x", "https://bad@host",
                    "https://host?secret", "https://host/v1/responses", "http://localhost.evil/", ""):
            with self.subTest(url=url), self.assertRaises(ValueError):
                endpoint(url)

    def test_reply_text_only(self):
        def reply(content):
            return json.dumps({"choices":[{"message":{"content":content}}]})
        self.assertEqual(answer(reply("  hi  ")), "hi")
        for value in (" ", None, [], 42):
            with self.assertRaises(ValueError):
                answer(reply(value))


def record(amount):
    usage = bytes([16,amount,24,7,40,15,72,3,80,4])
    model = bytes([34,len(usage)]) + usage
    return bytes([10,len(model)]) + model + bytes([34,16]) + b"a"*16


class TokenSourceTests(unittest.TestCase):
    def test_skip_unrelated_fields(self):
        _, usage, stamp = generation(record(8) + bytes([42,2,0,0]))
        self.assertEqual(usage,(8,7,0,15,3,4))
        self.assertIsNone(stamp)

    def test_truncated_input(self):
        for data in (b"\x80", b"\x0a\x06a", b"\x00", b"\x0f"):
            with self.assertRaises(ValueError):
                fields(data,{1})

    def test_shared_id_and_duplicate_trajectory(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in range(2):
                con=sqlite3.connect(Path(folder)/f"{i}.db")
                con.executescript("create table trajectory_meta(trajectory_id text);"
                                  "insert into trajectory_meta values('t');"
                                  "create table gen_metadata(idx integer, data blob);")
                con.executemany("insert into gen_metadata values(?,?)",
                                [(0,record(3)),(1,record(4)),(2,record(6+i)),(3,b"")])
                con.commit()
                con.close()
            result=audit(Path(folder))
            self.assertEqual(result["unique"],2)
            self.assertEqual(result["input"],7)
            self.assertEqual(result["output"],14)
            self.assertEqual(result["conflicting_ids"],1)
            self.assertEqual(result["unusable"],2)
            self.assertEqual(result["response_ids_with_different_counts"],1)
            self.assertNotIn("aaaaaaaa",json.dumps(result))
