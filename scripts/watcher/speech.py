"""Which words, by which voice."""

import os
import time
import unicodedata

from . import hearing

RATE = 16000
SAME_VOICE = 0.33       # average likeness, from 0 to 1, at which two groups of pieces are one voice
PERHAPS = 0.25          # likeness at which a short one is probably that voice
PAUSE, GOES_ON = 1.2, 0.10      # after a pause shorter than this, a little more likely the same person
EVIDENCE = 2.0          # seconds of speech before a voice gets a letter of its own
SHORT = 0.8             # seconds: too short to say anything about the voice
MANY = 60               # pieces that are sorted again each time
TURNS = 2.5                             # seconds: shorter pieces are taken to be one voice
WINDOW, STEP = 1.25, 0.25               # seconds, for finding where the voice changes
HURRY = 10                              # seconds behind at which the extras are left out
ONE_VOICE = 0.50                        # likeness at which a cut turns out not to be one
CHANGE = 0.36                           # likeness of neighbouring windows below which it does

ENOUGH = 1.5            # seconds of sound that should hold more than one word
AROUND = 0.3            # seconds of silence for the second try


def script(text):
    """The alphabet most letters of a text are in, such as LATIN or TAMIL."""
    count = {}
    for char in text:
        if char.isalpha():
            name = unicodedata.name(char, "?").split()[0]
            count[name] = count.get(name, 0) + 1
    return max(count, key=count.get) if count else None


def unlooped(text):
    """Without the loops a Whisper model falls into under music: the same few words over and over.

    What is left is empty when the loop was most of it, because then the rest is seldom right either."""
    words = text.split()
    out, at, looped = [], 0, 0
    while at < len(words):
        for size in range(1, 5):
            unit, times = [w.strip(".,!?\u0964").lower() for w in words[at:at + size]], 1
            while [w.strip(".,!?\u0964").lower() for w in words[at + times * size:at + (times + 1) * size]] == unit:
                times += 1
            if times >= 4:
                out += words[at:at + size]
                at += times * size
                looped += times * size
                break
        else:
            out.append(words[at])
            at += 1
    return "" if looped * 2 > len(words) else " ".join(out)


