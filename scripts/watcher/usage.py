"""What a watch cost: tokens by task and by model.

The numbers come from the transcripts Claude Code keeps of its own sessions.
Only counts are taken from them. The result is stored next to the timeline,
so it goes when the record goes.
"""

import glob
import json
import os
import re
import time

from . import record

WATCHING, REMARKS, NOTES = "Watching, nothing to say", "Making remarks", "Writing the helper's notes"
START, POSTING, ANSWERS, WRAP, UPKEEP = ("Getting started", "Posting remarks in the chat", "Answering you",
                                         "Wrapping up", "Keeping the watch going")
TASKS = (START, WATCHING, REMARKS, POSTING, ANSWERS, NOTES, WRAP, UPKEEP)

# Dollars per million tokens at Anthropic's API prices of December 2026: (family, from version):
# (fresh input, output, read from cache). Writing to the cache costs 1.25 or 2 times fresh input.
PRICES = {("fable", (5, 2)): (8, 40, 0.2), ("opus", (5, 5)): (4, 20, 0.2), ("sonnet", (5, 5)): (2, 10, 0.1),
          ("haiku", (5, 5)): (0.1, 0.5, 0.01)}
PARTS = ("fresh", "saved", "cached", "out")


def _lines(path):
    try:
        with open(path, encoding="utf-8") as file:
            for line in file:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    yield entry
    except OSError:
        return


def _time(entry):
    try:
        text = entry["timestamp"][:19]
        return time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (KeyError, TypeError, ValueError):
        return 0.0


def _model(name):
    """(family, version), such as ("sonnet", (5, 6))."""
    found = re.match(r"claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?!\d)", name or "")
    return (found.group(1), (int(found.group(2)), int(found.group(3) or 0))) if found else (name or "unknown", (0, 0))


def _name(model):
    family, (major, minor) = _model(model)
    return f"{family.capitalize()} {major}{f'.{minor}' if minor else ''}" if major else family


def _price(model):
    family, version = _model(model)
    fits = [(least, price) for (name, least), price in PRICES.items() if name == family and version >= least]
    return max(fits)[1] if fits else None


def _add_call(calls, entry):
    """One answer from Claude is spread over several lines, each with the count so far."""
    message = entry["message"]
    use = message.get("usage") or {}
    call = calls.setdefault(message.get("id") or entry.get("uuid"), {"tools": [], "at": _time(entry)})
    kinds = use.get("cache_creation") or {}
    call.update(model=message.get("model"), fresh=use.get("input_tokens") or 0,
                saved=use.get("cache_creation_input_tokens") or 0, hour=kinds.get("ephemeral_1h_input_tokens") or 0,
                cached=use.get("cache_read_input_tokens") or 0, out=use.get("output_tokens") or 0)
    for block in message.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            call["tools"].append((block.get("name") or "", block.get("input") or {}, block.get("id")))
    return call


def _ours(name, given):
    """Whether a tool call belongs to this plugin."""
    if name in ("Bash", "Monitor"):
        return "/scripts/watch.py" in str(given.get("command"))
    if name == "Read":
        return bool(re.search(r"/spectacles/(record|live)/[^/]+\.png$", str(given.get("file_path"))))
    return name in ("Agent", "Task") and given.get("subagent_type") == "spectacles:watcher"


def _said(entry):
    """What set off a turn: a message or a notification. None for anything else."""
    if entry.get("type") == "attachment":
        inner = entry.get("attachment") or {}
        return inner.get("prompt") if inner.get("type") == "queued_command" else None
    if entry.get("type") != "user" or entry.get("isMeta"):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = " ".join(b.get("text") or "" for b in content if isinstance(b, dict))
    return content if isinstance(content, str) else None


def _turns(path):
    """The main conversation as [(what set it off, its calls)]."""
    turns = []
    for entry in _lines(path):
        said = _said(entry)
        if isinstance(said, str):
            turns.append((said, {}))
        elif entry.get("type") == "assistant" and turns and (entry.get("message") or {}).get("usage"):
            _add_call(turns[-1][1], entry)
    # An answer that goes on after a message arrived halfway belongs to where it began.
    seen = set()
    for _said_, calls in turns:
        for key in [k for k in calls if k in seen]:
            del calls[key]
        seen.update(calls)
    return [(said, list(calls.values())) for said, calls in turns]


def _task_ids(path):
    """{id of a tool call: id of the background task it started}. Remarks arrive under the second one only."""
    out = {}
    for entry in _lines(path):
        result = entry.get("toolUseResult")
        number = isinstance(result, dict) and (result.get("taskId") or result.get("agentId"))
        content = (entry.get("message") or {}).get("content") if number else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                out[block.get("tool_use_id")] = number
    return out


