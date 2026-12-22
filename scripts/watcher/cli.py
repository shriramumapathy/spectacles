"""Commands Claude runs. Output is written for Claude to read."""

import argparse
import json
import os
import subprocess
import sys

from . import NAME, SLUG, __version__, hearing, runtime
from .daemon import EVERY, MODES, serve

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


def needs_hearing():
    print("NEEDS SETUP: hearing is not installed, so nothing was changed. Ask the user first. "
          f"English only is a {hearing.DOWNLOAD_MB['english']} MB download (hearing install english); "
          f"other languages, or a mix, is {hearing.DOWNLOAD_MB['any']} MB (hearing install any).")
    return 1


def start(args):
    problem = cannot_watch()
    if problem:
        return fail(problem)
    if args.sound and not hearing.chosen():
        return needs_hearing()
    args.every = args.every or EVERY.get(args.mode, 30.0)
    python = sys.executable
    from .sources import is_wayland
    if is_wayland():
        python = python_for_portal()
        if not python:
            return fail("Wayland capture needs PyGObject and GStreamer. Install them with your package "
                        "manager (Debian and Ubuntu: python3-gi gir1.2-gst-plugins-base-1.0 "
                        "gstreamer1.0-pipewire).")
    read, write = os.pipe()
    command = [python, os.path.abspath(sys.argv[0]), "_serve", args.mode, str(args.every),
               str(int(args.sound)), str(write)]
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
    every = f", every {args.every:g}s" if args.mode in EVERY else ""
    sound = " With sound." if args.sound else ""
    print(f"READY: the user chose a {reply['width']}x{reply['height']} box. Mode: {args.mode}{every}.{sound} "
          "Nothing is captured until the events command is attached.")
    return 0


def run_serve(args):
    def tell(message):
        with os.fdopen(args.fd, "w") as pipe:
            pipe.write(json.dumps(message) + "\n")
    serve(args.mode, args.every, bool(args.sound), tell)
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
                ended = line.startswith(f"[{SLUG}] ended:")
                print(line, end="", flush=True)
        except OSError:
            pass
    if not ended:
        # Either another listener took over or the watcher died.
        alive = runtime.ask(do="status")
        print("this listener was replaced by a newer one" if alive
              else "ended: the watcher quit unexpectedly", flush=True)
    return 0


def run_listen(_args):
    from .ears import listen
    return listen(hearing.chosen())


def run_hearing(args):
    if args.what == "remove":
        print("Removed." if hearing.remove() else "It was not installed.")
    elif args.what == "install":
        try:
            hearing.install(args.language, say=lambda text: print(text, flush=True))
        except (hearing.HearingError, OSError) as error:
            print(f"NOT INSTALLED: {error}")
            return 1
        print("INSTALLED: hearing is ready.")
    else:
        now = hearing.chosen()
        print({None: "Hearing is not installed.", "english": "Hearing is ready, for English.",
               "any": "Hearing is ready, for any language."}[now])
    return 0


def fail(message):
    print(f"CANNOT WATCH: {message}")
    return 1


def change(args):
    if args.sound == "on" and not hearing.chosen():
        return needs_hearing()
    sound = None if args.sound is None else args.sound == "on"
    return show(runtime.ask(do="set", mode=args.mode, every=args.every, sound=sound))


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
        every = f" every {reply['every']:g}s" if reply["mode"] in EVERY else ""
        sound = ", with sound" if reply["sound"] else ""
        print(f"{reply['state']}, mode {reply['mode']}{every}{sound}, {reply['looks']} looks, "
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
    p.add_argument("--every", type=seconds)
    p.add_argument("--sound", action="store_true", help="also hear what the computer is playing")
    p.set_defaults(run=start)
    p = sub.add_parser("set", help="change mode while watching")
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--every", type=seconds)
    p.add_argument("--sound", choices=("on", "off"))
    p.set_defaults(run=change)
    p = sub.add_parser("hearing", help="the optional speech engine")
    p.add_argument("what", nargs="?", choices=("status", "install", "remove"), default="status")
    p.add_argument("language", nargs="?", choices=hearing.LANGUAGES, default="english")
    p.set_defaults(run=run_hearing)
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
    p.add_argument("sound", type=int)
    p.add_argument("fd", type=int)
    p.set_defaults(run=run_serve)
    p = sub.add_parser("_listen")
    p.set_defaults(run=run_listen)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130
    except PermissionError as error:
        return fail(str(error))
