# How each system is supported

Everything is Python's standard library plus `ctypes` calls into what the system already has. Nothing is compiled.

| Part | Linux | Windows | macOS |
| - | - | - | - |
| Windows, input, drawing | `xlib.py`: X11 and cairo | `win.py`: user32 and GDI+ | `mac.py`: AppKit, Core Graphics, Core Text |
| Pictures of the screen | `sources.py`: X11, or the Wayland portal | `sources.py`, through `win.py` | `mac_capture.py`: ScreenCaptureKit |
| What the speakers play | `ears.py`: PulseAudio | `win_sound.py`: WASAPI loopback | `mac_sound.py`: ScreenCaptureKit |
| Control channel | a socket file | a local port and a key only the user can read | a socket file |

`desk.py` picks the module and holds the shared names. The rest is the same everywhere.

## What has been tested

All of this runs on every change, on GitHub's machines.

| System | X11 | Wayland, on Sway | Speech engine |
| - | - | - | - |
| Ubuntu, latest on GitHub | Yes | Not run | Not run |
| Ubuntu 22.04 | Yes | No, its PipeWire is too old for the test | Loads |
| Debian 12 and 13 | Yes | Yes | Loads |
| Fedora | Yes | Yes | Loads |
| Rocky Linux 9 | Yes | No, it has no Sway | Loads |
| Arch | Yes | Yes | Loads |
| openSUSE Tumbleweed | Yes | Yes | Loads |
| Alpine | Yes | Yes | None, it needs glibc |

- **Wayland**: the compositor, the portal and PipeWire are real. The desktop's question what to share is answered by `tests/share_yes.py`, which shares a test picture. GNOME and KDE have not been tried.
- **Windows**: a full watch with real mouse and keyboard input, on Windows Server 2025. GitHub's machines have no sound device, so loopback sound has only been tested under Wine.
- **macOS**: a full watch with real mouse and keyboard input, and sound capture, on macOS 26 with Apple silicon. Older versions and Intel have not been tried.
- **NixOS** needs its libraries on `LD_LIBRARY_PATH`, and has not been tried.

`tests/distro.sh` installs what each distribution needs, with the package names from `packages.py` that users are shown.

## Adding a system

1. **A desktop module** with `Display`, `Canvas` and `cannot_watch()`, as in `win.py`. Rectangles count from the top left of the whole desktop. Set `Display.unseen` only if the system leaves our own windows out of pictures.
2. **A source**, as in `sources.py`. `still()` returns `(raw, width, height)` for the picker. `choose(box, bounds)` fixes the box and returns its size in pixels. `grab()` returns the box as tightly packed BGRX bytes. `closed()` says whether the system ended the share.
3. **A sound source** with `open()`, `read()` and `close()`: what the speakers play, as 16 kHz mono, never the microphone.
4. The speech engine's files for that system, in `ENGINE` in `hearing.py`.

`tests/test_desk.py` checks the first part on the system it runs on. `tests/test_real.py` does a whole watch on Windows and macOS with real mouse and keyboard input.

## Rules every system keeps

- The user draws the box by hand, every time.
- The frame is visible whenever capture is possible, and says so when it isn't.
- Nothing is captured or heard while paused, while Claude is disconnected, or while no helper is looking.
- A box that belongs to a window sees nothing while that window is hidden or covered.
- The plugin's own controls never appear in a picture.
- All pictures are deleted when watching ends.
