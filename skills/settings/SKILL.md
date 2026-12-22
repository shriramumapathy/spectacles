---
name: "settings"
description: Show or change how Spectacles watches - who does the talking (persona, tone and chattiness), whether remarks go to the chat, which Claude model does the watching, how closely it looks at video, telling voices apart, which speech model, the token table, and how long the memory of a watch is kept.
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
3. If the request is empty, show the settings as a short table: name, current value, what it does in a few words. Then ask what to change. With the AskUserQuestion tool, offer the four most useful ones: persona, chat, record (ask it as "How long should I remember a watch?") and detail, each with its choices and the current one marked. A question holds four choices, so for persona and record offer the ones they don't have now, with what each is like. Mention in one line that the Claude model, the speech model and the rest can be changed by asking. They can also type a tone of their own. Leave out what they did not pick.

If they describe a tone of their own, write it as one short paragraph of instructions, with the tone and how often to speak, and run `WATCH settings custom '...'`, in single quotes with no apostrophes inside. That also switches to it. Show them the text you saved.

Say what a change costs when it matters: high detail uses up to about three times the tokens for video. The commentator looks more often, and `chat on` makes each remark cost a reading of the whole chat. `voices` is experimental. Keeping the record for a day or longer leaves pictures of the screen and what was said on this computer after the session, readable only by this user, so say so. `speech` takes `default`, or the full path of a folder with a sherpa-onnx speech model of their own. Results with those vary. `WATCH settings reset` puts everything back.

Changes apply right away, also to a watch that is going on. The one exception is `model`, which counts from the next time a helper starts.
