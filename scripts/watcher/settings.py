"""What the user can change, and keep, across sessions."""

import json
import os

from . import SLUG, hearing, personas

# name: (default, choices or None, what it does)
ALL = {
    "persona": (personas.DEFAULT, personas.NAMES,
                "who does the talking: tone and how often. Custom uses your own instructions"),
    "custom": ("", None, "your own persona, in your own words. Setting it also switches to it"),
    "chat": ("auto", ("auto", "on", "off"),
             "whether remarks also go to the chat. Auto keeps remarks on a video beside the box, since each one in "
             "the chat makes Claude read the whole conversation again"),
    "record": ("session", ("off", "session", "day", "week", "month"),
               "how long the memory of a watch is kept, so Claude can answer in detail later: not at all, "
               "until the Claude session ends, or for a day, a week or a month"),
    "detail": ("normal", ("low", "normal", "high"),
               "how closely to look at video. More detail catches more cuts and uses more tokens"),
    "model": ("sonnet", ("haiku", "sonnet", "opus", "fable"),
              "which Claude does the watching. Haiku is the cheapest, and Opus and Fable cost the most"),
    "voices": ("off", ("on", "off"), "experimental: tell voices apart, as voice A, voice B and so on. Often wrong "
                                     "when music is loud"),
    "mixups": ("on", ("on", "off"), "catch lines written in the wrong alphabet, and redo or drop them"),
    "usage": ("off", ("on", "off"),
              "show what a watch cost in tokens every time one ends. Off: only when asked, or with /spectacles:history"),
    "speech": ("default", None,
               "the speech model. Default knows English and 24 other European languages. Or the full path of a folder "
               "with a sherpa-onnx speech model of your own, to try another one"),
    "titles": ("on", ("on", "off"),
               "read the title of the window you picked, to notice a new video and get names right"),
}


CUSTOM_MOST = 1200
VERSION = 2         # of the file. The first one also held whatever was at its default


class BadSetting(ValueError):
    """Says what is allowed instead."""


def path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, SLUG, "settings.json")


def _check(name, value):
    if name == "custom":
        if not isinstance(value, str) or len(value) > CUSTOM_MOST or not value.isprintable():
            raise BadSetting(f"custom is one paragraph of at most {CUSTOM_MOST} characters.")
        return
    if name not in ALL:
        raise BadSetting(f"There is no setting called {name}. There are: {', '.join(ALL)}.")
    choices = ALL[name][1]
    if choices and value not in choices:
        raise BadSetting(f"{name} can be {', '.join(choices[:-1])} or {choices[-1]}.")
    if name == "speech" and value != "default" and not (os.path.isabs(value) and hearing.files(value)):
        raise BadSetting("speech is default, or the full path of a folder with a sherpa-onnx speech model: a tokens.txt "
                         "file, and .onnx files named encoder, decoder and joiner, or encoder and decoder (Whisper), "
                         "or model (NeMo CTC).")


def load():
    """Every setting. Anything missing or broken falls back to its default."""
    out = {name: default for name, (default, _choices, _about) in ALL.items()}
    try:
        with open(path(), encoding="utf-8") as file:
            saved = json.load(file)
        old = saved.pop("version", 1) < VERSION
        for name, value in saved.items():
            if old and (name, value) in (("voices", "on"), ("usage", "on")):
                continue            # the default of that time, and not a wish
            try:
                _check(name, value)
            except (BadSetting, TypeError):
                continue            # from an earlier version, or a model that is no longer there
            out[name] = value
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return out


def change(pairs):
    """Save new values. pairs is a list of (name, value). Returns every setting."""
    for name, value in pairs:
        _check(name, value)
    pairs = dict(pairs)
    if pairs.get("custom"):
        pairs.setdefault("persona", "custom")
    now = dict(load(), **pairs)
    if now["persona"] == "custom" and not now["custom"]:
        if pairs.get("persona") == "custom":
            raise BadSetting("There are no instructions of your own yet. Write them with: settings custom '...'")
        now["persona"] = personas.DEFAULT
    os.makedirs(os.path.dirname(path()), mode=0o700, exist_ok=True)
    fresh = path() + ".new"
    with open(fresh, "w", encoding="utf-8") as file:
        json.dump(dict({n: v for n, v in now.items() if v != ALL[n][0]}, version=VERSION), file, indent=2,
                  ensure_ascii=False)
        file.write("\n")
    os.replace(fresh, path())
    return now


def reset():
    try:
        os.unlink(path())
    except OSError:
        pass
    return load()
