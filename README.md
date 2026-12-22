<img src="assets/icon.png" width="96" alt="">

# Spectacles for Claude

Pick a video, a window or any part of your screen. Claude watches it and speaks up when there is something worth saying, beside the box or in your chat, until you tell it to stop. It can listen along too.

![A video page with striped tape around the player. A tab above reads "Claude can see this box", with Ask, Pause and Stop buttons. A caption below holds a remark from Claude.](docs/frame.png)

```
/spectacles:on
/spectacles:on tell me the moment a test fails, and why
/spectacles:on narrate my Figma work and flag anything misaligned
/spectacles:on check this render every 2 minutes
/spectacles:on watch this film with me, with sound
```

## Install

In Claude Code:

```
/plugin marketplace add shriramumapathy/spectacles
/plugin install spectacles@spectacles
```

You need Linux with Python 3.8 or newer. There is nothing to compile and no Python package to install. Sound is an optional extra, described below.

| Desktop | What it uses | Usually already there? |
| - | - | - |
| X11 | libX11, libXrandr, cairo | Yes |
| Wayland | The same, plus XWayland, PyGObject, the GStreamer PipeWire plugin and your desktop's screen sharing portal | It varies. If something is missing, Claude tells you what to install. |

## Where it works

| | |
| - | - |
| Claude Code in a terminal, on Linux | Yes |
| Claude desktop app for Linux (beta), local session | Should work, not yet tested |
| Wayland on GNOME and KDE | Should work, not yet tested on a real one |
| Cloud sessions on claude.ai/code | No. Claude runs on a remote machine that can't see your screen. |
| macOS and Windows | Not yet |

## Using it

1. Run `/spectacles:on`. Say what to look for, or leave it out and Claude works it out from what you are doing.
2. Click the video, which is outlined if one is playing. Or drag a box. On X11 you can also click a window to use all of it. Ctrl+A takes the whole screen, and Esc cancels.
3. Carry on. Claude speaks up when it has something to say, and is silent otherwise.

A striped frame marks exactly what Claude can see. The stripes move one step each time Claude gets a picture, and turn grey whenever it can't see. **Ask**, **Pause** and **Stop** are on the frame. You can also just say so in the chat, or run `/spectacles:off`.

**Talk to it.** Click Ask, or Claude's caption, and type. The answer appears beside the box and in the chat. Whatever you type in the chat while watching also brings Claude a fresh picture and the last minute or so of what was said, so "what is he talking about?" gets an answer about this very moment.

Claude picks one of four modes from what you ask, and you can switch by asking:

- **quiet**: speaks only when something is worth saying
- **narrate**: a running commentary
- **interval**: checks in every so often
- **video**: watches a film, a show or a match along with you

**The box stays with what you picked.** On X11, if you clicked a video or a window, the box moves along with it, and finds the video again when you scroll or go full screen. When the window is hidden, or something covers its middle, Claude stops seeing. A box you dragged marks a place on the screen instead, so whatever you move into it is seen. On Wayland, every box marks a place.

## Watching a video together

Say `/spectacles:on watch this with me`, then click the player. If you forget to mention that it is a video, Claude notices by itself. A full-screen tab folds away to a small striped corner after a few seconds. Point at it to get the buttons back.

Claude doesn't see motion. About every 15 seconds it gets a strip of up to six stills, picked where the picture changed most. With sound on, it also gets a transcript of what was said and a guess at sounds such as music or laughter. So it follows the story and the jokes, some seconds behind you, but it can't judge a melody, a tone of voice or a fast move between two stills. When a short video loops, the repeats are skipped. When the cuts come fast, the strips come sooner and hold up to nine stills.

**Fast moments.** When something moves quickly inside a scene, Claude also gets a burst: four stills within about a second. It still misses things. Then it should tell you what it saw before and after, and not make up the middle.

**Words and pictures stay together.** A strip waits up to 8 seconds for the words that belong to it, and every line says which still was on screen when it was spoken.

**Who is speaking (experimental, off).** Turn on `voices`, and Claude hears voices as A, B, C and so on, told apart by sound on your computer. Without it, Claude has to work out the speaker from what is said, and should call it a guess. It only knows names from captions, titles and what people call each other. Loud music, shouting, quick back-and-forth and people talking over each other cause mistakes. `A?` means probably A. The letters settle as more is heard, so earlier lines can still get a better one. When another video starts, new letters are used.

**Ask about it afterwards.** Everything Claude saw and heard goes into a record with exact times, so "who said that?" or "give me a shot by shot rundown" gets answered from what was really there. The record is deleted when your Claude session ends, or when you ask. To keep it longer, say "remember watches for a week", or set `record`.

**Sound is optional and off until you ask for it.** The first time, Claude asks before downloading a speech engine. Watching goes on during the download, and sound turns on by itself when it is ready:

| | Download | Kept on disk |
| - | - | - |
| English (beta) and 24 other European languages | 565 MB | 730 MB |

The languages are Bulgarian, Croatian, Czech, Danish, Dutch, English, Estonian, Finnish, French, German, Greek, Hungarian, Italian, Latvian, Lithuanian, Maltese, Polish, Portuguese, Romanian, Russian, Slovak, Slovenian, Spanish, Swedish and Ukrainian. Claude notices which one it is. English is the one that has been tested most. For anything else, Claude still has the picture and the captions.

**Try another speech model.** Download one from the [sherpa-onnx models](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models), unpack it, and run `/spectacles:settings speech /full/path/to/the/folder`. These kinds work: transducers (files named encoder, decoder and joiner), Whisper (encoder and decoder) and NeMo CTC (model). Each also needs its tokens file. Other languages are possible this way, but the plugin isn't tested with them, and it can't check what you downloaded, so use a source you trust. `speech default` goes back.

Listening uses about 1 GB of memory. The models load while you pick the box, so Claude can hear almost as soon as it can see. Nothing is heard before that. It needs PulseAudio, or PipeWire with its PulseAudio service, which most Linux desktops have. To delete it, ask Claude to remove hearing, or delete `~/.local/share/spectacles`.

Some streaming services block screen capture, so Claude sees black. It can still listen.

## Who does the talking

Pick a persona for the tone and for how much it talks:

| Persona | What it is like | Speaks at most |
| - | - | - |
| **friend** | easygoing company, a few remarks | about every 35 seconds, less in long videos |
| commentator | live play-by-play | about every 8 seconds |
| heckler | dry jokes at the video's expense | about every 20 seconds |
| editor | how it is made: cuts, sound, structure | about once a minute |
| lookout | nearly silent, only what you would have missed | about every 3 minutes |
| custom | your own words | as you say |

For one watch, just say it: `/spectacles:on heckle this film with me`. To keep one, ask for it or use `/spectacles:settings`. For your own, describe it, as in "talk like a nervous football coach, only when it matters".

Remarks on a video show beside the box. To have them in the chat too, set `chat` to on.

## Settings

Run `/spectacles:settings` to see and change them, or just ask, for example "look more closely" or "don't keep a record". They apply right away and stay for later sessions. A new `model` counts from the next watch, unless you ask Claude to switch during one.

| Setting | Choices | What it does |
| - | - | - |
| `persona` | **friend**, commentator, heckler, editor, lookout, custom | Tone, and how often it speaks |
| `custom` | your own text | Instructions for your own persona |
| `chat` | **auto**, on, off | Whether remarks also go to the chat. Auto keeps remarks on a video beside the box, except important ones |
| `record` | off, **session**, day, week, month | How long the memory of a watch is kept: pictures, transcript and token counts |
| `model` | haiku, **sonnet**, opus, fable | Which Claude does the watching. Haiku is the cheapest, and Opus and Fable cost the most |
| `detail` | low, **normal**, high | How closely Claude looks at video. High catches more cuts and uses up to about three times the tokens. Low uses about half. |
| `voices` | on, **off** | Experimental: tell voices apart |
| `mixups` | **on**, off | Catch lines written in the wrong alphabet, and redo or drop them |
| `usage` | on, **off** | Show what a watch cost in tokens every time one ends. Off, you see it only when you ask |
| `speech` | **default**, or a folder | The built-in speech model, or one of your own, see above |
| `titles` | **on**, off | Read the title of the window you picked, to notice a new video and get names right |

They live in `~/.config/spectacles/settings.json`.

## What happens to the sound

- Claude hears everything your computer plays while sound is on, not only the video. That includes calls and notifications. It never uses the microphone.
- Speech is turned into text on your computer. The sound itself is held in memory for some seconds, and never saved or sent. Voices are compared in memory too, and forgotten when listening stops. The text goes to Anthropic as part of your conversation.
- The frame says when Claude can hear. Pausing, stopping, or losing Claude ends the listening at once. During a pause the speech model stays loaded, with the sound shut. The last sound it already had may still be turned into text, for up to 45 seconds.
- If a call is playing, tell the people on it.

## What happens to the pictures