class Alphabet:
    """Notices a line that suddenly comes out in another alphabet."""

    def __init__(self):
        self.usual = {"LATIN"}
        code = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "")[:2]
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
    """Gives each voice a letter.

    A short piece of speech over music says little about who is talking. So all
    pieces are sorted into voices again whenever there is a new one, and earlier letters
    can change."""

    def __init__(self, so, used=0):
        part = hearing.part
        voice = so.SpeakerEmbeddingExtractorConfig(model=part("speakers", "wespeaker_en_voxceleb_CAM++.onnx"),
                                                   num_threads=1)
        self.maker = so.SpeakerEmbeddingExtractor(voice)
        self.start(used)

    def start(self, used):
        """used is how many letters are taken already."""
        self.next = used
        self.count = 0          # pieces so far
        self.letters = {}       # piece: its letter now
        self.forget()

    def forget(self):
        """A new video brings new people. Letters go on, so no letter ever means two people."""
        self.said = []          # [piece numbers, sum of prints, seconds]
        self.follows = set()    # pieces that came right after the one before
        self.ended = None       # when the last piece ended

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
            if self._like(self._print(before), self._print(after)) >= ONE_VOICE:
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

    def add(self, at, samples):
        """Take in a piece of speech that began at a time. Returns its number, or None if it is too short."""
        length = len(samples) / RATE
        if length < SHORT:
            return None
        self.count += 1
        weight = min(length, 5.0)
        follows = self.ended is not None and at - self.ended < PAUSE
        self.said.append([[self.count], [v * weight for v in self._print(samples)], weight])
        if follows:
            self.follows.add(self.count)
        self.ended = at + length
        self._sort()
        return self.count

    def _alike(self, a, b):
        """How alike two voices are: the average over all their pieces, so that music they share
        does not add up. A little is added when one took off where the other stopped."""
        score = self._like(a[1], b[1]) / (a[2] * b[2])
        first, second = set(a[0]), set(b[0])
        if any(n in self.follows and n - 1 in second for n in first) \
                or any(n in self.follows and n - 1 in first for n in second):
            score += GOES_ON / min(len(first), len(second))
        return score

    def _voices(self, said):
        """Pieces merged into voices, the most alike first."""
        nodes = {i: [list(u[0]), u[1], u[2]] for i, u in enumerate(said)}
        like = {(i, j): self._alike(nodes[i], nodes[j]) for i in nodes for j in nodes if i < j}
        while like:
            (i, j), score = max(like.items(), key=lambda pair: pair[1])
            if score < SAME_VOICE:
                break
            gone = nodes.pop(j)
            nodes[i] = [nodes[i][0] + gone[0], [a + b for a, b in zip(nodes[i][1], gone[1])], nodes[i][2] + gone[2]]
            like = {pair: s for pair, s in like.items() if i not in pair and j not in pair}
            like.update({(min(i, k), max(i, k)): self._alike(nodes[i], nodes[k]) for k in nodes if k != i})
        return list(nodes.values())

    def _sort(self):
        if len(self.said) > MANY:       # settle what is long past, to keep this quick
            old = [v for v in self._voices(self.said[:-MANY // 2]) if v[2] >= EVIDENCE]
            self.said = old + self.said[-MANY // 2:]
        voices = sorted(self._voices(self.said), key=lambda v: -v[2])
        sure, taken = [], set()
        for pieces, total, weight in voices:
            if weight < EVIDENCE:
                continue
            votes = {}
            for n in pieces:
                had = self.letters.get(n, "")
                if had and not had.endswith("?") and had not in taken:
                    votes[had] = votes.get(had, 0) + 1
            if votes:
                letter = max(votes, key=votes.get)
            else:
                letter, self.next = self._letter(self.next), self.next + 1
            taken.add(letter)
            sure.append((letter, [pieces, total, weight]))
            self.letters.update((n, letter) for n in pieces)
        for pieces, total, weight in voices:
            if weight < EVIDENCE:       # too little to be a voice of its own
                near = max(((self._alike([pieces, total, weight], v), letter) for letter, v in sure), default=(0, ""))
                self.letters.update((n, near[1] + "?" if near[0] >= PERHAPS else "") for n in pieces)


class Words:
    """Turns speech into text, with the built-in model or one of the user's own."""

    def __init__(self, so, own=None):
        self.marks = []                 # (seconds, piece of a word) of the last text, if known
        files = hearing.files(own or hearing.part(hearing.BUILT_IN))
        self.kind = hearing.kind(files)
        if not self.kind:
            raise hearing.HearingError(f"There is no speech model that can be used in {own or 'the plugin folder'}.")
        self.model = self._load(so.OfflineRecognizer, files, "" if own else "nemo_transducer")

    def _load(self, make, files, model_type):
        tokens = files["tokens"]
        if self.kind == "whisper":
            return make.from_whisper(encoder=files["encoder"], decoder=files["decoder"], tokens=tokens,
                                     num_threads=2, language="")
        if self.kind == "ctc":
            return make.from_nemo_ctc(model=files["model"], tokens=tokens, num_threads=2)
        return make.from_transducer(encoder=files["encoder"], decoder=files["decoder"], joiner=files["joiner"],
                                    tokens=tokens, model_type=model_type, num_threads=2)

    def run(self, samples):
        """Returns the text, and leaves the time of every token in self.marks."""
        text = self._run(samples)
        if self.kind != "whisper" and len(samples) > ENOUGH * RATE and len(text.split()) < 2:
            # Depending on where exactly a clip is cut, these models can miss all of it. Silence around it helps.
            marks = self.marks
            again = self.padded(samples, AROUND)
            if len(again) > len(text):
                return again
            self.marks = marks
        return text

    def padded(self, samples, seconds=0.4):
        """The text, with some silence before and after the sound."""
        quiet = [0.0] * int(seconds * RATE)
        text = self._run(quiet + list(samples) + quiet)
        self.marks = [(max(0.0, at - seconds), piece) for at, piece in self.marks]
        return text

    def _run(self, samples):
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, samples)
        self.model.decode_stream(stream)
        result = stream.result
        self.marks = [] if self.kind == "whisper" else list(zip(result.timestamps, result.tokens))
        text = " ".join(result.text.split())
        if self.kind == "whisper":
            return unlooped(text)
        return text if self.kind != "ctc" or len(text) > 1 else ""     # a stray letter is what these make of music

    def glance(self, samples):
        """The words in a stretch that is probably no speech, or "" if there are none worth having.

        Only the models that stay silent when nobody speaks can do this. Whisper makes things up."""
        if self.kind == "whisper":
            return ""
        text = self.run(samples)
        return text if len(text.split()) > 2 and sum(c.isalpha() for c in text) >= 8 else ""


class Speech:
    """Everything between a stretch of speech and the lines Claude reads."""

    def __init__(self, so, settings, say, correct=lambda changed: None, used=0):
        self.say, self.correct = say, correct
        self.told = {}          # piece number: the letter its line went out with
        self.own = settings["speech"] != "default"
        self.words = Words(so, settings["speech"] if self.own else None)
        self.change(settings)
        self.voices = Voices(so, used) if settings["voices"] == "on" and hearing.can_tell_voices() else None

    def change(self, settings):
        """New settings, without loading everything again."""
        # Nobody knows which alphabets a model of the user's own should write.
        self.alphabet = Alphabet() if settings["mixups"] == "on" and not self.own else None

    def new_video(self):
        if self.voices:
            self.voices.forget()

    def _turns(self, at, samples, pieces):
        """Stretches by one voice each: (start, end, piece number), in samples."""
        numbered = [(start, start + len(piece), self.voices.add(at + start / RATE, piece)) for start, piece in pieces]
        out = []
        for start, end, number in numbered:     # letters are looked up last, when all pieces are in
            letter = self.voices.letters.get(number, "")
            had = self.voices.letters.get(out[-1][2], "") if out else ""
            if out and (not letter or letter.rstrip("?") == had.rstrip("?")
                        or (letter.endswith("?") and end - start < 1.5 * RATE)):
                out[-1] = (out[-1][0], end, out[-1][2])
            elif out and not had:
                out[-1] = (out[-1][0], end, number)
            else:
                out.append((start, end, number))
        return out

    def _text(self, samples, hurry):
        """The words, after a second try if they came out in an odd alphabet."""
        text = self.words.run(samples)
        if not hurry and self.alphabet and self.alphabet.odd(text):
            second = self.words.padded(samples)
            if second and (not self.alphabet.odd(second) or script(second) != script(text)):
                return second
        return text

    def take(self, at, samples, behind=0.0, text=None, lead=0):
        """at is when it was spoken. behind is how many seconds late we are. text is there if already known. lead is
        how many samples at the start may hold a first sound, but are no use for telling the voice."""
        hurry = behind > HURRY
        text = text or self._text(samples, hurry)
        marks = self.words.marks
        if not self.voices:
            turns = [(0, len(samples), None)]
        else:
            turns = self._turns(at, samples, [(lead + start, piece) for start, piece in (
                [(0, samples[lead:])] if hurry else self.voices.split(samples[lead:]))])
        if len(turns) > 1 and marks:
            # Hear it as a whole, then hand out the words by their times. Pieces are heard less well.
            texts = share(marks, [start / RATE for start, _end, _number in turns])
        elif len(turns) > 1:
            texts = [self._text(samples[start:end], hurry) for start, end, _number in turns]
        else:
            texts = [text]
        firsts = beginnings(marks)
        for (start, _end, number), words in zip(turns, texts):
            if any(c.isalnum() for c in words):
                letter = self.voices.letters.get(number, "") if self.voices else ""
                self.told[number] = letter
                self._pass_on({"at": at + start / RATE, "text": words, "voice": letter,
                               "to": at + _end / RATE,
                               "times": [round(t - start / RATE, 2) for t in firsts
                                         if start / RATE - 0.1 <= t < _end / RATE - 0.1 or len(turns) == 1],
                               "id": number and f"{os.getpid()}-{number}"}, words)
        self._correct()

    def _correct(self):
        """Say which earlier lines turned out to be another voice."""
        if not self.voices:
            return
        changed = {}
        for number, letter in self.told.items():
            now = self.voices.letters.get(number, "")
            if number and now != letter:
                self.told[number] = now
                changed[f"{os.getpid()}-{number}"] = now
        if changed:
            self.correct(changed)

    def _pass_on(self, item, text):
        ready = self.alphabet.settle(item, text) if self.alphabet else [item]
        for one in ready:
            self.say(one or {"at": time.time(), "text": "(one line was not clear)", "voice": ""})


def beginnings(marks):
    """When each word begins."""
    return [at for i, (at, piece) in enumerate(marks or []) if not i or piece[:1] in (" ", "\u2581")]


def share(marks, starts):
    """Split words over turns. marks are (seconds, piece), and a space begins a word."""
    words = []
    for at, piece in marks:
        if not words or piece[:1] in (" ", "\u2581"):
            words.append([at, ""])
        words[-1][1] += piece
    out = [""] * len(starts)
    for at, word in words:
        turn = max([i for i, start in enumerate(starts) if at >= start - 0.1], default=0)
        out[turn] += word
    return [" ".join(text.replace("\u2581", " ").split()) for text in out]
