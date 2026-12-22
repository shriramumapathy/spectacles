"""Commands Claude runs. Output is written for Claude to read."""

import argparse
import json
import os
import signal
import subprocess
import sys

from . import NAME, SLUG, __version__, hearing, personas, record, runtime, settings, usage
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
    if sys.platform in ("win32", "darwin"):
        from .desk import system
        return system().cannot_watch()
    if os.environ.get("WSL_DISTRO_NAME"):
        return ("Claude Code is running inside WSL, which cannot see the Windows desktop. Run Claude Code in Windows "
                "itself, from PowerShell or in the desktop app, and use the command there.")
    if not sys.platform.startswith("linux"):
        return f"{NAME} runs on Linux, macOS and Windows, and this is {sys.platform}."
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


def offer():
    return f"hearing install ({hearing.megabytes()} MB, English and 24 other European languages)"


def needs_hearing():
    print(f"NEEDS SETUP: hearing needs a one-time download, so sound stays off for now. Watching goes on. "
          f"Ask the user first, then run: {offer()}.")
    return 0


def about_hearing(wanted):
    """What Claude should know about sound right after the box is drawn."""
    if hearing.ready():
        text = "Sound is on." if wanted else "Sound is set up and off."
        if hearing.own():
            text += " It uses the user's own speech model."
        if not hearing.can_tell_voices() and settings.load()["voices"] == "on":
            text += (f" An add-on of {hearing.megabytes()} MB can tell voices apart: hearing install.")
        return text
    if wanted:
        return f"SOUND NEEDS SETUP: it stays off until the user agrees to a one-time download: {offer()}."
    if hearing.offered():
        return "Sound is not set up, and the user knows about it."
    return f"Sound is not set up, and the user has never been offered it: {offer()}."


def start(args):
    problem = cannot_watch()
    if problem:
        return fail(problem)
    if args.persona == "custom" and not settings.load()["custom"]:
        return fail("the custom persona has no instructions yet. Write them with: settings custom '...'")
    wanted = args.sound
    args.sound = bool(wanted and hearing.ready())
    python = sys.executable
    from .sources import is_wayland
    if is_wayland():
        python = python_for_portal()
        if not python:
            return fail("Wayland capture needs PyGObject and GStreamer. Install them with your package "
                        "manager (Debian and Ubuntu: python3-gi gir1.2-gst-plugins-base-1.0 "
                        "gstreamer1.0-pipewire).")
    command = [python, os.path.abspath(sys.argv[0]), "_serve", args.mode, str(args.every or 0),
               str(int(args.sound)), args.persona or "-"]
    with open(os.path.join(runtime.folder(), "log"), "wb") as log:
        line = runtime.detach(command, log)
    reply = json.loads(line) if line else {"error": f"The watcher quit early. See {log.name}"}
    if reply.get("cancelled"):
        print("CANCELLED: the user closed the picker without choosing a box. Nothing is being watched.")
        return 0
    if reply.get("error"):
        return fail(reply["error"])
    every = f", every {reply['every']:g}s" if args.mode in EVERY else ""
    print(f"READY: the user chose a {reply['width']}x{reply['height']} box. Mode: {args.mode}{every}. "
          f"Nothing is captured until someone is watching.{reply['follows']} {about_hearing(wanted)}")
    now = settings.load()
    beside = now["chat"] == "off" or (now["chat"] == "auto" and args.mode == "video")
    print(f"Helper model: {now['model']}. Persona: {args.persona or now['persona']}. Remarks show beside the box"
          + (" only, not in the chat." if beside else " and in the chat."
             if now["chat"] == "on" else " and in the chat, or only beside the box once it turns out to be a video."))
    return 0


def run_serve(args):
    def tell(message):
        with os.fdopen(args.fd, "w") as pipe:
            pipe.write(json.dumps(message) + "\n")
            if args.fd == 1:        # later prints must not fail, nor land in someone else's file
                sys.stdout = sys.stderr
    serve(args.mode, args.every or None, bool(args.sound), args.persona.strip("-"), tell)
    return 0


