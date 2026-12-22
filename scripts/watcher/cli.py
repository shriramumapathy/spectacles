"""Commands Claude runs. Output is written for Claude to read."""

import argparse
import json
import os
import subprocess
import sys

from . import NAME, __version__, runtime
from .daemon import MODES, serve

PYTHONS = ("/usr/bin/python3", "/usr/bin/python3.14", "/usr/bin/python3.13", "/usr/bin/python3.12",
           "/usr/bin/python3.11", "/usr/bin/python3.10", "/usr/bin/python3.9")


def seconds(text):
    text = text.strip().lower()
    unit = {"s": 1, "m": 60}.get(text[-1:], None)
    try:
        value = float(text[:-1]) * unit if unit else float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use a number of seconds, such as 30, 30s or 2m") from None
    if not 5 <= value <= 3600:
        raise argparse.ArgumentTypeError("must be between 5 seconds and 1 hour")
    return value


def cannot_watch():
    """Why watching is impossible here, or None."""
    if os.environ.get("CLAUDE_CODE_REMOTE", "").lower() == "true":
        return ("This is a cloud session. Claude is running on a remote machine that has no view of "
                "your screen. Open Claude Code in a terminal, or a local session in the desktop app, "
                "and run the command there.")
    if sys.platform != "linux":
        system = {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, sys.platform)
        return f"{NAME} runs on Linux only for now. {system} support is planned."
    if not os.environ.get("DISPLAY"):
        if os.environ.get("SSH_CONNECTION"):
            return ("This session is running over SSH, so Claude is on a machine that cannot see your "
                    "screen. Run Claude Code on the computer you are looking at.")
        if os.environ.get("WAYLAND_DISPLAY"):
            return "XWayland is not running. The frame around your box needs it, so turn it on in your desktop."
        return "No desktop was found (DISPLAY is not set). Start Claude Code from a terminal on your desktop."
    return None


def python_for_portal():
    """Wayland needs PyGObject, which lives with the system Python."""
    for python in (sys.executable,) + PYTHONS:
        if os.path.exists(python) and subprocess.run(
                [python, "-c", "import gi; gi.require_version('GstApp', '1.0')"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return python
    return None


def start(args):
    problem = cannot_watch()
    if problem:
        return fail(problem)
    python = sys.executable
    from .sources import is_wayland
    if is_wayland():
        python = python_for_portal()
        if not python:
            return fail("Wayland capture needs PyGObject and GStreamer. Install them with your package "
                        "manager (Debian and Ubuntu: python3-gi gir1.2-gst-plugins-base-1.0 "
                        "gstreamer1.0-pipewire).")
    read, write = os.pipe()
    command = [python, os.path.abspath(sys.argv[0]), "_serve", args.mode, str(args.every), str(write)]
    with open(os.path.join(runtime.folder(), "log"), "wb") as log:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=[write],
                         start_new_session=True, cwd="/")
    os.close(write)
    with os.fdopen(read) as pipe:
        line = pipe.readline()
    reply = json.loads(line) if line else {"error": f"The watcher quit early. See {log.name}"}
    if reply.get("cancelled"):
        print("CANCELLED: the user closed the picker without choosing a box. Nothing is being watched.")
        return 0
    if reply.get("error"):
        return fail(reply["error"])
    every = f", every {args.every:g}s" if args.mode == "interval" else ""
    print(f"READY: the user chose a {reply['width']}x{reply['height']} box. Mode: {args.mode}{every}. "
          "Nothing is captured until the events command is attached.")
    return 0


def run_serve(args):
    def tell(message):
        with os.fdopen(args.fd, "w") as pipe:
            pipe.write(json.dumps(message) + "\n")
    serve(args.mode, args.every, tell)
    return 0


def events(_args):
    """Print one line per event until the watcher ends."""
    sock = runtime.connect()
    if not sock:
        print("ended: nothing is being watched", flush=True)
        return 0
    sock.settimeout(None)
    sock.sendall(b'{"do": "events"}\n')
    ended = False
    with sock, sock.makefile("r", encoding="utf-8") as lines:
        try:
            for line in lines:
                ended = "] ended:" in line
                print(line, end="", flush=True)
        except OSError:
            pass
    if not ended:
        # Either another listener took over or the watcher died.
        alive = runtime.ask(do="status")
        print("this listener was replaced by a newer one" if alive
              else "ended: the watcher quit unexpectedly", flush=True)
    return 0


def fail(message):
    print(f"CANNOT WATCH: {message}")
    return 1


def show(reply):
    if reply is None:
        print("Nothing is being watched.")
        return 0
    if not reply.get("ok"):
        print(reply.get("error", "That did not work."))
        return 1
    if "text" in reply:
        print(reply["text"])
    elif "state" in reply:
        every = f" every {reply['every']:g}s" if reply["mode"] == "interval" else ""
        print(f"{reply['state']}, mode {reply['mode']}{every}, {reply['looks']} looks, "
              f"box {reply['width']}x{reply['height']}")
    else:
        looks = reply.get("looks", 0)
        print(f"Stopped after {looks} look{'' if looks == 1 else 's'}. All frames were deleted.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="watch.py", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start", help="let the user pick a box")
    p.add_argument("--mode", choices=MODES, default="quiet")
    p.add_argument("--every", type=seconds, default=30.0)
    p.set_defaults(run=start)
    p = sub.add_parser("set", help="change mode while watching")
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--every", type=seconds)
    p.set_defaults(run=lambda a: show(runtime.ask(do="set", mode=a.mode, every=a.every)))
    for name, text in (("stop", "stop watching and delete frames"), ("pause", "stop looking for now"),
                       ("resume", "look again"), ("status", "say what is going on"),
                       ("look", "take one look right now")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(run=lambda a, name=name: show(runtime.ask(timeout=15, do=name)))
    p = sub.add_parser("events", help="stream events (run under the Monitor tool)")
    p.set_defaults(run=events)
    p = sub.add_parser("_serve")
    p.add_argument("mode")
    p.add_argument("every", type=float)
    p.add_argument("fd", type=int)
    p.set_defaults(run=run_serve)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130
    except PermissionError as error:
        return fail(str(error))
