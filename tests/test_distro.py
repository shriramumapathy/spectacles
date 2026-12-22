"""What differs between Linux distributions: package names, libraries and the speech engine.
Set ENGINE=1 to fetch the engine, about 25 MB."""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True

from watcher import packages  # noqa: E402


class Names(unittest.TestCase):
    def check(self, text, family):
        with tempfile.NamedTemporaryFile("w", suffix="release") as file:
            file.write(text)
            file.flush()
            names = packages._names(file.name)
        with mock.patch.object(packages, "_names", lambda: names):
            self.assertEqual(packages.family(), family)
            return packages.advice("cairo")

    def test_families(self):
        self.assertIn("apt install libcairo2", self.check('ID=linuxmint\nID_LIKE="ubuntu debian"\n', "debian"))
        self.assertIn("apt install", self.check("ID=ubuntu\nID_LIKE=debian\n", "debian"))
        self.assertIn("dnf install cairo", self.check('ID="rocky"\nID_LIKE="rhel centos fedora"\n', "fedora"))
        self.assertIn("pacman -S cairo", self.check("ID=endeavouros\nID_LIKE=arch\n", "arch"))
        self.assertIn("zypper", self.check('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n', "suse"))
        self.assertIn("apk add", self.check("ID=alpine\n", "alpine"))
        self.assertIn("LD_LIBRARY_PATH", self.check("ID=nixos\n", "nixos"))
        self.assertIn("Fedora: cairo", self.check("ID=void\n", None))


class Monitors(unittest.TestCase):
    def test_never_larger_than_the_screen(self):
        from watcher.xlib import on_screen
        self.assertEqual(on_screen([(0, 0, 1280, 1024)], 1280, 800), [(0, 0, 1280, 800)])
        two = [(0, 0, 1920, 1080), (1920, 0, 1280, 800)]
        self.assertEqual(on_screen(two, 3200, 1080), two)
        self.assertEqual(on_screen([(1280, 0, 800, 600)], 1280, 800), [(0, 0, 1280, 800)])
        self.assertEqual(on_screen([], 1280, 800), [(0, 0, 1280, 800)])


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
class Libraries(unittest.TestCase):
    def test_all_load(self):
        from watcher.xlib import _load
        from watcher.desk import Missing
        for name, soname, part in (("X11", "libX11.so.6", "x11"), ("Xrandr", "libXrandr.so.2", "xrandr"),
                                   ("cairo", "libcairo.so.2", "cairo"), ("pulse-simple", "libpulse-simple.so.0", "pulse")):
            try:
                self.assertTrue(_load(name, soname, part))
            except Missing as error:
                if not os.environ.get("DISTRO"):
                    self.skipTest(str(error))
                raise

    @unittest.skipUnless(os.environ.get("DISTRO"), "only on the workflow's machines")
    def test_wayland_parts(self):
        from watcher import cli
        self.assertTrue(cli.python_for_portal())

    @unittest.skipUnless(os.environ.get("ENGINE"), "needs a download")
    def test_speech_engine(self):
        from watcher import hearing
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, XDG_DATA_HOME=folder), \
                mock.patch.object(hearing, "_needed", lambda: []):
            try:
                hearing.install(lambda _line: None)
            except hearing.HearingError as error:
                self.assertIn("without glibc", hearing._machine(), str(error))
                return
            self.assertTrue(hearing.engine().OfflineRecognizer)


if __name__ == "__main__":
    unittest.main()
