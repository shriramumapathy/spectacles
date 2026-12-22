"""The optional part that lets Claude hear: a small speech engine and its models.

Nothing here is downloaded until the user agrees. Every file is pinned to one
version and checked against the fingerprint below before it is used. Once it
is installed, hearing works without a network connection.
"""

import hashlib
import json
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

from . import SLUG

VERSION = "2.0.4"
PYPI = "https://files.pythonhosted.org/packages/"
MODELS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
INDIAN = ("https://huggingface.co/parismitaglobalsolutions/indicconformer-sherpa-onnx/resolve/"
          "9721eb71eea141fae0982cfcdb9dd2e3d4953c4a/")

# sherpa-onnx (Apache 2.0), by Python version and processor.
ENGINE = {
    ("core", "aarch64"): (
        "5a/70/2f2e7e829a55e445dd63ab1833e4fdb7853f22eb35d165dff7175356ffec/sherpa_onnx_core-2.0.4-py3-none-manylinux2014_aarch64.whl",
        "a3660eb06de68740740877fc9362ef871f2ea37f9bc4b9daf1b6309f5ede54a0"),
    ("cp38", "aarch64"): (
        "23/90/93f1c0e9879ca2bf66fcf382aa27d12b0a1e81c4842cf5afd61fc93db5ba/sherpa_onnx-2.0.4-cp38-cp38-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "a28271dbdb70d05e4b0e6d4595ae1a19a601665df85e1c9765e6674e90d9cf55"),
    ("cp39", "aarch64"): (
        "bf/02/dc05cce99d742f19f3674b6f254866330c6bf36c4efab15600fe52a47cb8/sherpa_onnx-2.0.4-cp39-cp39-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "1b4cf1cecd4b6f48437dd6a8075095952a5c6a94bd48d47b04da6a039f772dbf"),
    ("cp310", "aarch64"): (
        "f4/c6/318f433462ab3a8a52e8ce057dfb253c1b96cf98a338fae39b9095f7e719/sherpa_onnx-2.0.4-cp310-cp310-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "632fd9867cc35c6fe2541574659b0377313769f0db1804286491b4501c55a36e"),
    ("cp311", "aarch64"): (
        "82/3c/9159e0be20f0a1e0ab1f08e8150539cc2c73320f2adc6f1213a528f2bc05/sherpa_onnx-2.0.4-cp311-cp311-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "54bc9210a9b0c2a9d5aae54c2e5bccd0459709ecb2aae71c76bcf9f62b8733ff"),
    ("cp312", "aarch64"): (
        "82/a6/d17b2b4eb2ba6dfdd9c085147488366b7f32f746bbec06136d5d4dc84c6d/sherpa_onnx-2.0.4-cp312-cp312-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "8ec2a24f41c9a7d2f0d46ceb063d2d79e001bd395b1268f748b47f3bafa1589a"),
    ("cp313", "aarch64"): (
        "1d/98/85fec18177d519e7a78f5dfea45455334785c65a99017c4231559c0aaac4/sherpa_onnx-2.0.4-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "e6d37cbc0c68f944e22dd920b26dcabf7a83c395ed05d99165c06ab8c1fc83e8"),
    ("cp314", "aarch64"): (
        "3b/17/1c59e757a2362b853b1fd1e320b46d164e0ba636feb59476b08c561d7993/sherpa_onnx-2.0.4-cp314-cp314-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "4b624339ed3d98a72b76625d4dfde0743b191812e581227bbafb3301e6afad2a"),
    ("cp315", "aarch64"): (
        "28/7c/13487dcba59641fd4eae6de788370a5e3de62722c54f2c35c8ee8038831f/sherpa_onnx-2.0.4-cp315-cp315-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "3a9d8d0beb9a38f93e785928a5a94564fc368cc20be41696e0bc556b730cda53"),
    ("core", "x86_64"): (
        "eb/49/72fc824414b42d3f0729f9b6ed7f43c1c506b085b0f927f6217ebcbe6c02/sherpa_onnx_core-2.0.4-py3-none-manylinux2014_x86_64.whl",
        "085a997fd0d12f1b0dcc98c72dfeed8127be31d88399fb28122c524cb4585698"),
    ("cp38", "x86_64"): (
        "b9/43/02fc33369573f4da520504bb9a0105e31689f7fc499de010a82097a4fb78/sherpa_onnx-2.0.4-cp38-cp38-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "5b0b7c802e58ca798e5e807a7f74c602160741bbfa21bc49c5604227bd0bcf0c"),
    ("cp39", "x86_64"): (
        "65/0d/87fb2a8d5b0f4d8f1ad393dd89c7282486a25746782289fa253639fad8ae/sherpa_onnx-2.0.4-cp39-cp39-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "c84bc7c6262f98f033208d579d45a067971a5ff4ba058238644c37827c290687"),
    ("cp310", "x86_64"): (
        "5a/8a/8fc9903935f7f81c0a70e5b44a360337089e52dc29d056f4f7875584aa91/sherpa_onnx-2.0.4-cp310-cp310-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "d0616a24687c14d0e0edeb8345f16744065b6f5aa5cd5ddbb6c09ccf19e51177"),
    ("cp311", "x86_64"): (
        "37/b6/b22d8b0b457a78ba7c9153c02a4bbee000b7d719b128e0e8836fbaddef81/sherpa_onnx-2.0.4-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "7f7c2a8ba13506d3a0ac149939b5da541857c165d5df0c501db80d997df96a0f"),
    ("cp312", "x86_64"): (
        "43/73/eb35466015d61ef29a1e6f5c10fdc7ebf151108101e58e9082a5243d8f2c/sherpa_onnx-2.0.4-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "7b36dccf08068325026bd5424213c531620a2439b0e3486d8846e21a024d7210"),
    ("cp313", "x86_64"): (
        "6a/ca/f4ddeaa7ac802ff2097fa5535149ece68765334f6dc707d8e6373fe7a36e/sherpa_onnx-2.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "95bdde099e4dceb73d8579ee4a3840d0493522434345b80408f12cd1e2137079"),
    ("cp314", "x86_64"): (
        "d1/44/58b27ae47779c51bc4a4b530f8cfa4971dced655ebd5457fb15d9ec00df7/sherpa_onnx-2.0.4-cp314-cp314-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "2995513aec4686ff2f47b50550a08455120543bf7093abdf69c0dc2aa13da901"),
    ("cp315", "x86_64"): (
        "bd/ff/b7ad27526c2172b0a062fa463443c6e9f756de45ac2f10486863a223e44c/sherpa_onnx-2.0.4-cp315-cp315-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "2db83d51ffa329c96d5d8bfafcb75b8a09ad6867dc106f33c43198b2a9460d0b"),
}

# Models, and the only files kept from each.
PARTS = {
    "voice": (
        "asr-models/silero_vad.onnx",
        "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", None),
    "sounds": (
        "audio-tagging-models/sherpa-onnx-ced-tiny-audio-tagging-2024-04-19.tar.bz2",
        "84baf315b57d61aa69480c4fee878dab54cbc7be3e877db334e65d8b087e23c3",
        ("model.int8.onnx", "class_labels_indices.csv")),
    "speakers": (           # WeSpeaker CAM++, to tell voices apart
        "speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx",
        "00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833", None),
    "european": (           # NVIDIA Parakeet TDT 0.6B v3, CC BY 4.0
        "asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2",
        "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1",
        ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")),
    "world": (              # OpenAI Whisper small, MIT
        "asr-models/sherpa-onnx-whisper-small.tar.bz2",
        "486a46afbb7ba798507190ffe02fea2dd726049af212e774537efac6afb210a6",
        ("small-encoder.int8.onnx", "small-decoder.int8.onnx", "small-tokens.txt")),
}
# AI4Bharat IndicConformer, MIT. Each is two plain files: (path, fingerprint).
_TOKENS = ("tokens.txt", "ee60967630213f31951817ac8b402b92ec18cce80718a24a49b388e56672dfb2")
FILES = {
    "hindi": (("hi/model.int8.onnx", "915c71e04dd7e5378a4057fdebb252b3a587188e4e99db6d7ce0909ad5ad05fa"), _TOKENS),
    "tamil": (("ta/model.int8.onnx", "abb7b59d706b8d27ba3fb5e5e3db7671c9e1a09bf7bc6122de507c60030e65fb"), _TOKENS),
}
OWN = {"hi": "hindi", "ta": "tamil"}        # languages with a model of their own
MB = {"engine": 27, "voice": 1, "sounds": 19, "speakers": 29, "european": 488, "world": 639, "hindi": 198,
      "tamil": 198}
EVERYONE = ("voice", "sounds", "speakers")
LANGUAGES = ("european", "world", "hindi", "tamil")
OLD = ("english", "any")    # models from version 0.2, still used until replaced


class HearingError(Exception):
    """Something the user can act on."""


def folder():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, SLUG, "hearing")


def _abi():
    return f"cp{sys.version_info[0]}{sys.version_info[1]}"


def _engine_dir():
    return os.path.join(folder(), f"engine-{VERSION}-{_abi()}")


def part(name, file=""):
    return os.path.join(folder(), name, file) if file else os.path.join(folder(), name)


def missing(language):
    """What is not there yet for this language."""
    out = [] if os.path.isdir(_engine_dir()) else ["engine"]
    return out + [name for name in EVERYONE + (language,) if not os.path.isdir(part(name))]


def megabytes(language):
    return sum(MB[name] for name in missing(language))


def can_tell_voices():
    return os.path.isdir(part("speakers"))


def installed():
    """The languages Claude can hear right now, for this Python."""
    if not all(os.path.isdir(p) for p in (_engine_dir(), part("voice"), part("sounds"))):
        return []
    return ([name for name in LANGUAGES if os.path.isdir(part(name))]
            or [name for name in OLD if os.path.isdir(part(name))])


def chosen():
    """The first model there is, or None when Claude can't hear yet."""
    return (installed() or [None])[0]


def python():
    """The Python that installed the engine, if it is still there."""
    try:
        with open(os.path.join(folder(), "python")) as file:
            path = file.read().strip()
    except OSError:
        return None
    return path if os.path.exists(path) else None


def engine():
    """Import the speech engine from our own folder."""
    sys.path.insert(0, _engine_dir())
    import sherpa_onnx
    return sherpa_onnx


def offered():
    """True if the user has been offered hearing before. Remembers that they now have."""
    path = os.path.join(os.path.dirname(folder()), "offered")
    if os.path.exists(path):
        return True
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w"):
            pass
    except OSError:
        pass
    return False


def _fetch(url, digest, to, progress=lambda done: None):
    """Download to a file and check its fingerprint."""
    seen = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as reply, open(to, "wb") as out:
            while True:
                block = reply.read(1 << 20)
                if not block:
                    break
                seen.update(block)
                out.write(block)
                progress(len(block))
    except OSError as error:
        raise HearingError(f"The download from {url.split('/')[2]} failed ({error}).") from error
    if seen.hexdigest() != digest:
        raise HearingError(f"{os.path.basename(url)} is not the file this plugin expects, so it was thrown away.")


def _unpack(archive, wanted, to):
    """Copy only the wanted files out, by name, ignoring paths in the archive."""
    os.mkdir(to)
    left = set(wanted)
    with tarfile.open(archive, "r|bz2") as tar:
        for member in tar:
            name = os.path.basename(member.name)
            if member.isfile() and name in left and member.name.count("/") == 1:
                with open(os.path.join(to, name), "wb") as out:
                    shutil.copyfileobj(tar.extractfile(member), out)
                left.discard(name)
                if not left:
                    return
    raise HearingError(f"The download is missing {', '.join(sorted(left))}.")


def _put(source, name):
    """Move a finished folder into place in one step."""
    target = os.path.join(folder(), name)
    shutil.rmtree(target, ignore_errors=True)
    os.replace(source, target)


def install(language, say=print, progress=lambda percent: None):
    """Fetch whatever is missing. Safe to run again after a failure."""
    done, total = [0, -1], max(1, megabytes(language))

    def count(size):
        done[0] += size
        percent = min(99, done[0] // (total * 10000))
        if percent != done[1]:
            done[1] = percent
            progress(percent)
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine().lower(), platform.machine().lower())
    wheels = [ENGINE.get((abi, arch)) for abi in ("core", _abi())]
    if not all(wheels) or platform.libc_ver()[0] != "glibc":
        raise HearingError(f"There is no speech engine for Python {platform.python_version()} on {arch} "
                           f"({platform.libc_ver()[0] or 'this C library'}). Watching without sound still works.")
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    for name in os.listdir(folder()):       # left by a download that was cut off, by a crash for example
        old = os.path.join(folder(), name)
        if name.startswith("new-") and time.time() - os.path.getmtime(old) > 86400:
            shutil.rmtree(old, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=folder(), prefix="new-") as work:
        if not os.path.isdir(_engine_dir()):
            say("Getting the speech engine...")
            made = os.path.join(work, "engine")
            for number, (path, digest) in enumerate(wheels):
                file = os.path.join(work, f"{number}.whl")
                _fetch(PYPI + path, digest, file, count)
                with zipfile.ZipFile(file) as wheel:
                    wheel.extractall(made)
            _put(made, os.path.basename(_engine_dir()))
        for name in EVERYONE + (language,):
            if os.path.isdir(part(name)):
                continue
            say(f"Getting the {'speech' if name in LANGUAGES else name} model...")
            made, file = os.path.join(work, name), os.path.join(work, "download")
            if name in FILES:
                os.mkdir(made)
                for path, digest in FILES[name]:
                    _fetch(INDIAN + path, digest, os.path.join(made, os.path.basename(path)), count)
                _put(made, name)
                continue
            path, digest, wanted = PARTS[name]
            _fetch(MODELS + path, digest, file, count)
            if wanted:
                _unpack(file, wanted, made)
            else:
                os.mkdir(made)
                os.replace(file, os.path.join(made, os.path.basename(path)))
            _put(made, name)
    with open(os.path.join(folder(), "python"), "w") as file:
        file.write(sys.executable)
    for name in OLD:
        shutil.rmtree(part(name), ignore_errors=True)


def remove():
    found = os.path.isdir(folder())
    shutil.rmtree(folder(), ignore_errors=True)
    return found


def report(kind, **data):
    """One line of JSON from the listening process to the watcher."""
    sys.stdout.write(json.dumps(dict(data, kind=kind)) + "\n")     # in one piece, as several threads report
    sys.stdout.flush()
