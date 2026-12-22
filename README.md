# Spectacles for Claude

Draw a box on your screen. Claude watches what's inside it and comments in your chat, until you tell it to stop. It can also watch a video with you and listen along.

![A terminal with striped tape around part of it. A tab above reads "Claude can see this box", with Pause and Stop buttons.](docs/frame.png)

```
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

1. Run `/spectacles:on` and say what to look for.
2. Drag a box. On X11 you can also click a window to use all of it. Ctrl+A takes the whole screen, and Esc cancels.
3. Carry on. Claude speaks up in the chat.

A striped frame marks exactly what Claude can see. The stripes move one step each time Claude gets a picture, and turn grey whenever it can't see. **Pause** and **Stop** are on the frame. You can also just say so in the chat, or run `/spectacles:off`.

Claude picks one of four modes from what you ask, and you can switch by asking:

- **quiet**: speaks only when it sees what you asked for
- **narrate**: a running commentary
- **interval**: checks in every so often
- **video**: watches something that moves, along with you

The box marks a place on the screen, not a window. If you move something else into it, Claude sees that instead.

## Watching a video together

Say `/spectacles:on watch this with me`, then drag a box around the player, or press Ctrl+A for full screen. A full-screen tab folds away to a small striped corner after a few seconds. Point at it to get Pause and Stop back.

Claude doesn't see motion. About every 15 seconds it gets a strip of up to six stills, picked where the picture changed most. With sound on, it also gets a transcript of what was said and a guess at sounds such as music or laughter. So it follows the story and the jokes, some seconds behind you, but it can't judge a melody, a tone of voice or a fast move between two stills.

**Sound is optional and off until you ask for it.** The first time, Claude asks before downloading a speech engine:

| | Download | Kept on disk |
| - | - | - |
| English | 295 MB | 330 MB |
| Any language, including mixed (less accurate) | 255 MB | 210 MB |

It needs PulseAudio, or PipeWire with its PulseAudio service, which most Linux desktops have. To delete it, ask Claude to remove hearing, or delete `~/.local/share/spectacles`.

Some streaming services block screen capture, so Claude sees black. It can still listen.

## What happens to the sound

- Claude hears everything your computer plays while sound is on, not only the video. That includes calls and notifications. It never uses the microphone.
- Speech is turned into text on your computer. The sound itself is held in memory for some seconds, and never saved or sent. The text goes to Anthropic as part of your conversation.
- The frame says when Claude can hear. Pausing, stopping, or losing Claude ends the listening program at once.
- If a call is playing, tell the people on it.

## What happens to the pictures

- Only what is inside your box is ever saved or sent. On Wayland, the desktop hands the program your whole monitor, and it crops to the box in memory.
- Your screen is compared with itself on your computer about twice a second. Claude gets a picture only when something has changed and settled, or on your interval.
- Pictures that Claude opens go to Anthropic as part of your conversation, like any image you paste. Claude Code also keeps them in its transcript on your computer, as it does with the rest of the chat.
- The rest wait in a private folder that only your user account can open, in memory where your system provides it. The newest 12 files are kept, and all are deleted when watching stops.
- Nothing is captured while paused, or while Claude is disconnected. After five minutes without Claude, watching ends.
- The plugin itself makes no network connections, except to download the speech engine if you agree to it.

## What it costs

Each picture Claude opens uses tokens like any other image, and so does each reply. A calm box costs little. A box full of video in narrate mode sends a picture about every 12 seconds, and video mode sends a strip about every 15 seconds, or 240 an hour. A long film uses a lot of tokens, so ask for a longer gap, such as "every 30 seconds", if that matters to you. Blinking cursors, spinners and clocks with seconds are ignored. A smaller box is cheaper and easier for Claude to read.

## What it runs on your computer

- `scripts/watch.py` draws the box and takes the pictures. It runs in the background only while you are watching.
- With sound on, the same program starts a second copy of itself that listens. It uses [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) with the Silero, CED, and Moonshine or Whisper models. They come from PyPI and the sherpa-onnx releases on GitHub. Each file is pinned to one version, and is thrown away if its SHA-256 fingerprint doesn't match.
- `hooks/allow.py` runs when Claude uses a `python3` command or opens a PNG from a folder named `live`. It skips the permission prompt for exactly two things: opening a picture from your box, and this plugin's own follow-up commands such as pause and stop. It has no say in anything else. Starting a watch always needs you to draw the box. Turning sound on later and downloading the speech engine are never skipped.

## If something goes wrong

- **Asked for permission over and over**: check that the plugin's hook is on, under `/hooks`.
- **"No desktop was found"**: start Claude Code from a terminal on your desktop, not over SSH. If you use Claude Code's sandbox, it may be blocking access to your display.
- **Claude can't hear**: check that sound is playing on this computer, not on a TV or phone you are casting to.
- **Claude misses small text**: draw a smaller box.

## Development

```bash
python3 -m unittest discover -s tests
```

Tests that need a display use Xvfb and xdotool, and are skipped without them. The speech test needs PulseAudio, the installed engine and `SPECTACLES_SPEECH`, described in `tests/test_video.py`. `docs/platforms.md` explains how to add macOS or Windows.

MIT license.

Spectacles for Claude is an independent project. It is not made or endorsed by Anthropic.
