<img src="assets/icon.png" width="96" alt="">

# Spectacles for Claude

Pick a video, a window or any part of your screen, and Claude watches it with you. It comments on films, catches the test that just failed, and answers "what is he talking about?" about this very moment. You choose what it sees, and it stops when you say so.

![A video page with striped tape around the player. A tab above reads "Claude can see this box", with Ask, Pause and Stop buttons. A caption below holds a remark from Claude.](docs/frame.png)

## Install

You need Python 3.8 or newer, on Linux, macOS 12.3 or later, or Windows 10 or 11. **macOS and Windows are a preview**, see [where it works](#where-it-works). `python3 --version` has to answer in your terminal. If it doesn't:

- **Windows**: install Python from the Microsoft Store.
- **macOS**: run `xcode-select --install`, or install Python from [python.org](https://www.python.org/downloads/).

Then, in Claude Code:

```
/plugin marketplace add shriramumapathy/spectacles
```
```
/plugin install spectacles@spectacles
```

Restart Claude Code, then run `/spectacles:on`.

## Commands

| Command | What it does |
| - | - |
| `/spectacles:on` | Start watching. Add what you want in your own words |
| `/spectacles:off` | Stop |
| `/spectacles:history` | Every watch still on record, with its tokens and cost |
| `/spectacles:settings` | See and change the settings |

Some ways to start:

```
/spectacles:on watch this film with me, with sound
/spectacles:on commentate this match live
/spectacles:on tell me the moment a test fails, and why
/spectacles:on narrate my Figma work and flag anything misaligned
/spectacles:on check this render every 2 minutes
```

## How a watch goes

1. **Pick.** Click the video, which is outlined if one is playing, or drag a box around anything. You can also click a whole window, except on Wayland. Ctrl+A takes the full screen, and Esc cancels.
2. **Watch.** A striped frame marks exactly what Claude can see. The stripes turn grey whenever it can't.
3. **Talk.** Click **Ask** on the frame and type, or just write in the chat. Claude gets a fresh picture with your message.
4. **Stop.** Press **Stop** on the frame, tell Claude, or run `/spectacles:off`. **Pause** is there too.

Afterwards you can ask "give me a shot by shot rundown" or "what exactly did they say?". Claude looks it up in the record of that watch, which has every picture it got and every line it heard, with times.

A box on a video or window moves with it. A box you dragged marks a place on the screen, and so does every box on Wayland.

## Who does the talking

| Persona | What it is like | Speaks at most |
| - | - | - |
| **friend** | easygoing company, a few remarks | about every 35 seconds, less in long videos |
| commentator | live play-by-play | about every 8 seconds |
| heckler | dry jokes at the video's expense | about every 20 seconds |
| editor | how it is made: cuts, sound, structure | about once a minute |
| lookout | nearly silent, only what you would have missed | about every 3 minutes |
| custom | your own words | as you say |

For one watch, just ask: `/spectacles:on heckle this film with me`. To keep one, use `/spectacles:settings persona heckler`. You can also describe your own, as in "talk like a nervous football coach, only when it matters".

Remarks on a video show beside the box. For anything else they also come to the chat.

## Sound

Sound is off until you ask for it. The first time, Claude asks before it downloads a speech engine (about 490 to 565 MB, depending on your system, and up to 730 MB on disk). Speech then becomes text on your own computer. It hears what the computer plays, never the microphone.

**English is in beta.** It follows most lines, and mishears some, above all under loud music. The same model knows 24 more languages, which have been tested less: Bulgarian, Croatian, Czech, Danish, Dutch, Estonian, Finnish, French, German, Greek, Hungarian, Italian, Latvian, Lithuanian, Maltese, Polish, Portuguese, Romanian, Russian, Slovak, Slovenian, Spanish, Swedish and Ukrainian. For any other language, Claude still has the picture and the captions.

**Want to try another speech model?** Download one from the [sherpa-onnx models](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models), unpack it, and run `/spectacles:settings speech /full/path/to/the/folder`. Transducer, Whisper and NeMo CTC models work. How well depends on the model, and the plugin can't check what you downloaded, so use a source you trust. `/spectacles:settings speech default` goes back.

## What it can't do

- **It sees stills, not motion.** A video arrives as a strip of up to nine stills about every 15 seconds, sooner when the cuts come fast, with a burst of four for the fastest moment. Quick moves in between can be missed. Claude is told to say so instead of filling the gap.
- **It runs behind.** Remarks come some seconds after the moment.
- **It doesn't know who is speaking.** It can guess from the words, captions and names, and should call that a guess.
- **It can't judge music or tone of voice.** It only gets a rough label, such as "music" or "laughter".
- **Some streaming services block screen capture.** Claude then sees black, but can still listen.

## Where it works

| | |
| - | - |
| Claude Code in a terminal, on Linux with X11 | Yes. Tested on Ubuntu, Debian, Fedora, Rocky Linux, Arch, openSUSE and Alpine |
| Linux with Wayland | Tested on Sway, with the desktop's share prompt simulated. GNOME and KDE should work, but nobody has tried yet. Needs XWayland, PyGObject and the GStreamer PipeWire plugin. Claude tells you what is missing |
| Claude desktop app for Linux (beta), local session | Should work, not yet tested |
| Cloud sessions on claude.ai/code | No. Claude runs on a remote machine that can't see your screen |
| Windows 10 and 11 | Preview. Passes its tests on Windows itself. Sound has only been tested under Wine |
| macOS 12.3 and later | Preview. Passes its tests on macOS 26 with Apple silicon. Sound needs macOS 13 |
| WSL, or over SSH | No. Run Claude Code on the computer whose screen you are looking at |

On Linux, sound needs PulseAudio, or PipeWire with its PulseAudio service, which most desktops have. There is no sound on Alpine and other systems without glibc, because the speech engine needs it. If a library is missing, Claude gives you the install command for your distribution.

On a Mac, macOS asks once for permission to record the screen. Allow the app you run Claude Code in, under System Settings, Privacy & Security, Screen & System Audio Recording, then quit that app and open it again. Sound uses the same permission.

## Settings

Run `/spectacles:settings`, or just ask, as in "look more closely" or "remember watches for a week". The default is in bold.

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

Changes apply right away and stay for later sessions. A new `model` counts from the next watch. `/spectacles:settings reset` puts everything back.

## What it costs

A helper on Claude Sonnet does the looking, whatever model your conversation uses. Every picture it gets uses tokens, whether or not it says something. A calm window costs little. A video costs steadily, for as long as it plays.

To see the numbers, run `/spectacles:history`. `/spectacles:history 2` breaks the second newest watch down by task and model. The list reaches as far back as the `record` setting. Costs are estimates at API prices from December 2026. A Claude plan doesn't charge per token.

To spend less:

- Draw a smaller box, or set `detail` to low.
- Ask for longer gaps, such as "every 30 seconds".
- Leave `chat` on auto. Each remark in the chat makes Claude read the whole conversation again.
- Pick a quieter persona. The commentator looks more often than the rest.

## Privacy

- Only what is inside your box is saved or sent. To find a video and follow it, the rest of the screen is looked at in memory only.
- The pictures Claude looks at, the transcript and, if you picked a window, its title go to Anthropic as part of your conversation, like anything you paste. Claude Code keeps its own copy of that conversation.
- Sound is turned into text on your computer, and is never saved or sent. While it is on, Claude hears everything the computer plays, calls included, so tell the people on them.
- The record stays on your computer and is deleted when the Claude session ends, unless you choose to keep it longer. "Delete the record" removes it at once.
- Nothing is captured while paused, or while Claude is disconnected.
- The plugin makes no network connections of its own, except to download the speech engine once you agree.

[How it works](docs/how-it-works.md) has the details: what is stored where, what runs on your computer, and which permission prompts are skipped.

## If something goes wrong

- **Asked for permission over and over**: check that the plugin's hook is on, under `/hooks`.
- **"No desktop was found"**: start Claude Code from a terminal on your desktop, not over SSH. If you use Claude Code's sandbox, it may be blocking access to your display.
- **Windows says Python was not found**: install Python from the Microsoft Store, then restart Claude Code.
- **Claude can't hear**: check that sound is playing on this computer, not on a TV or phone you are casting to.
- **Claude misses small text**: draw a smaller box.
- **The wrong thing is outlined as the video**: drag a box instead.
- **You want the disk space back**: ask Claude to remove hearing, or delete `.local/share/spectacles` in your home folder.

## Update or remove

To update, run this in your terminal, not inside Claude Code:

```bash
claude plugin update spectacles@spectacles
```

Or type `/plugin` in Claude Code, open Spectacles on the **Installed** tab and choose **Update now**. Restart Claude Code afterwards.

To remove it, in Claude Code:

```
/plugin uninstall spectacles@spectacles
```

## Development

```bash
python3 -m unittest discover -s tests
```

Tests that need a display use Xvfb and xdotool, and some also openbox, wmctrl, ffplay and PulseAudio. They are skipped without them. `tests/test_desk.py` also covers macOS and Windows. [How each system is supported](docs/platforms.md) explains the parts. Bugs and ideas are welcome in the [issues](https://github.com/shriramumapathy/spectacles/issues).

Made by [shriramumapathy](https://github.com/shriramumapathy). MIT license.

Spectacles for Claude is an independent project. It is not made or endorsed by Anthropic.
