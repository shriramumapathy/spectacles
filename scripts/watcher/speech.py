"""Which words, in which language, by which voice."""

import os
import time
import unicodedata

from . import hearing

RATE = 16000
EUROPEAN = set("bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro ru sk sl es sv uk".split())
RECHECK = 60            # seconds of speech between checks of the language
ROOM = 3_000_000        # kB of free memory needed to keep both models loaded

SAME_VOICE, NEW_VOICE = 0.50, 0.38      # likeness, from 0 to 1. In between is "probably"
SHORT, ENOUGH = 0.8, 1.5                # seconds: too short to say, and long enough for a new voice
TURNS = 2.5                             # seconds: shorter pieces are taken to be one voice
WINDOW, STEP = 1.25, 0.25               # seconds, for finding where the voice changes
CHANGE = 0.36                           # likeness of neighbouring windows below which it does


def script(text):
    """The alphabet most letters of a text are in, such as LATIN or TAMIL."""
    count = {}
    for char in text:
        if char.isalpha():
            name = unicodedata.name(char, "?").split()[0]
            count[name] = count.get(name, 0) + 1
    return max(count, key=count.get) if count else None


class Alphabet:
    """Notices a line that suddenly comes out in another alphabet."""

    def __init__(self, language="auto"):
        self.usual = {"LATIN"}
        code = language if language != "auto" else (os.environ.get("LC_ALL") or os.environ.get("LANG") or "")[:2]
        self.usual |= {{"ru": "CYRILLIC", "uk": "CYRILLIC", "bg": "CYRILLIC", "el": "GREEK"}.get(code, "LATIN")}
        self.seen = []
        self.held = None

    def odd(self, text):
        found = script(text)
        if found is None:
            return False
        recent = set(self.seen[-8:])
        return found not in (recent or self.usual)

    def accept(self, text):
        found = script(text)
        if found:
            self.seen = (self.seen + [found])[-8:]

    def settle(self, item, text):
        """Returns the items to pass on. One odd line waits for a second one like it."""
        if not self.odd(text):
            self.accept(text)
            held, self.held = self.held, None
            return [item] if held is None else [None, item]     # None: the held line was a mix-up
        if self.held and script(self.held[1]) == script(text):
            first, self.held = self.held[0], None
            self.seen = []
            self.accept(text)
            return [first, item]
        lost, self.held = self.held, (item, text)
        return [None] if lost else []


