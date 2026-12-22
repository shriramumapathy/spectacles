# Adding a platform

The parts below work anywhere Python does and need no change:

- `detect.py` decides when a look is worthwhile
- `png.py` writes images
- `film.py`, `repeats.py` and `snap.py` pick stills, notice loops and find the video
- `speech.py` turns sound into words, voices and languages
- `record.py` and `settings.py` keep the timeline and the user's choices
- `tools.py` hands looks to the helper agent
- `hearing.py` fetches the speech engine (add the platform's files to `ENGINE`)
- `cli.py` is what Claude runs

A new platform supplies:

1. **A source**, as in `sources.py`. `still()` returns `(raw, width, height)` for the picker. `choose(box, bounds)` fixes the box and returns its size in pixels. `grab()` returns the box as tightly packed BGRX bytes. `closed()` says whether the system ended the share.
2. **A picker and frame**, as in `ui.py`. `Picker.run()` returns the box or None. `Picker.kind` says how it was chosen. `Frame` needs `update`, `handle`, `say`, `place`, `set_sound`, `set_note`, `covered`, `keep_on_top` and `close`.
3. **A control channel**, if the system lacks Unix sockets. See `runtime.py`.
4. **A sound source**, as `PulseSource` in `ears.py`: what the speakers play, as 16 kHz mono, never the microphone.
5. An entry in `cannot_watch()` in `cli.py`.

Neither macOS nor Windows can be assumed to have Python, so each will probably need its own helper built on what ships with the system: JavaScript for Automation with AppKit and `screencapture` on macOS, PowerShell with Windows Forms on Windows. Keep helpers as readable source. Compiled files hold a plugin for manual review in Anthropic's directory.

Rules every platform keeps:

- The user draws the box by hand, every time.
- The frame is visible whenever capture is possible, and says so when it isn't.
- Nothing is captured or heard while paused, while Claude is disconnected, or while no helper is looking.
- A box that belongs to a window sees nothing while that window is hidden or covered.
- The plugin's own controls never appear in a picture.
- All pictures are deleted when watching ends.
