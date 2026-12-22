"""A watch on Wayland: Sway on an invisible screen with XWayland, the desktop portal and PipeWire.
Only the desktop's question what to share is played by share_yes.py, because real ones need a graphics card.
Needs sway, Xwayland, pipewire, xdg-desktop-portal, dbus and PyGObject with GStreamer."""

import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCH = os.path.join(ROOT, "scripts", "watch.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True

from watcher import cli  # noqa: E402

PORTAL = next((p for p in ("/usr/libexec/xdg-desktop-portal", "/usr/lib/xdg-desktop-portal") if os.path.isfile(p)), "")
READY = PORTAL and all(map(shutil.which, ("sway", "Xwayland", "pipewire", "pw-dump", "pw-link",
                                          "dbus-run-session")))


def pipewire():
    """The version, or (). share_yes.py can't send pictures through the 0.3.48 of Ubuntu 22.04."""
    if not READY:
        return ()
    said = subprocess.run(["pipewire", "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode()
    found = re.search(r"libpipewire (\d+)\.(\d+)\.(\d+)", said)
    return tuple(map(int, found.groups())) if found else ()


class Mouse:
    """An invisible screen has no pointer, so ask for a virtual one, in Wayland's own words."""

    def __init__(self, path):
        self.line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.line.settimeout(5)
        self.line.connect(path)
        self.say(1, 1, 2)           # what is there?
        self.say(1, 0, 3)           # and tell me when that was all
        heard, offers, kind = b"", {}, "zwlr_virtual_pointer_manager_v1"
        while 4 not in offers:
            heard += self.line.recv(65536)
            while len(heard) >= 8:
                thing, rest = struct.unpack("=II", heard[:8])
                if len(heard) < rest >> 16:
                    break
                body, heard = heard[8:rest >> 16], heard[rest >> 16:]
                if thing == 2:
                    name, size = struct.unpack("=II", body[:8])
                    offers[body[8:7 + size].decode()] = name
                elif thing == 3 and 4 not in offers:
                    self.say(2, 0, offers[kind], kind, 1, 4)
                    self.say(4, 0, 0, 5)
                    offers[4] = True

    def say(self, thing, request, *words):
        body = b""
        for word in words:
            if isinstance(word, int):
                body += struct.pack("=I", word)
            else:
                text = word.encode() + b"\0"
                body += struct.pack("=I", len(text)) + text + b"\0" * (-len(text) % 4)
        self.line.sendall(struct.pack("=II", thing, (len(body) + 8) << 16 | request) + body)

    def done(self, request, *words):
        self.say(5, request, int(time.monotonic() * 1000) & 0xFFFFFFFF, *words)
        self.say(5, 4)
        time.sleep(0.15)

    def move(self, x, y):
        self.done(1, x, y, 1280, 800)

    def button(self, down):
        self.done(2, 0x110, int(down))


@unittest.skipUnless(READY and cli.python_for_portal(), "needs Sway and its screen sharing")
@unittest.skipIf((0,) < pipewire() < (0, 3, 65), "this PipeWire is too old for the test\'s own picture")
class Wayland(unittest.TestCase):
    def setUp(self):
        self.home = home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        os.makedirs(home + "/config/xdg-desktop-portal")
        os.makedirs(home + "/portals")
        with open(home + "/config/xdg-desktop-portal/portals.conf", "w") as file:
            file.write("[preferred]\ndefault=shareyes\n")
        with open(home + "/portals/shareyes.portal", "w") as file:
            file.write("[portal]\nDBusName=org.freedesktop.impl.portal.desktop.shareyes\n"
                       "Interfaces=org.freedesktop.impl.portal.ScreenCast\nUseIn=sway\n")
        with open(home + "/sway", "w") as file:
            file.write("output HEADLESS-1 resolution 1280x800 position 0 0 bg #204060 solid_color\n"
                       "xwayland force\nexec env > " + home + "/env.tmp && mv " + home + "/env.tmp " + home + "/env\n")
        with open(home + "/run.sh", "w") as file:
            file.write("dbus-update-activation-environment --all\npipewire & sleep 1;\nsway -c "
                       + home + "/sway &\nwhile ! [ -e " + home + "/env ]; do sleep 0.1; done\n"
                       "export WAYLAND_DISPLAY=$(sed -n 's/^WAYLAND_DISPLAY=//p' " + home + "/env)\n"
                       "dbus-update-activation-environment --all\n" + cli.python_for_portal() + " "
                       + os.path.join(ROOT, "tests", "share_yes.py") + " &\nsleep 2\n" + PORTAL + " &\nwait\n")
        env = {k: v for k, v in os.environ.items()
               if k not in ("DISPLAY", "WAYLAND_DISPLAY", "CLAUDE_CODE_REMOTE", "DBUS_SESSION_BUS_ADDRESS")}
        env.update(XDG_RUNTIME_DIR=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                   XDG_CURRENT_DESKTOP="sway", XDG_DESKTOP_PORTAL_DIR=home + "/portals", XDG_SESSION_TYPE="wayland", WLR_BACKENDS="headless",
                   WLR_LIBINPUT_NO_DEVICES="1", WLR_RENDERER="pixman", LIBGL_ALWAYS_SOFTWARE="1")
        self.log = open(home + "/log", "wb")
        self.addCleanup(self.log.close)
        self.session = subprocess.Popen(["dbus-run-session", "--", "sh", home + "/run.sh"], env=env, stdout=self.log,
                                        stderr=self.log, start_new_session=True)
        self.addCleanup(self.end)
        limit = time.monotonic() + 20
        while not os.path.exists(home + "/env") and time.monotonic() < limit:
            time.sleep(0.1)
        self.assertTrue(os.path.exists(home + "/env"), self.said())
        with open(home + "/env") as file:
            self.env = dict(env, **dict(line.rstrip("\n").split("=", 1) for line in file if "=" in line))
        self.mouse = Mouse(os.path.join(home, self.env["WAYLAND_DISPLAY"]))
        self.addCleanup(self.mouse.line.close)
        time.sleep(5)

    def end(self):
        try:
            os.killpg(self.session.pid, signal.SIGTERM)
            self.session.wait(5)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass
        try:
            os.killpg(self.session.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.session.wait()

    def said(self):
        with open(self.home + "/log", errors="replace") as file:
            return file.read()[-3000:]

    def run_watch(self, *words):
        return subprocess.run([sys.executable, WATCH, *words], env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=40).stdout.decode()

    def test_whole_watch(self):
        start = subprocess.Popen([sys.executable, WATCH, "start", "--mode", "narrate"], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(start.stdout.close)
        time.sleep(6)
        if start.poll() is None:
            self.mouse.move(190, 190)
            self.mouse.move(200, 200)
            self.mouse.button(True)
            for x, y in ((260, 260), (500, 400), (700, 600)):
                self.mouse.move(x, y)
            self.mouse.button(False)
        try:
            said = start.communicate(timeout=25)[0].decode()
        except subprocess.TimeoutExpired:
            start.kill()
            self.fail("the box was never drawn\n" + self.said())
        self.assertIn("READY: the user chose a 500x400 box", said, self.said())
        events = subprocess.Popen([sys.executable, WATCH, "events", "--looks"], env=self.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)
        time.sleep(3)
        look = re.search(r"(/\S+\.png)", self.run_watch("look"))
        self.assertTrue(look)
        self.assertGreater(os.path.getsize(look.group(1)), 200)
        if os.environ.get("KEEP"):
            shutil.copy(look.group(1), os.environ["KEEP"])
        self.assertIn("Stopped", self.run_watch("stop"))
        self.assertIn("look 1", events.communicate(timeout=20)[0].decode())


if __name__ == "__main__":
    unittest.main()