def _task(said, calls, ids, watching):
    """The task a turn of the main conversation was for, or None if it had nothing to do with watching."""
    tools = [(name, given) for call in calls for name, given, _id in call["tools"]]
    ours = [_ours(*tool) for tool in tools]
    if any(re.search(r'/scripts/watch\.py"? start\b', str(given.get("command")))
           for (name, given), mine in zip(tools, ours) if mine):
        return START
    if "<task-notification>" in said:
        if not any(i and i in said for i in ids):
            return None
        if "[spectacles] asked on the frame" in said:
            return ANSWERS
        if "[spectacles] ended" in said or "<status>completed" in said:
            return WRAP
        return POSTING if "[spectacles] remark" in said else UPKEEP
    if any(ours):
        return ANSWERS
    # While watching, a plain answer most likely used the picture that came with the question.
    return ANSWERS if watching and not tools else None


def _helpers(path):
    """{id of the call that started it: its calls} for every helper of this session."""
    out = {}
    for meta in glob.glob(os.path.join(glob.escape(path[:-len(".jsonl")]), "subagents", "agent-*.meta.json")):
        try:
            with open(meta, encoding="utf-8") as file:
                about = json.load(file)
        except (OSError, ValueError):
            continue
        if about.get("agentType") == "spectacles:watcher":
            calls = {}
            for entry in _lines(meta[:-len(".meta.json")] + ".jsonl"):
                if entry.get("type") == "assistant" and (entry.get("message") or {}).get("usage"):
                    _add_call(calls, entry)
            out[about.get("toolUseId")] = list(calls.values())
    return out


def _count(watch, task, call):
    if not call["model"] or call["model"].startswith("<"):
        return          # made up by Claude Code itself, not by a model
    row = watch["rows"].setdefault(f"{task}|{call['model']}", dict.fromkeys(("calls", "cost") + PARTS, 0))
    price = _price(call["model"])
    row["calls"] += 1
    for part in PARTS:
        row[part] += call[part]
    if price and row["cost"] is not None:
        fresh, out, cached = price
        row["cost"] += (call["fresh"] * fresh + (call["saved"] - call["hour"]) * fresh * 1.25
                        + call["hour"] * fresh * 2 + call["cached"] * cached + call["out"] * out) / 1e6
    else:
        row["cost"] = None
    watch["end"] = max(watch["end"], call["at"])


def measure(path):
    """Every watch in a session: [{start, end, rows: {"task|model": counts}}]."""
    watches, ids, watching = [], set(), False
    helpers, tasks = _helpers(path), _task_ids(path)
    for said, calls in _turns(path):
        if "[spectacles] ended" in said:
            watching = False
        task = _task(said, calls, ids, watching)
        if not task or not calls:
            continue
        if task == START:
            watches.append({"start": calls[0]["at"], "end": 0, "rows": {}})
            watching = True
        if not watches:
            continue
        for call in calls:
            _count(watches[-1], task, call)
            for name, given, number in call["tools"]:
                if _ours(name, given) and name != "Read":
                    ids.update((number, tasks.get(number)))
                for one in helpers.pop(number, []):
                    does = next((given for name, given, _id in one["tools"] if name.endswith("__next")), None)
                    _count(watches[-1], NOTES if does is None else REMARKS if (does.get("remark") or "").strip()
                           else WATCHING, one)
    return watches


def _store(watches):
    """Add these to the ones on record, which may come from earlier sessions."""
    path = os.path.join(record.folder(), record.USAGE)
    kept = {str(w["start"]): w for w in record.usages()}
    kept.update((str(w["start"]), w) for w in watches)
    kept = sorted(kept.values(), key=lambda w: w["start"])
    try:
        with open(path + ".new", "w", encoding="utf-8") as file:
            json.dump(kept, file)
        os.chmod(path + ".new", 0o600)
        os.replace(path + ".new", path)
    except OSError:
        pass
    return kept


def _total(rows, part):
    return sum(row[part] for row in rows)


def _tokens(row):
    return sum(row[part] for part in PARTS)


def _percent(part, whole):
    share = 100 * part / whole if whole else 0
    return f"{share:.0f}%" if share >= 1 or not share else "<1%"


def _table(watch):
    rows = {tuple(key.split("|", 1)): row for key, row in watch["rows"].items()}
    every, whole = list(rows.values()), sum(_tokens(row) for row in rows.values())
    priced = all(row["cost"] is not None for row in every)
    cost = _total(every, "cost") if priced else 0
    out = ["| Task | Model | Calls | Tokens | Share of tokens |" + (" Share of cost |" if priced else ""),
           "| - | - | - | - | - |" + (" - |" if priced else "")]
    for (task, model), row in sorted(rows.items(), key=lambda r: TASKS.index(r[0][0])):
        out.append(f"| {task} | {_name(model)} | {row['calls']} | {_tokens(row):,} | {_percent(_tokens(row), whole)} |"
                   + (f" {_percent(row['cost'], cost)} |" if priced else ""))
    out += ["", "| Model | New input | Input read again from cache | Output | Total |", "| - | - | - | - | - |"]
    for model in sorted({model for _task_, model in rows}):
        mine = [row for (_task_, name), row in rows.items() if name == model]
        out.append(f"| {_name(model)} | {_total(mine, 'fresh') + _total(mine, 'saved'):,} | "
                   f"{_total(mine, 'cached'):,} | {_total(mine, 'out'):,} | {sum(map(_tokens, mine)):,} |")
    out += ["", f"Total: {whole:,} tokens" + (f", about ${cost:.2f} at API prices. A Claude plan doesn't charge per "
                                             "token. It counts toward the plan's limits instead." if priced else ".")]
    return out


