"""The timeline: what was on screen and what was said, with times.

It lets Claude answer in detail about something that is over. It stays on this
computer, in a folder only this user can open, for as long as the settings say.
"""

import json
import os
import re
import shutil
import sys
import time

from . import SLUG, runtime, sync

MOST = 500_000_000      # bytes of pictures before the oldest are dropped
DAY = 86400
KEEP = {"day": DAY, "week": 7 * DAY, "month": 30 * DAY}       # settings that outlast the Claude session
PAGE = 24000            # characters printed at once
USAGE, TRANSCRIPT = "usage.json", "transcript"      # what a watch cost, and where Claude Code counted it
STILL = re.compile(r"[0-9]{14}-[0-9]{4,}b?\.png")


def folder():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.normpath(os.path.join(base, SLUG, "record"))


def _meta():
    try:
        with open(os.path.join(folder(), "session"), encoding="utf-8") as file:
            return file.read().strip()
    except OSError:
        return None


def delete():
    found = os.path.isdir(folder())
    shutil.rmtree(folder(), ignore_errors=True)
    return found


def tidy(keep):
    """Drop what is past its time. Runs when Claude Code starts, in case a session ended badly."""
    if keep == "off":
        delete()
        return
    limit = KEEP.get(keep, DAY)
    try:
        newest = os.path.getmtime(os.path.join(folder(), "timeline.jsonl"))
    except OSError:
        return
    if time.time() - newest > limit:
        delete()


def end_session(session, keep):
    if keep not in KEEP and session and _meta() == session:
        delete()


