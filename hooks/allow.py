#!/usr/bin/env python3
"""Skip the permission prompt for three things only: opening a picture this plugin
saved, running this plugin's own follow-up commands, and the watcher
agent's one tool, which waits for the next look. Anything else
gets no opinion, so Claude Code's normal rules apply.

Not on the list: starting a watch (which always needs the user to draw a box),
turning sound on, downloading the speech engine, and changing how long the record
is kept or whether window titles are read.
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from watcher import record, runtime  # noqa: E402

SCRIPT = os.path.join(ROOT, "scripts", "watch.py")
COMMAND = re.compile(
    r'python3 "?(?P<script>[^"\s][^"]*?)"? '
    r"(?:events(?: --looks)?|stop|pause|resume|status|look|usage|history(?: [0-9]{1,3})?|personas|set(?: --mode (?:quiet|narrate|interval|video)| --sound off| --every [0-9]{1,4}[sm]?"
    r"| --persona [a-z]{2,12})+"
    r"|record(?: --(?:from|to) [0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?){0,2}|record delete"
    r"|settings(?: (?:detail|model|voices|mixups|usage|speech|persona|chat) [a-z]{2,12})*"
    r"|settings custom '[^'\x00-\x1f]{1,1200}'"
    r"|brief '[^'\x00-\x1f]{1,1500}')")
NEXT = "mcp__plugin_spectacles_watcher__next"
FRAME = re.compile(r"([0-9]{4,})(-close|-now|-burst)?\.png")


def follows_up(command):
    found = COMMAND.fullmatch(command)
    return bool(found) and runtime.same_path(found.group("script"), SCRIPT)


def verdict(call):
    tool, data = call.get("tool_name"), call.get("tool_input") or {}
    if tool == "Read":
        path = data.get("file_path") or ""
        name = FRAME.fullmatch(os.path.basename(path))
        if name and runtime.same_path(os.path.dirname(path), runtime.frames()) and not os.path.islink(path):
            # Claude is opening this frame, so the watcher may send another.
            if name.group(2) != "-now":
                runtime.ask(timeout=1, do="seen", look=int(name.group(1)))
            return "a frame from the box the user chose"
        if (record.STILL.fullmatch(os.path.basename(path)) and runtime.same_path(os.path.dirname(path), record.folder())
                and not os.path.islink(path)):
            return "a picture from the record of the box the user chose"
    elif tool in ("Bash", "Monitor") and follows_up((data.get("command") or "").strip()):
        if re.search(r" events(?: --looks)?$", data["command"].strip()):
            # Only this session gets fresh looks added to the user's messages.
            runtime.ask(timeout=1, do="owner", session=call.get("session_id"),
                        transcript=call.get("transcript_path"))
        return "a follow-up command for the box the user chose"
    elif tool == NEXT:
        return "the next look at the box the user chose"
    return None


def main():
    runtime.utf8()
    try:
        reason = verdict(json.load(sys.stdin))
    except (ValueError, OSError):
        return
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "allow",
            "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
