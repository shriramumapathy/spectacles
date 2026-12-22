---
name: "settings"
description: Show or change how Spectacles watches - which Claude model does the watching, how closely it looks at video, telling voices apart, language, which speech model, the token table, and how long the record is kept.
argument-hint: "[what to change]"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" settings *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py" settings)
---

# Spectacles settings

What the user asked for:

<request>
$ARGUMENTS
</request>

`WATCH` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/watch.py"`. Type it out in full, as a command of its own.

1. Run `WATCH settings` to see the current values and what each allows.
2. If the request says what to change, run `WATCH settings NAME VALUE`, with more pairs after it if needed, and say in one line what is different now.
3. If the request is empty, show the settings as a short table: name, current value, what it does in a few words. Then ask what to change. With the AskUserQuestion tool, offer the four most useful ones: model, detail, record and voices, each with its choices and the current one marked. Leave out what they did not pick.

Say what a change costs when it matters: high detail uses up to about three times the tokens for video. A language is given as a code, so turn "Tamil" into `ta`. `WATCH settings reset` puts everything back.

Changes apply right away, also to a watch that is going on. The one exception is `model`, which counts from the next time a helper starts.
