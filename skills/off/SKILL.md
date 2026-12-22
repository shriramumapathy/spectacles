---
name: "off"
description: Stop watching the user's screen. Use when a screen watch started with /spectacles:on is running and the user says to stop watching, stop looking, or close their screen box.
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" stop)
---

Run this, exactly as written:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" stop
```

Then tell the user in one line that you can no longer see their screen. The watcher agent, if there is one, then reports back with its notes. Turn those into a short recap that fits what they watched, or skip it if there is nothing worth keeping.
