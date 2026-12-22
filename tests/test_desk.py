"""The desktop, processes and control channel of the system this runs on. Needs a desktop:
on Linux DISPLAY must be set. On macOS the process needs screen recording permission."""

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True

from watcher import desk, film, runtime, ui  # noqa: E402

DESKTOP = sys.platform in ("win32", "darwin") or os.environ.get("DISPLAY")


class Processes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name in ("LOCALAPPDATA", "XDG_RUNTIME_DIR"):
            old = os.environ.get(name)
            os.environ[name] = self.tmp.name
            self.addCleanup(lambda n=name, o=old: os.environ.__setitem__(n, o) if o else os.environ.pop(n))

    def test_asking(self):
        self.assertIsNone(runtime.ask(do="status"))
        server = runtime.serve()
        self.addCleanup(server.close)

        def answer():
            client = runtime.accept(server)
            with client:
                client.sendall(json.dumps({"got": json.loads(client.recv(999))}).encode() + b"\n")
        threading.Thread(target=answer, daemon=True).start()
        self.assertEqual(runtime.ask(do="status"), {"got": {"do": "status"}})

    @unittest.skipUnless(sys.platform == "win32", "elsewhere the socket is a file only the user can open")
    def test_password(self):
        server = runtime.serve()
        self.addCleanup(server.close)
        with socket.create_connection(server.getsockname()) as stranger:
            stranger.sendall(b"x" * runtime.KEY + b'{"do": "stop"}\n')
            self.assertIsNone(runtime.accept(server))

    def test_child(self):
        code = "import sys; print(sys.stdin.readline().upper(), end='', flush=True); sys.stdin.read()"
        process = runtime.child([sys.executable, "-c", code])
        self.assertIsNone(process.stdout.read(100))
        process.stdin.write(b"hello\n")
        process.stdin.flush()
        import select
        self.assertTrue(select.select([process.stdout], [], [], 20)[0])
        self.assertEqual(process.stdout.read(100).strip(), b"HELLO")
        self.assertTrue(runtime.alive(process.pid))
        process.kill()
        process.wait()
        process.stdin.close()
        self.assertTrue(select.select([process.stdout], [], [], 20)[0])
        self.assertEqual(process.stdout.read(100), b"")
        process.stdout.close()
        self.assertFalse(runtime.alive(process.pid))

    def test_detach(self):
        code = ("import os, sys, time\n"
                "with os.fdopen(int(sys.argv[1]), 'w') as pipe: pipe.write('ready\\n')\n"
                "time.sleep(1); open(sys.argv[0] if 0 else 'after', 'w').close()")
        code = code.replace("'after'", repr(os.path.join(self.tmp.name, "after")))
        with open(os.path.join(self.tmp.name, "log"), "wb") as log:
            started = time.monotonic()
            self.assertEqual(runtime.detach([sys.executable, "-c", code], log).strip(), b"ready")
        self.assertLess(time.monotonic() - started, 10)
        end = time.monotonic() + 10
        while not os.path.exists(os.path.join(self.tmp.name, "after")) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "after")))
        time.sleep(0.3)