def update():
    """Count what the session behind the record used, and store it. Returns every watch counted so far."""
    try:
        with open(os.path.join(record.folder(), record.TRANSCRIPT), encoding="utf-8") as file:
            path = file.read().strip()
    except OSError:
        path = ""
    return _store(measure(path) if path.endswith(".jsonl") else [])


def _clock(at):
    return time.strftime("%H:%M", time.localtime(at))


def _breakdown(watch):
    return [f"The watch from {_clock(watch['start'])}, counted up to {_clock(watch['end'])}. The answer being written "
            "now is not in it yet.", ""] + _table(watch)


def show():
    """The last watch, by task and model."""
    if not os.path.isdir(record.folder()):
        return ("There is no token breakdown. It is kept with the record of a watch, and there is none: nothing was "
                "watched in this session, the record was deleted, or keeping one is turned off.")
    kept = update()
    if not kept:
        return "The token counts could not be found in Claude Code's own files."
    return "\n".join(_breakdown(kept[-1]))


def _watches(counted):
    """Every watch still on record, oldest first, each with its counts if there are any."""
    out = []
    for entry in record.entries():
        kind = entry["kind"]
        if kind == "start":
            cost = next((w for w in reversed(counted) if w["start"] <= entry["at"]), None)
            if out and cost and out[-1]["cost"] is cost:
                if not out[-1]["stopped"]:
                    continue            # the same watch, with a new record
                cost = None             # another one, that could not be counted
            out.append({"start": entry["at"], "end": entry["at"], "mode": entry["text"], "titles": [], "looks": 0,
                        "lines": 0, "stopped": False, "cost": cost})
        if not out:
            continue            # its beginning is already gone
        watch = out[-1]
        watch["end"] = max(watch["end"], entry["at"])
        if kind == "title" and entry["text"] not in watch["titles"]:
            watch["titles"].append(entry["text"])
        watch["looks"] += kind == "stills" and not entry.get("burst")
        watch["lines"] += kind == "heard"
        watch["stopped"] = watch["stopped"] or kind == "stop"
    return out


def _what(watch):
    if not watch["titles"]:
        return f"A box ({watch['mode']})"
    title, more = " ".join(watch["titles"][0].replace("|", "/").split()), len(watch["titles"]) - 1
    return (title[:57] + "..." if len(title) > 60 else title) + (f", and {more} more" if more else "")


def _length(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m {seconds:02d}s"


def history(number=None, keep="session"):
    """Every watch still on record with what it cost, newest first. Or all about one of them."""
    watches = _watches(update()) if os.path.isdir(record.folder()) else []
    if not watches:
        return ("No watches are on record. Nothing was watched in this session, the record was deleted, or keeping one "
                f"is turned off. The record setting is {keep}.")
    watches.reverse()
    if number is not None:
        if not 1 <= number <= len(watches):
            return f"There is no watch {number}. The numbers go from 1, the newest, to {len(watches)}."
        watch = watches[number - 1]
        out = [f"{_what(watch)}, {time.strftime('%A %d %B', time.localtime(watch['start']))}", ""]
        return "\n".join(out + (_breakdown(watch["cost"]) if watch["cost"] else ["Its tokens could not be counted."]))
    out = ["| # | When | What | Length | Looks | Lines heard | Tokens | Cost |", "| - | - | - | - | - | - | - | - |"]
    tokens, dollars, partly = 0, 0.0, False
    for i, watch in enumerate(watches, 1):
        rows = list(watch["cost"]["rows"].values()) if watch["cost"] else []
        used = sum(map(_tokens, rows))
        priced = bool(rows) and all(row["cost"] is not None for row in rows)
        cost = _total(rows, "cost") if priced else 0
        tokens, dollars, partly = tokens + used, dollars + cost, partly or not priced
        out.append(f"| {i} | {time.strftime('%d %b, %H:%M', time.localtime(watch['start']))} | {_what(watch)} | "
                   f"{_length(watch['end'] - watch['start'])}{'' if watch['stopped'] else ' so far'} | {watch['looks']} | "
                   f"{watch['lines']} | {f'{used:,}' if rows else 'not known'} | "
                   f"{f'${cost:.2f}' if priced else 'not known'} |")
    out += ["", f"Total: {tokens:,} tokens, about ${dollars:.2f} at API prices"
                + (", without the ones not known" if partly else "") + ". A Claude plan doesn't charge per token. It "
                "counts toward the plan's limits instead. Questions asked after a watch are included.",
            f"The record setting is {keep}, so " + ("these go when this Claude session ends." if keep not in record.KEEP
                                                    else f"each is kept for a {keep}.")]
    return "\n".join(out)
