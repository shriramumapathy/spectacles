# How it works

The details behind the [README](../README.md).

## When Claude looks

Claude picks one of four modes from what you ask, and you can switch by asking:

- **quiet**: speaks only when something is worth saying
- **narrate**: a running commentary
- **interval**: checks in every so often
- **video**: watches a film, a show or a match along with you

Outside of video, Claude gets a picture when something has changed and settled. Blinking cursors, spinners and clocks with seconds are ignored.

A video is noticed by itself. It sends a strip of up to six stills about every 15 seconds, picked where the picture changed most. When the cuts come fast, the strips come sooner and hold up to nine. When something moves quickly inside a scene, four more stills within about a second follow it. When a short video loops, the repeats are skipped.

**Words and pictures stay together.** A strip waits up to 8 seconds for the words that belong to it, and every line says which still was on screen when it was spoken.

**Following a window.** When the window is hidden, or something covers its middle, Claude stops seeing. When you scroll or go full screen, the video is found again. A full-screen tab folds away to a small striped corner after a few seconds. Point at it to get the buttons back.

**Who is speaking (experimental, off).** Turn on `voices`, and Claude hears voices as A, B, C and so on, told apart by sound on your computer. Without it, Claude has to work out the speaker from what is said, and should call it a guess. It only knows names from captions, titles and what people call each other. Loud music, shouting, quick back-and-forth and people talking over each other cause mistakes. `A?` means probably A. The letters settle as more is heard, so earlier lines can still get a better one. When another video starts, new letters are used.

## What happens to the sound

- Claude hears everything your computer plays while sound is on, not only the video. That includes calls and notifications. It never uses the microphone.
- Speech is turned into text on your computer. The sound itself is held in memory for some seconds, and never saved or sent. Voices are compared in memory too, and forgotten when listening stops. The text goes to Anthropic as part of your conversation.
- The frame says when Claude can hear. Pausing, stopping, or losing Claude ends the listening at once. During a pause the speech model stays loaded, with the sound shut. The last sound it already had may still be turned into text, for up to 45 seconds.
- If a call is playing, tell the people on it.
- Listening uses about 1 GB of memory. The model loads while you pick the box, and nothing is heard before that.

## What happens to the pictures

- Only what is inside your box is ever saved or sent. To find the video and keep the box on it, the program also looks at the rest of the screen or window, in memory only. On Wayland and macOS, the system hands it your whole monitor.
- Your screen is compared with itself on your computer two to eight times a second. Claude gets a picture only when something has changed and settled, or on your interval.
- Pictures that Claude looks at go to Anthropic as part of your conversation, like any image you paste. Claude Code also keeps copies on your computer, in its folder for that conversation under `~/.claude/projects`. Those stay after you stop.
- The plugin's own files wait in a private folder that only your user account can open, in memory where your system provides it. The newest 12 files are kept, and all are deleted when watching stops.
- The record is separate. It holds copies of the pictures Claude got and the transcript, in `~/.cache/spectacles/record`, which only your user account can open. It is deleted when the Claude session ends, unless you choose to keep it for a day, a week or a month. What is past that time goes when you next start Claude Code or a watch. If the session ends badly, it is deleted the next time you start Claude Code a day or more later. Pictures take up to 500 MB, then the oldest go. Set `record` to off to keep none.
- If you clicked a window or a video (not on Wayland), Claude also gets that window's title, which can name the page you have open. Set `titles` to off to stop that.
- Nothing is captured while paused, or while Claude is disconnected. After five minutes without Claude, watching ends.
- The plugin itself makes no network connections, except to download the speech engine if you agree to it.

## Where the token counts come from

They come from the files Claude Code keeps of its own conversations. The plugin takes only the counts, stores them with the record, and deletes them with it. With `record` off, there are none. Most of the tokens are input read again from the cache, which costs far less than new input, so the breakdown shows shares of cost too.

## What it runs on your computer

- `agents/watcher.md` is the helper agent. Its only tool is "wait for the next look", so nothing on your screen can talk it into doing anything but speak. `scripts/watch.py _tools` is the small local server behind that tool. Claude Code runs it whenever the plugin is on, and it does nothing until you start watching.
- `scripts/watch.py` draws the box and takes the pictures. It runs in the background only while you are watching.
- With sound on, the same program starts a second copy of itself that listens. It uses [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) with the Silero, CED, [WeSpeaker](https://github.com/wenet-e2e/wespeaker) CAM++ and [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (NVIDIA, CC BY 4.0) models. They come from PyPI and the sherpa-onnx releases on GitHub. Each file is pinned to one version, and is thrown away if its SHA-256 fingerprint doesn't match.
- `hooks/keep_up.py` runs when you send a message and when Claude finishes answering. If that conversation is the one watching, it adds the fresh picture and transcript to your message, and shows answers to questions typed on the frame. When that conversation ends, it stops the watch, and deletes the record unless you chose to keep it longer. In any other conversation it does nothing.
- `hooks/allow.py` runs when Claude uses a `python3` command, opens a PNG from a folder named `live` or `record`, or the helper asks for the next look. It skips the permission prompt for exactly three things: opening a picture from your box, this plugin's own follow-up commands such as pause and stop, and the helper's one tool. It has no say in anything else. Starting a watch always needs you to draw the box. Turning sound on later, downloading the speech engine, and changing the `record` or `titles` settings are never skipped.

Settings are kept in `~/.config/spectacles/settings.json`.
