"""Exercise the real dialog and Qt HTTP transport against a loopback-only fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
from tempfile import TemporaryDirectory

from PySide6.QtCore import QEventLoop, QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet_v01 import Pet
from motion import MotionPack
from pet_preferences import Preferences


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/v1/chat/completions"
        assert self.headers.get("Authorization") == "Bearer local-fixture"
        messages = data["messages"]
        requests.append(len(messages))
        query = messages[-1]["content"]
        if query == "delay":
            time.sleep(1)
            return
        body = json.dumps({"choices": [{"message":{"content":"好呀，今天也一起加油！"}}]}).encode()
        code = {"fail":401, "redirect":307}.get(query, 200)
        if query == "bad":
            body = b"invalid"
        if query == "large":
            body = b"x"*1100000
        self.send_response(code)
        if code == 307:
            self.send_header("Location", "/other")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def submit(text):
    dialog.input.setText(text)
    QTest.keyClick(dialog.input, Qt.Key_Return)
    for _ in range(100):
        if dialog.reply is None:
            return
        wait(30)
    raise AssertionError("No response")


requests = []
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server, TemporaryDirectory() as tmp:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    pet = Pet(MotionPack(sys.argv[1]),preferences=Preferences(Path(tmp)/"prefs.ini"))
    try:
        pet.show()
        wait(100)
        menu=QMenu()
        pet.populate_menu(menu)
        next(a for a in menu.actions() if a.text()=="猫娘闲聊").trigger()
        dialog = pet.controls.chat
        assert dialog.isVisible()
        if pet.controls.tray:
            pet.controls.refresh_menu()
            next(a for a in pet.controls.menu.actions() if a.text()=="猫娘闲聊").trigger()
            assert pet.controls.chat is dialog
        dialog.url.setText(f"http://127.0.0.1:{server.server_port}/v1")
        dialog.model.setText("local-demo")
        dialog.key.setText("local-fixture")
        for i in range(8):
            submit(f"第{i}句")
            assert "一起加油" in dialog.transcript.toPlainText(), dialog.status.text()
        assert requests == [2,4,6,8,10,12,14,14], requests
        assert pet.action == "happy"
        assert pet.companion.snapshot.interactions["manual"] == 0
        assert pet.last_reaction[0] == "chat"
        for query in ("bad","fail","redirect","large"):
            submit(query)
            assert dialog.input.text()==query and len(dialog.history)==12
            assert dialog.submit.isEnabled()
        assert len(requests)==12
        dialog.input.setText("delay")
        dialog.send()
        wait(70)
        dialog.cancel.click()
        assert dialog.reply is None and dialog.input.text()=="delay"
        dialog.send()
        dialog.timeout.start(50)
        wait(170)
        assert "超时" in dialog.status.text()
        submit("恢复")
        assert dialog.input.text()==""
        if {"stretch_rub", "drink", "desk", "wave_both"} <= set(pet.pack.tracks):
            for message, expected, cue in (
                ("不要揉眼睛，喝一口吧", "drink", "break"),
                ("不想喝水，伸个懒腰", "stretch_rub", "stretch"),
                ("别揉眼睛", "happy", None),
                ("晚安", "desk", "night"),
                ("早上好", "wave_both", "hello"),
            ):
                before = pet.companion.snapshot.interactions["chat"]
                submit(message)
                wait(100)
                assert pet.action == pet.presented[0] == expected, (message, pet.action, pet.presented[0])
                assert pet.last_chat_cue == cue
                assert pet.companion.snapshot.interactions["chat"] == before + 1
                assert pet.companion.snapshot.interactions["manual"] == 0
            pet.machine.finish_playback(pet.machine.update().animation_id)
            pet.start_interaction("stretch_rub")
            manual = pet.machine.update().animation_id
            submit("晚安")
            assert pet.machine.update().animation_id == manual and pet.action == "stretch_rub"
            assert pet.companion.snapshot.interactions["manual"] == 1
            print("PASS five RC2 chat actions, cue, single interaction accounting and manual priority")
        pet.machine.finish_playback(pet.machine.update().animation_id)
        submit("你好")
        pet.start_interaction("pat")
        assert pet.action == "pat", pet.action
        submit("晚安")
        assert pet.action == "pat" and pet.mood.read() == "fond"
        pet.machine.finish_playback(pet.machine.update().animation_id)
        submit("你好")
        pet.start_quota()
        assert pet.action == "quota", pet.action
        submit("晚安")
        assert pet.action == "quota" and pet.mood.read() == "focused"
        QTest.mousePress(pet, Qt.LeftButton, pos=QPoint(pet.width()//2, pet.height()//2))
        wait(250)
        submit("你好")
        assert pet.action in ("lift", "hover") and pet.mood.read() == "surprised"
        QTest.mouseRelease(pet, Qt.LeftButton, pos=QPoint(pet.width()//2, pet.height()//2))
        submit("你好")
        assert pet.action == "land", pet.action
        print("PASS manual, dial, lift and landing take priority over chat")
        dialog.url.setText("https://example.invalid/v1")
        assert not dialog.key.text() and not dialog.history
        dialog.key.setText("local-fixture")
        dialog.close()
        assert not dialog.key.text() and not dialog.history
        print("PASS",app.platformName(),"tray",bool(pet.controls.tray),"chat, 6-turn limit, HTTP errors, redirect, size, cancel, timeout, recovery, cleanup")
    finally:
        pet.close()
        server.shutdown()