@unittest.skipUnless(DESKTOP, "needs a desktop")
class Drawing(unittest.TestCase):
    def setUp(self):
        self.canvas = desk.system().Canvas()

    def test_shapes(self):
        c, out = self.canvas, bytearray(40 * 20 * 4)
        target = c.image(out, 40, 20)
        cr = c.create(target)
        c.set_source_rgba(cr, 1, 0, 0, 1)
        c.paint(cr)
        c.save(cr)
        c.rectangle(cr, 10, 5, 10, 10)
        c.clip(cr)
        c.set_source_rgba(cr, 0, 0, 1, 1)
        c.paint(cr)
        c.restore(cr)
        c.set_fill_rule(cr, 1)
        c.rectangle(cr, 24, 2, 14, 14)
        c.rectangle(cr, 28, 6, 6, 6)
        c.set_source_rgba(cr, 0, 1, 0, 1)
        c.fill(cr)
        c.destroy(cr)
        c.surface_flush(target)
        c.surface_destroy(target)

        def at(x, y):
            return tuple(out[(y * 40 + x) * 4:(y * 40 + x) * 4 + 3])
        red, blue, green = (0, 0, 255), (255, 0, 0), (0, 255, 0)
        self.assertEqual([at(2, 2), at(10, 5), at(19, 14), at(20, 15), at(9, 5)], [red, blue, blue, red, red])
        self.assertEqual([at(25, 3), at(30, 8), at(37, 15), at(38, 16)], [green, red, green, red])

    def test_scaling_keeps_top_and_bottom(self):
        reel = film.Reel(self.canvas, 400, 200)
        raw = b"\x00\x00\xff\x00" * (400 * 100) + b"\xff\x00\x00\x00" * (400 * 100)
        small = reel._scaled(raw, (400, 200), (100, 50))
        self.assertTrue(small[2] > 250 and small[0] < 5 and small[-4] > 250 and small[-2] < 5, (small[:3], small[-4:]))

    def test_text(self):
        c, out = self.canvas, bytearray(200 * 40 * 4)
        target = c.image(out, 200, 40)
        cr = c.create(target)
        c.font(cr, 20, True)
        wide, wider = c.text_width(cr, "Claude"), c.text_width(cr, "Claude can see")
        c.text(cr, 10, 30, "Claude", (1, 1, 1))
        c.destroy(cr)
        c.surface_flush(target)
        c.surface_destroy(target)
        self.assertTrue(40 < wide < 110 and wide * 1.5 < wider < wide * 4, (wide, wider))
        inked = [(i // 4 % 200, i // 800) for i in range(0, len(out), 4) if out[i] > 128]
        self.assertTrue(inked)
        xs, ys = [x for x, _ in inked], [y for _, y in inked]
        self.assertTrue(9 <= min(xs) <= 13 and abs(max(xs) - 10 - wide) < 5, (min(xs), max(xs), wide))
        self.assertTrue(12 <= min(ys) <= 18 and 28 <= max(ys) <= 30, (min(ys), max(ys)))


@unittest.skipUnless(DESKTOP, "needs a desktop")
class OnScreen(unittest.TestCase):
    def test_frame(self):
        module = desk.system()
        dp, canvas = module.Display(), module.Canvas()
        width, height = dp.size()
        self.assertTrue(width > 300 and height > 200 and dp.monitors())
        frame = ui.Frame(dp, canvas, (150, 200, 300, 200), "quiet")
        self.addCleanup(frame.close)
        frame.update(state="live", looks=1)
        frame.say("Hello")
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            for event in dp.events():
                frame.handle(event)
            dp.wait(0.05)
        self.assertEqual(frame.state, "live")
        self.assertFalse(any(rect[2:] == frame.tab_rect[2:] for _win, rect in dp.windows()))
        self.assertTrue(frame.buttons)
        if sys.platform == "win32":
            self.assertEqual(self.windows_ask(dp, frame), ("ask", "h\u00e9 \U0001f600 there"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_mac_capture(self):
        from watcher import mac_capture
        if not mac_capture.graphics.CGPreflightScreenCaptureAccess():
            self.skipTest("this process may not record the screen")
        module = desk.system()
        dp = module.Display()
        source = module.MacSource(dp)
        self.addCleanup(source.close)
        self.assertTrue(dp.unseen)
        raw, width, height = source.still()
        self.assertEqual(len(raw), width * height * 4)
        self.assertTrue(any(raw[:400000]))
        size = source.choose((10, 40, 200, 100), None)
        self.assertEqual(len(source.grab()), size[0] * size[1] * 4)
        self.assertFalse(source.closed())

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_mac_sound(self):
        from watcher import mac_capture, mac_sound, objc
        if objc.version() < (13, 0) or not mac_capture.graphics.CGPreflightScreenCaptureAccess():
            self.skipTest("needs macOS 13 and permission to record")
        sound = mac_sound.MacSound(16000, 1600)
        self.addCleanup(sound.close)
        self.assertEqual([len(sound.read()) for _ in range(5)], [1600] * 5)

    def windows_ask(self, dp, frame):
        """Click Ask, type and press Enter, with the messages Windows sends for that."""
        send = dp.user.SendMessageW
        left, _right, _ = next(b for b in frame.buttons if b[2] == "ask")
        at = int(left + 5) | 12 << 16
        for message in (0x201, 0x202):
            send(dp_handle(frame.tab[0]), message, 0, at)
        out = [frame.handle(e) for e in dp.events()]
        self.assertTrue(frame.ask.rect, out)
        text = "h\u00e9! \U0001f600 there".encode("utf-16-le")
        for i in range(0, len(text), 2):
            send(dp_handle(frame.ask.win), 0x102, int.from_bytes(text[i:i + 2], "little"), 0)
            if i == 4:
                send(dp_handle(frame.ask.win), 0x100, 0x08, 0)
        send(dp_handle(frame.ask.win), 0x100, 0x0D, 0)
        return [r for r in (frame.handle(e) for e in dp.events()) if r][-1]


def dp_handle(win):
    import ctypes
    return ctypes.c_void_p(win)


if __name__ == "__main__":
    unittest.main()
