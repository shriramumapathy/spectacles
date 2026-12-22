# Spectacles for Claude

Draw a box on your screen. Claude watches what's inside it and comments in your chat, until you tell it to stop.

![A terminal with striped tape around part of it. A tab above reads "Claude can see this box", with Pause and Stop buttons.](docs/frame.png)

```
/spectacles:on tell me the moment a test fails, and why
/spectacles:on narrate my Figma work and flag anything misaligned
/spectacles:on check this render every 2 minutes
```

## Install

In Claude Code:

```
/plugin marketplace add <owner>/spectacles
/plugin install spectacles@spectacles
```

You need Linux with Python 3.8 or newer. There is nothing to compile and no Python package to install.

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

Claude picks one of three modes from what you ask, and you can switch by asking:

- **quiet**: speaks only when it sees what you asked for
- **narrate**: a running commentary
- **interval**: checks in every so often

The box marks a place on the screen, not a window. If you move something else into it, Claude sees that instead.

## What happens to the pictures

- Only what is inside your box is ever saved or sent. On Wayland, the desktop hands the program your whole monitor, and it crops to the box in memory.
- Your screen is compared with itself on your computer about twice a second. Claude gets a picture only when something has changed and settled, or on your interval.
- Pictures that Claude opens go to Anthropic as part of your conversation, like any image you paste. Claude Code also keeps them in its transcript on your computer, as it does with the rest of the chat.
- The rest wait in a private folder that only your user account can open, in memory where your system provides it. The newest 12 files are kept, and all are deleted when watching stops.
- Nothing is captured while paused, or while Claude is disconnected. After five minutes without Claude, watching ends.
- The plugin itself makes no network connections.

## What it costs

Each picture Claude opens uses tokens like any other image, and so does each reply. A calm box costs little. A box full of video in narrate mode sends a picture about every 12 seconds. Blinking cursors, spinners and clocks with seconds are ignored. A smaller box is cheaper and easier for Claude to read.

## What it runs on your computer

- `scripts/watch.py` draws the box and takes the pictures. It runs in the background only while you are watching.
- `hooks/allow.py` runs when Claude uses a `python3` command or opens a PNG from a folder named `live`. It skips the permission prompt for exactly two things: opening a picture from your box, and this plugin's own follow-up commands such as pause and stop. It has no say in anything else. Starting a watch always needs you to draw the box.

## If something goes wrong

- **Asked for permission over and over**: check that the plugin's hook is on, under `/hooks`.
- **"No desktop was found"**: start Claude Code from a terminal on your desktop, not over SSH. If you use Claude Code's sandbox, it may be blocking access to your display.
- **Claude misses small text**: draw a smaller box.

## Development

```bash
python3 -m unittest discover -s tests
```

Tests that need a display use Xvfb and xdotool, and are skipped without them. `docs/platforms.md` explains how to add macOS or Windows.

MIT license.

Spectacles for Claude is an independent project. It is not made or endorsed by Anthropic.