class Record:
    """Writes the timeline. With keep "off" it does nothing."""

    def __init__(self, session, keep, transcript=None):
        self.on = keep != "off"
        self.size = 0
        self.pictures = []
        if not self.on:
            return
        if keep not in KEEP and (session is None or _meta() != session):
            delete()
        os.makedirs(folder(), mode=0o700, exist_ok=True)
        os.chmod(folder(), 0o700)
        with open(os.path.join(folder(), "session"), "w", encoding="utf-8") as file:
            file.write(session or "")
        self._count_tokens(transcript)
        with open(os.path.join(folder(), TRANSCRIPT), "w", encoding="utf-8") as file:
            file.write(transcript or "")
        if keep in KEEP:
            self._drop_old(time.time() - KEEP[keep])
        for name in sorted(os.listdir(folder())):
            if STILL.fullmatch(name):
                self._count(os.path.join(folder(), name))

    @staticmethod
    def _count_tokens(transcript):
        """Before another session takes over, store what the one before it used."""
        try:
            with open(os.path.join(folder(), TRANSCRIPT), encoding="utf-8") as file:
                before = file.read().strip()
            if before and before != transcript:
                from . import usage
                usage.update()
        except FileNotFoundError:
            pass                        # no watch before this one
        except Exception as error:      # counting must never get in the way of watching
            print(f"tokens not counted: {error!r}", file=sys.stderr)

    def _drop_old(self, since):
        kept = [e for e in entries() if e["at"] >= since]
        for name in os.listdir(folder()):
            path = os.path.join(folder(), name)
            if STILL.fullmatch(name) and os.path.getmtime(path) < since:
                os.unlink(path)
        spent = [w for w in usages() if w["start"] >= since]
        with open(os.path.join(folder(), USAGE), "w", encoding="utf-8") as file:
            json.dump(spent, file)
        with open(os.path.join(folder(), "timeline.jsonl"), "w", encoding="utf-8") as file:
            file.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in kept)

    def _count(self, path):
        size = os.path.getsize(path)
        self.pictures.append((path, size))
        self.size += size
        while self.size > MOST:
            old, size = self.pictures.pop(0)
            self.size -= size
            try:
                os.unlink(old)
            except OSError:
                pass

    def add(self, kind, at=None, picture=None, **data):
        """Never let a full disk end the watch."""
        if not self.on:
            return
        entry = dict(data, at=at or time.time(), kind=kind)
        try:
            if picture:
                name = f"{time.strftime('%Y%m%d%H%M%S', time.localtime(entry['at']))}-{data.get('look', 0):04d}"
                name += "b.png" if data.get("burst") else ".png"
                target = os.path.join(folder(), name)
                shutil.copyfile(picture, target)
                os.chmod(target, 0o600)
                self._count(target)
                entry["picture"] = name
            with open(os.path.join(folder(), "timeline.jsonl"), "a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            self.on = os.path.isdir(folder())


    def finishing(self, on):
        """Says that the last words are still being worked out."""
        path = os.path.join(folder(), "finishing")
        try:
            if on:
                with open(path, "w") as file:
                    file.write(str(os.getpid()))
            else:
                os.unlink(path)
        except OSError:
            pass


def usages():
    """The token counts on record, oldest first."""
    try:
        with open(os.path.join(folder(), USAGE), encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return []


def wait(most=50):
    """Wait for the last words of a watch that just ended."""
    end = time.monotonic() + most
    while time.monotonic() < end:
        try:
            with open(os.path.join(folder(), "finishing")) as file:
                if not runtime.alive(int(file.read())):
                    return
        except (OSError, ValueError):
            return
        time.sleep(0.3)


def entries():
    out = []
    try:
        with open(os.path.join(folder(), "timeline.jsonl"), encoding="utf-8") as file:
            for line in file:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass        # a line cut off by a crash
    except OSError:
        pass
    voices = {}
    for e in out:               # later corrections win
        if e.get("kind") == "voices":
            voices.update(e["ids"])
    for e in out:
        if e.get("id") in voices:
            e["voice"] = voices[e["id"]]
    return sorted((e for e in out if e.get("kind") != "voices"), key=lambda e: e["at"])


def moment(text, near):
    """HH:MM or HH:MM:SS as a time on the day of `near`."""
    parts = [int(p) for p in text.split(":")]
    parts += [0] * (3 - len(parts))
    day = list(time.localtime(near))
    day[3:6] = parts
    day[8] = -1
    return time.mktime(tuple(day))


def show(start=None, end=None):
    """The timeline as text, one line per entry."""
    found = entries()
    if not found:
        return "There is no record. Nothing was watched in this session, or keeping a record is turned off."
    last = found[-1]["at"]
    if start:
        found = [e for e in found if e["at"] >= moment(start, last) - 0.5]
    if end:
        limit = moment(end, last) + (59.5 if end.count(":") == 1 else 0.5)
        found = [e for e in found if e["at"] <= limit]
    if not found:
        return "Nothing is on record for that time."

    def clock(at):
        return time.strftime("%H:%M:%S", time.localtime(at))
    strips = [(e["look"], e["spans"]) for e in entries() if e["kind"] == "stills" and e.get("spans")]
    lines, size, day = [], 0, None
    for e in found:
        kind, line = e["kind"], None
        if kind == "start":
            line = f"--- started watching ({e['text']})"
        elif kind == "stop":
            line = f"--- stopped: {e['text']}"
        elif kind == "stills":
            path = os.path.join(folder(), e.get("picture", ""))
            taken = ", ".join(clock(t)[3:] for t in e["times"])
            line = (f"seen, look {e.get('look')}: {'burst of ' if e.get('burst') else ''}{len(e['times'])} still{'s' if len(e['times']) > 1 else ''} ({taken}) "
                    + (path if e.get("picture") and os.path.exists(path) else "(picture no longer kept)"))
        elif kind == "heard":
            words = sync.place(e["text"], sync.times(e["at"], e["text"], e.get("times"), e.get("to")), strips)
            line = f"heard{' voice ' + e['voice'] if e.get('voice') else ''}: \u201c{words}\u201d"
        elif kind in ("sounds", "title", "note", "remark", "asked"):
            line = {"sounds": "sounds: ", "title": "window title: ", "note": "note: ", "remark": "Claude said: ",
                    "asked": "the user asked on the frame: "}[kind] + e["text"]
        if line is None:
            continue
        date = time.strftime("%A %d %B", time.localtime(e["at"]))
        line = f"{clock(e['at'])} {line}"
        if date != day:
            day, line = date, f"[{date}]\n{line}"
        size += len(line) + 1
        if size > PAGE:
            lines.append(f"(more after {clock(e['at'])}: run it again with --from {clock(e['at'])})")
            break
        lines.append(line)
    return "\n".join(lines)