def events(args):
    """Print one line per event until the watcher ends."""
    sock = runtime.connect()
    if not sock:
        print("ended: nothing is being watched", flush=True)
        return 0
    sock.settimeout(None)
    sock.sendall(json.dumps({"do": "events", "looks": args.looks}).encode() + b"\n")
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


def run_listen(args):
    from .ears import listen
    return listen(args.used)


def run_fetch(args):
    # Stopping ends this too. Leave the usual way, so the half download is cleared.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        hearing.install(say=lambda text: None,
                        progress=lambda percent: hearing.report("progress", percent=percent))
        hearing.report("done")
    except (hearing.HearingError, OSError) as error:
        hearing.report("failed", why=str(error))
    return 0


def run_record(args):
    if args.what == "delete":
        found = record.delete()
        runtime.ask(do="forget")        # a watch that is still going starts a new one
        print("The record is deleted." if found else "There was no record.")
        return 0
    try:
        record.wait()
        print(record.show(args.start, args.end))
    except (ValueError, OverflowError):
        print("Give times as HH:MM or HH:MM:SS.")
        return 1
    return 0


def run_history(args):
    print(usage.history(args.number, settings.load()["record"]))
    return 0


def run_usage(_args):
    print(usage.show())
    return 0


def run_settings(args):
    words = args.change
    try:
        if words == ["reset"]:
            now = settings.reset()
        elif len(words) % 2:
            raise settings.BadSetting("Give a name and a value, such as: settings detail high")
        else:
            now = settings.change(list(zip(words[::2], words[1::2]))) if words else settings.load()
    except settings.BadSetting as error:
        print(error)
        return 1
    if words:
        if now["record"] == "off":
            record.delete()
        runtime.ask(do="settings")
        print("Saved. It applies right away, and in every session from now on.")
    for name, (default, choices, about) in settings.ALL.items():
        allowed = ", ".join(choices) if choices else "your text" if name == "custom" else "default or a folder"
        if name == "custom":
            now = dict(now, custom=now["custom"] and f"\u201c{now['custom']}\u201d" or "(empty)")
            default = now["custom"]
        print(f"{name}: {now[name]}{'' if now[name] == default else f' (normally {default})'}. {about} [{allowed}]")
    return 0


def run_personas(_args):
    now = settings.load()
    print(personas.show(now["persona"], now["custom"]))
    return 0


def run_tools(_args):
    record.tidy(settings.load()["record"])
    from .tools import serve as serve_tools
    return serve_tools()


def run_hearing(args):
    if args.what == "remove":
        print("Removed." if hearing.remove() else "It was not installed.")
    elif args.what == "install" and runtime.ask(do="status"):
        return show(runtime.ask(do="install"))
    elif args.what == "install":
        try:
            hearing.install(say=lambda text: print(text, flush=True))
        except (hearing.HearingError, OSError) as error:
            print(f"NOT INSTALLED: {error}")
            return 1
        print("INSTALLED: hearing is ready.")
    else:
        now = hearing.ready()
        print(f"Hearing is ready, with {hearing.own() or 'the built-in speech model'}." if now
              else "Hearing is not installed.")
        if now and not hearing.can_tell_voices():
            print(f"Telling voices apart needs {hearing.megabytes()} MB more: hearing install.")
    return 0


def fail(message):
    print(f"CANNOT WATCH: {message}")
    return 1


def change(args):
    if args.sound == "on" and not hearing.ready():
        return needs_hearing()
    if args.persona == "custom" and not settings.load()["custom"]:
        print("The custom persona has no instructions yet. Write them with: settings custom '...'")
        return 1
    sound = None if args.sound is None else args.sound == "on"
    return show(runtime.ask(do="set", mode=args.mode, every=args.every, sound=sound,
                            persona=args.persona))