- Only what is inside your box is ever saved or sent. To find the video and keep the box on it, the program also looks at the rest of the screen or window, in memory only. On Wayland, the desktop hands it your whole monitor.
- Your screen is compared with itself on your computer two to four times a second. Claude gets a picture only when something has changed and settled, or on your interval.
- Pictures that Claude looks at go to Anthropic as part of your conversation, like any image you paste. Claude Code also keeps copies on your computer, in its folder for that conversation under `~/.claude/projects`. Those stay after you stop.
- The plugin's own files wait in a private folder that only your user account can open, in memory where your system provides it. The newest 12 files are kept, and all are deleted when watching stops.
- The record is separate. It holds copies of the pictures Claude got and the transcript, in `~/.cache/spectacles/record`, which only your user account can open. It is deleted when the Claude session ends, unless you choose to keep it for a day, a week or a month. What is past that time goes when you next start Claude Code or a watch. If the session ends badly, it is deleted the next time you start Claude Code a day or more later. Pictures take up to 500 MB, then the oldest go. Set `record` to off to keep none.
- If you clicked a window or a video on X11, Claude also gets that window's title, which can name the page you have open. Set `titles` to off to stop that.
- Nothing is captured while paused, or while Claude is disconnected. After five minutes without Claude, watching ends.
- The plugin itself makes no network connections, except to download the speech engine if you agree to it.

## What it costs

A helper agent does the looking, so your main conversation spends tokens only on remarks and your questions. The helper runs on Claude Sonnet, whatever model your conversation uses. The `model` setting changes that. When you ask for a rundown afterwards, your main conversation opens the pictures itself. Each picture the helper gets uses tokens like any other image, whether or not it says something. A calm box costs little. A video sends a strip about every 15 to 20 seconds, or up to 240 an hour, and more often while the cuts come fast. A long film uses a lot of tokens, so ask for a longer gap, such as "every 30 seconds", if that matters to you. Blinking cursors, spinners and clocks with seconds are ignored. A smaller box is cheaper and easier for Claude to read.

**See the numbers when you want them.** `/spectacles:history` lists every watch still on record: when it was, what you watched, how long, and its tokens and cost. `/spectacles:history 2` breaks the second newest down by task, such as watching, making remarks or answering you, and by model. "How many tokens was that?" does the same for the last one. The list reaches as far back as the `record` setting: this session, or up to a month.

**Remarks in the chat cost extra.** Each one makes Claude read the whole conversation again, which can cost more than the watching itself. That is why remarks on a video stay beside the box. If you set `chat` to on, start in a fresh conversation. The commentator also costs more than the others, because it looks more often.

Most of the tokens are input read again from the cache, which costs far less than new input, so the breakdown shows shares of cost too. The dollar figure is an estimate at API prices from December 2026. A Claude plan doesn't charge per token.

The numbers come from the files Claude Code keeps of its own conversations. The plugin takes only the counts, stores them with the record, and deletes them with it. With `record` off, there are none. Set `usage` to on to get the full table after every watch.

## What it runs on your computer

- `agents/watcher.md` is the helper agent. Its only tool is "wait for the next look", so nothing on your screen can talk it into doing anything but speak. `scripts/watch.py _tools` is the small local server behind that tool. Claude Code runs it whenever the plugin is on, and it does nothing until you start watching.
- `scripts/watch.py` draws the box and takes the pictures. It runs in the background only while you are watching.
- With sound on, the same program starts a second copy of itself that listens. It uses [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) with the Silero, CED, [WeSpeaker](https://github.com/wenet-e2e/wespeaker) CAM++ and [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (NVIDIA, CC BY 4.0) models. They come from PyPI and the sherpa-onnx releases on GitHub. Each file is pinned to one version, and is thrown away if its SHA-256 fingerprint doesn't match.
- `hooks/keep_up.py` runs when you send a message and when Claude finishes answering. If that conversation is the one watching, it adds the fresh picture and transcript to your message, and shows answers to questions typed on the frame. When that conversation ends, it stops the watch and deletes the record. In any other conversation it does nothing.
- `hooks/allow.py` runs when Claude uses a `python3` command, opens a PNG from a folder named `live` or `record`, or the helper asks for the next look. It skips the permission prompt for exactly three things: opening a picture from your box, this plugin's own follow-up commands such as pause and stop, and the helper's one tool. It has no say in anything else. Starting a watch always needs you to draw the box. Turning sound on later, downloading the speech engine, and changing the `record` or `titles` settings are never skipped.

## If something goes wrong

- **Asked for permission over and over**: check that the plugin's hook is on, under `/hooks`.
- **"No desktop was found"**: start Claude Code from a terminal on your desktop, not over SSH. If you use Claude Code's sandbox, it may be blocking access to your display.
- **Claude can't hear**: check that sound is playing on this computer, not on a TV or phone you are casting to.
- **Claude misses small text**: draw a smaller box.
- **The wrong thing is outlined as the video**: drag a box instead.

## Development

```bash
python3 -m unittest discover -s tests
```

Tests that need a display use Xvfb and xdotool, and for following windows also openbox, wmctrl and ffplay. They are skipped without them. The speech test needs PulseAudio, the installed engine and `SPECTACLES_SPEECH`, described in `tests/test_video.py`. `docs/platforms.md` explains how to add macOS or Windows.

MIT license.

Spectacles for Claude is an independent project. It is not made or endorsed by Anthropic.