class Voices:
    """Gives each voice a letter, and keeps it."""

    def __init__(self, so):
        part = hearing.part
        voice = so.SpeakerEmbeddingExtractorConfig(model=part("speakers", "wespeaker_en_voxceleb_CAM++.onnx"),
                                                   num_threads=1)
        self.maker = so.SpeakerEmbeddingExtractor(voice)
        self.known = []         # [letter, sum of prints, weight]
        self.next = 0

    def forget(self):
        """A new video brings new people. Letters go on, so no letter ever means two people."""
        self.known = []

    @staticmethod
    def _letter(number):
        return (chr(64 + number // 26) if number >= 26 else "") + chr(65 + number % 26)

    def _print(self, samples):
        stream = self.maker.create_stream()
        stream.accept_waveform(RATE, samples)
        stream.input_finished()
        vector = self.maker.compute(stream)
        size = sum(v * v for v in vector) ** 0.5 or 1.0
        return [v / size for v in vector]

    @staticmethod
    def _like(a, b):
        return sum(p * q for p, q in zip(a, b))

    def split(self, samples):
        """Cut a stretch of speech where another voice takes over.

        Neighbouring windows sound alike until the voice changes between them."""
        if len(samples) < TURNS * RATE:
            return [(0, samples)]
        step, size = int(STEP * RATE), int(WINDOW * RATE)
        prints = [self._print(samples[at:at + size]) for at in range(0, len(samples) - size + 1, step)]
        apart = round(size / step)
        change = [self._like(a, b) for a, b in zip(prints, prints[apart:])]
        cuts = [0]
        for i, score in enumerate(change):
            if score < CHANGE and score == min(change[max(0, i - 3):i + 4]):
                cut = self._quietest(samples, i * step + size)
                if cut - cuts[-1] >= SHORT * RATE and len(samples) - cut >= SHORT * RATE:
                    cuts.append(cut)
        # Keep only the cuts where the two sides really are different voices.
        at = 1
        while at < len(cuts):
            before = samples[cuts[at - 1]:cuts[at]]
            after = samples[cuts[at]:cuts[at + 1] if at + 1 < len(cuts) else len(samples)]
            if self._like(self._print(before), self._print(after)) >= SAME_VOICE:
                del cuts[at]
            else:
                at += 1
        return [(a, samples[a:b]) for a, b in zip(cuts, cuts[1:] + [len(samples)])]

    @staticmethod
    def _quietest(samples, near):
        """The softest tenth of a second close by, so that no word is cut in half."""
        piece = RATE // 10
        spots = range(max(0, near - 4 * piece), min(len(samples) - piece, near + 4 * piece), piece // 4)
        return min(spots, key=lambda at: sum(abs(v) for v in samples[at:at + piece:8]), default=near) + piece // 2

    def who(self, samples):
        """A letter, a letter with a question mark, or nothing when it can't be told."""
        length = len(samples) / RATE
        if length < SHORT:
            return ""
        new = self._print(samples)
        best, like = None, 0.0
        for voice in self.known:
            size = sum(v * v for v in voice[1]) ** 0.5 or 1.0
            score = sum(a * b for a, b in zip(new, voice[1])) / size
            if score > like:
                best, like = voice, score
        if best and like >= SAME_VOICE:
            weight = min(length, 5.0)
            best[1] = [a + b * weight for a, b in zip(best[1], new)]
            return best[0]
        if best and like >= NEW_VOICE:
            return best[0] + "?"
        if length < ENOUGH:
            return ""
        letter = self._letter(self.next)
        self.next += 1
        self.known.append([letter, [v * length for v in new]])
        return letter


def _free_memory():
    try:
        with open("/proc/meminfo") as file:
            return int(file.read().split("MemAvailable:")[1].split()[0])
    except (OSError, IndexError, ValueError):
        return 0


class Words:
    """Turns speech into text, with the model that suits the language."""

    def __init__(self, so, have, speech="auto", language="auto"):
        self.so, self.language = so, language
        self.models = {}
        self.pick = speech if speech in have else None
        if not self.pick and language != "auto":
            want = "european" if language in EUROPEAN else "world"
            self.pick = want if want in have else None
        if not self.pick and not ("european" in have and "world" in have):
            self.pick = have[0]
        self.fixed = self.pick is not None      # nothing to choose between
        self.both = "european" in have and "world" in have
        self.doubt = 0
        self.spoken = 0.0                       # seconds since the language was last checked
        self.model(self.pick or "world")

    def model(self, name):
        if name not in self.models:
            if self.models and _free_memory() < ROOM:
                self.models.clear()
            self.models[name] = self._load(name)
        return self.models[name]

    def _load(self, name):
        part, make = hearing.part, self.so.OfflineRecognizer
        if name == "english":
            return make.from_moonshine(
                preprocessor=part("english", "preprocess.onnx"), encoder=part("english", "encode.int8.onnx"),
                uncached_decoder=part("english", "uncached_decode.int8.onnx"),
                cached_decoder=part("english", "cached_decode.int8.onnx"),
                tokens=part("english", "tokens.txt"), num_threads=1)
        if name == "european":
            return make.from_transducer(
                encoder=part(name, "encoder.int8.onnx"), decoder=part(name, "decoder.int8.onnx"),
                joiner=part(name, "joiner.int8.onnx"), tokens=part(name, "tokens.txt"),
                model_type="nemo_transducer", num_threads=2)
        size = "small" if name == "world" else "base"
        return make.from_whisper(
            encoder=part(name, f"{size}-encoder.int8.onnx"), decoder=part(name, f"{size}-decoder.int8.onnx"),
            tokens=part(name, f"{size}-tokens.txt"), num_threads=2,
            language="" if self.language == "auto" else self.language)

    def run(self, name, samples):
        stream = self.model(name).create_stream()
        stream.accept_waveform(RATE, samples)
        self.model(name).decode_stream(stream)
        return " ".join(stream.result.text.split()), (stream.result.lang or "").strip("<|>")

    def recheck(self):
        """Something changed, so listen for the language again."""
        self.spoken = RECHECK
        self.doubt = 1          # one clear answer is enough

    def text(self, samples):
        length = len(samples) / RATE
        if self.fixed:
            return self.run(self.pick, samples)[0]
        self.spoken += length
        if self.pick and (self.spoken < RECHECK or length < 3):
            return self.run(self.pick, samples)[0]
        words, language = self.run("world", samples)
        best = "european" if language in EUROPEAN else "world"
        if length < 1.5 and self.pick is None:
            return words                        # too short to settle on a language
        if self.pick is None or best == self.pick:
            self.pick, self.doubt, self.spoken = best, 0, 0.0
        else:
            self.doubt += 1                     # look twice before changing
            if self.doubt >= 2:
                self.pick, self.doubt, self.spoken = best, 0, 0.0
        return words if self.pick == "world" else self.run("european", samples)[0]

    def again(self, samples):
        """A second try at a line that came out in an odd alphabet."""
        if self.both and self.pick == "european":
            return self.run("world", samples)[0]
        silence = [0.0] * int(0.4 * RATE)
        return self.run(self.pick or "world", silence + list(samples) + silence)[0]


class Speech:
    """Everything between a stretch of speech and the lines Claude reads."""

    def __init__(self, so, have, settings, say):
        self.say = say
        self.words = Words(so, have, settings["speech"], settings["language"])
        self.alphabet = Alphabet(settings["language"]) if settings["mixups"] == "on" else None
        self.voices = Voices(so) if settings["voices"] == "on" and hearing.can_tell_voices() else None

    def new_video(self):
        self.words.recheck()
        if self.voices:
            self.voices.forget()

    def take(self, at, samples):
        """at is when it was spoken."""
        for offset, piece in (self.voices.split(samples) if self.voices else [(0, samples)]):
            text = self.words.text(piece)
            if self.alphabet and self.alphabet.odd(text) and self.words.pick != "world":
                second = self.words.again(piece)
                if second and (not self.alphabet.odd(second) or script(second) != script(text)):
                    text = second
            if not any(c.isalnum() for c in text):
                continue
            item = {"at": at + offset / RATE, "text": text, "voice": self.voices.who(piece) if self.voices else ""}
            # The world model is used for mixed languages, where a change of alphabet is normal.
            ready = self.alphabet.settle(item, text) if self.alphabet and self.words.pick != "world" else [item]
            for one in ready:
                self.say(one or {"at": time.time(), "text": "(one line was not clear)", "voice": ""})