def show(reply):
    if reply is None:
        print("Nothing is being watched.")
        return 0
    if not reply.get("ok"):
        print(reply.get("error", "That did not work."))
        return 1
    if "done" in reply:
        print(reply["done"])
    elif "text" in reply:
        print(reply["text"])
    elif "state" in reply:
        every = f" every {reply['every']:g}s" if reply["mode"] in EVERY else ""
        sound = ", with sound" if reply["sound"] else ""
        sound += " (speech model still loading)" if reply.get("loading") else ""
        print(f"{reply['state']}, mode {reply['mode']}{every}{sound}, persona {reply['persona']}, {reply['looks']} looks, "
              f"box {reply['width']}x{reply['height']}")
    else:
        looks = reply.get("looks", 0)
        print(f"Stopped after {looks} look{'' if looks == 1 else 's'}. All frames were deleted.")
    return 0


def main(argv=None):
    runtime.utf8()
    parser = argparse.ArgumentParser(prog="watch.py", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start", help="let the user pick a box")
    p.add_argument("--mode", choices=MODES, default="quiet")
    p.add_argument("--every", type=seconds)
    p.add_argument("--sound", action="store_true", help="also hear what the computer is playing")
    p.add_argument("--persona", choices=personas.NAMES, help="who does the talking, for this watch only")
    p.set_defaults(run=start)
    p = sub.add_parser("set", help="change mode while watching")
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--every", type=seconds)
    p.add_argument("--sound", choices=("on", "off"))
    p.add_argument("--persona", choices=personas.NAMES, help="who does the talking, for this watch only")
    p.set_defaults(run=change)
    p = sub.add_parser("personas", help="print what every persona is told")
    p.set_defaults(run=run_personas)
    p = sub.add_parser("hearing", help="the optional speech engine")
    p.add_argument("what", nargs="?", choices=("status", "install", "remove"), default="status")
    p.set_defaults(run=run_hearing)
    for name, text in (("stop", "stop watching and delete frames"), ("pause", "stop looking for now"),
                       ("resume", "look again"), ("status", "say what is going on"),
                       ("look", "take one look right now")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(run=lambda a, name=name: show(runtime.ask(timeout=15, do=name)))
    p = sub.add_parser("events", help="stream events (run under the Monitor tool)")
    p.add_argument("--looks", action="store_true", help="send every look here, without a helper")
    p.set_defaults(run=events)
    p = sub.add_parser("brief", help="tell the helper what the user wants now")
    p.add_argument("text")
    p.set_defaults(run=lambda a: show(runtime.ask(do="brief", text=a.text)))
    p = sub.add_parser("record", help="print or delete the timeline of what was seen and heard")
    p.add_argument("what", nargs="?", choices=("show", "delete"), default="show")
    p.add_argument("--from", dest="start", metavar="HH:MM:SS")
    p.add_argument("--to", dest="end", metavar="HH:MM:SS")
    p.set_defaults(run=run_record)
    p = sub.add_parser("usage", help="tokens used by the last watch, by task and model")
    p.set_defaults(run=run_usage)
    p = sub.add_parser("history", help="every watch still on record, with its tokens, or one of them in detail")
    p.add_argument("number", type=int, nargs="?")
    p.set_defaults(run=run_history)
    p = sub.add_parser("settings", help="show or change settings: settings NAME VALUE ...")
    p.add_argument("change", nargs="*")
    p.set_defaults(run=run_settings)
    p = sub.add_parser("_serve")
    p.add_argument("mode")
    p.add_argument("every", type=float)
    p.add_argument("sound", type=int)
    p.add_argument("persona")
    p.add_argument("fd", type=int)
    p.set_defaults(run=run_serve)
    p = sub.add_parser("_listen")
    p.add_argument("used", type=int, nargs="?", default=0)
    p.set_defaults(run=run_listen)
    p = sub.add_parser("_fetch")
    p.set_defaults(run=run_fetch)
    p = sub.add_parser("_tools")
    p.set_defaults(run=run_tools)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130
    except PermissionError as error:
        return fail(str(error))
