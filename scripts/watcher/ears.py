"""The listening process: turns what the computer is playing into words.

It loads its models early, but opens the sound only when the watcher says so,
which is while Claude is connected and nothing is paused. The watcher ends it
if it does not confirm that the sound is shut.
Sound is held in memory for a few seconds and never written to disk.
"""

import array
import ctypes as C
import os
import queue
import sys
import threading
import time

from . import NAME, hearing, settings
from .speech import HURRY, Speech
from .desk import Missing

RATE = 16000
CHUNK = RATE // 10
NEW = object()          # marks the start of another video in the queue
LAST = object()         # marks the end: nothing after it counts
HOLD = object()         # marks a pause
CHANGE = object()       # settings changed
LONGEST = 7            # seconds of unbroken speech before it is cut
SOUND_SPAN = 5          # seconds per guess at music, laughter and so on
SOUND_SURE = 0.35
QUIET = 0.003           # softer than this is silence
LEAD = 0.5              # seconds added before a stretch of speech, as its first sound is easily missed
DOUBT = 1.5             # loud stretches longer than this are checked for speech the detector missed
STALE = 20              # seconds of pure silence before reopening, in case the output changed

# Labels that say nothing useful next to a picture and a transcript.
DULL = {"Speech", "Speech synthesizer", "Male speech, man speaking", "Female speech, woman speaking",
        "Child speech, kid speaking", "Narration, monologue", "Conversation", "Silence", "Animal",
        "Domestic animals, pets", "Inside, small room", "Inside, large room or hall", "Inside, public space",
        "Outside, urban or manmade", "Outside, rural or natural", "Sound effect", "Noise", "White noise",
        "Pink noise", "Static", "Hum", "Mains hum", "Musical instrument", "Vehicle", "Television", "Radio",
        "Field recording", "Single-lens reflex camera", "Clicking"}


class _Spec(C.Structure):
    _fields_ = [("format", C.c_int), ("rate", C.c_uint32), ("channels", C.c_uint8)]


class _Buffering(C.Structure):
    _fields_ = [(n, C.c_uint32) for n in ("maxlength", "tlength", "prebuf", "minreq", "fragsize")]


class PulseSource:
    """What the speakers are playing, through PulseAudio or PipeWire. Never the microphone."""

    def __init__(self):
        from .xlib import _load
        self.lib = lib = _load("pulse-simple", "libpulse-simple.so.0", "libpulse0")
        P = C.c_void_p
        lib.pa_simple_new.restype = P
        lib.pa_simple_new.argtypes = [C.c_char_p, C.c_char_p, C.c_int, C.c_char_p, C.c_char_p,
                                      C.POINTER(_Spec), P, C.POINTER(_Buffering), C.POINTER(C.c_int)]
        lib.pa_simple_read.argtypes = [P, P, C.c_size_t, C.POINTER(C.c_int)]
        lib.pa_simple_free.argtypes = [P]
        lib.pa_simple_free.restype = None
        self.stream = None
        self.open()

    def open(self):
        self.close()
        spec, error = _Spec(3, RATE, 1), C.c_int()         # 3 is signed 16-bit, little endian
        most = 0xFFFFFFFF
        buffering = _Buffering(most, most, most, most, CHUNK * 2)
        self.stream = self.lib.pa_simple_new(None, NAME.encode(), 2, b"@DEFAULT_MONITOR@",
                                             b"what your speakers are playing", C.byref(spec), None,
                                             C.byref(buffering), C.byref(error))
        if not self.stream:
            raise hearing.HearingError("This computer's sound could not be reached. It needs PulseAudio, or "
                                       "PipeWire with its PulseAudio service.")

    def read(self):
        """The next tenth of a second, as 16-bit samples."""
        raw, error = C.create_string_buffer(CHUNK * 2), C.c_int()
        if self.lib.pa_simple_read(self.stream, raw, CHUNK * 2, C.byref(error)) < 0:
            raise hearing.HearingError("The sound stream ended.")
        return array.array("h", raw.raw)

    def close(self):
        if self.stream:
            self.lib.pa_simple_free(self.stream)
            self.stream = None


def computer_sound():
    """What the speakers are playing, on this system."""
    if sys.platform == "win32":
        from .win_sound import LoopbackSource
        return LoopbackSource(RATE, CHUNK)
    if sys.platform == "darwin":
        from .mac_sound import MacSound
        return MacSound(RATE, CHUNK)
    return PulseSource()


class Listener:
    """Feeds sound in, reports words and sounds."""

    def __init__(self, choices, report=hearing.report, used=0):
        self.report = report
        so = hearing.engine()
        part = hearing.part
        vad = so.VadModelConfig()
        vad.silero_vad.model = part("voice", "silero_vad.onnx")
        vad.silero_vad.threshold = 0.2     # low, or loud music hides speech
        vad.silero_vad.min_silence_duration = 0.45
        vad.silero_vad.min_speech_duration = 0.25
        vad.silero_vad.max_speech_duration = LONGEST
        vad.sample_rate = RATE
        self.vad = so.VoiceActivityDetector(vad, buffer_size_in_seconds=60)
        self.window = vad.silero_vad.window_size
        self.speech = Speech(so, choices, lambda line: report("said", **line),
                             lambda changed: report("voices", ids=changed), used)
        self.tagger = so.AudioTagging(so.AudioTaggingConfig(
            model=so.AudioTaggingModelConfig(ced=part("sounds", "model.int8.onnx"), num_threads=1,
                                             provider="cpu"),
            labels=part("sounds", "class_labels_indices.csv"), top_k=6))
        self.pending, self.span = [], []
        self.fed = 0
        self.recent, self.done = [], 0      # sound not worked out yet, and where in the stream it begins
        self.now = 0.0          # when the last sound was played
        self.since = None       # where in the stream the speech going on now began
        self.told = 0.0         # when progress was last reported
        self.behind = 0.0       # seconds between hearing something and getting to it

    def finish(self):
        """No more sound is coming, so work out what is left."""
        self.vad.flush()
        self._speech(self.now)
        self._missed(self.now, self.fed)
        self.vad.reset()
        self.pending, self.span, self.fed = [], [], 0
        self.recent, self.done = [], 0

    def feed(self, now, samples):
        """samples are floats from -1 to 1. now is when the last one was played."""
        self.now = now
        self.pending += samples
        self.span += samples
        while len(self.pending) >= self.window:
            self.vad.accept_waveform(self.pending[:self.window])
            self.fed += self.window
            self.recent += self.pending[:self.window]
            del self.pending[:self.window]
            self._speech(now)
            if self.fed - self.done > LONGEST * RATE and not self.vad.is_speech_detected():
                self._missed(now, self._pause())
            talking = self.vad.is_speech_detected()
            self.since = (self.fed if self.since is None else self.since) if talking else None
        if now - self.told >= 0.5:
            # Up to when everything said has been passed on, so that pictures can wait for their words.
            self.told = now
            left = self.fed - max(self.done, self.since - RATE // 2) if self.since is not None else 0
            self.report("upto", at=now - max(0, left) / RATE)
        if self.behind > HURRY:
            self.span = []
        if len(self.span) >= RATE * SOUND_SPAN:
            self._sounds(now)

    def _speech(self, now):
        while not self.vad.empty():
            segment = self.vad.front
            end = segment.start + len(segment.samples)
            self.vad.pop()
            start = max(self.done, segment.start - int(LEAD * RATE))
            if start - self.done >= DOUBT * RATE:
                self._missed(now, start)
            samples = self._until(start, end)
            if samples:
                self.speech.take(now - (self.fed - start) / RATE, samples, self.behind,
                                 lead=max(0, segment.start - start))

    def _until(self, start, end):
        """The sound from start to end. Everything up to there counts as dealt with."""
        samples = self.recent[max(0, start - self.done):max(0, end - self.done)]
        del self.recent[:max(0, end - self.done)]
        self.done = max(self.done, end)
        return samples

    def _pause(self):
        """The quietest moment of the last two seconds, to cut at."""
        step, best = RATE // 10, None
        for at in range(len(self.recent) - 2 * RATE, len(self.recent) - step, step):
            loud = sum(s * s for s in self.recent[at:at + step:5])
            if best is None or loud < best[0]:
                best = (loud, at + step // 2)
        return self.done + best[1]

    def _missed(self, now, end):
        """Sound that did not seem to be speech. Loud music hides speech from the detector, but not always
        from the speech model, so let that have a look when it is quick enough."""
        start = self.done
        samples = self._until(start, end)
        if len(samples) < DOUBT * RATE or self.behind > HURRY \
                or (sum(s * s for s in samples[::7]) / (len(samples) / 7)) ** 0.5 < QUIET:
            return
        text = self.speech.words.glance(samples)
        if text:
            self.speech.take(now - (self.fed - start) / RATE, samples, self.behind, text)

    def _sounds(self, now):
        span, self.span = self.span, []
        if (sum(s * s for s in span[::7]) / (len(span) / 7)) ** 0.5 < QUIET:
            return
        stream = self.tagger.create_stream()
        stream.accept_waveform(RATE, span)
        names = [e.name.split(",")[0].lower() for e in self.tagger.compute(stream)
                 if e.prob >= SOUND_SURE and e.name not in DULL]
        if names:
            self.report("sounds", at=now - SOUND_SPAN, names=names[:3])


class Tap:
    """Opens and shuts the sound. The models may still be loading while it is open."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.shut = None        # set to end the stream that is open now
        self.source = None

    def open(self):
        if self.shut:
            return
        try:
            source = computer_sound()
        except (hearing.HearingError, Missing) as error:
            self.chunks.put((None, str(error)))
            return
        self.shut = threading.Event()
        threading.Thread(target=self._capture, args=(source, self.shut), daemon=True).start()
        hearing.report("listening")

    def close(self):
        if self.shut:
            self.shut.set()
            self.shut = None
            return True
        return False

    def _capture(self, source, shut):
        """Keep reading, so nothing is lost while words are being worked out."""
        still = 0
        try:
            while not shut.is_set():
                chunk = source.read()
                still = 0 if any(chunk) else still + 1
                if still * CHUNK >= STALE * RATE:
                    still = 0
                    source.open()
                if not shut.is_set():
                    self.chunks.put((time.time(), chunk))
            source.close()
            hearing.report("deaf")
        except hearing.HearingError as error:
            if not shut.is_set():
                self.chunks.put((None, str(error)))
            else:
                hearing.report("deaf")


def _obey(chunks, tap):
    """Orders from the watcher, one per line. It holds our stdin open, so when it goes, so do we.

    listen, hold: open or shut the sound. new: another video. change: settings
    changed. done: shut the sound, finish what was heard, and leave."""
    for line in sys.stdin.buffer.raw:       # unbuffered, or leaving would wait for this thread
        order = line.decode("ascii", "replace").strip()
        if order == "listen":
            tap.open()
        elif order == "hold":
            if tap.close():
                chunks.put(HOLD)
        elif order == "new":
            chunks.put(NEW)
        elif order == "change":
            chunks.put(CHANGE)
        elif order == "done":
            tap.close()
            chunks.put(LAST)
    os._exit(0)


def listen(used=0):
    """Loads the models at once, but opens the sound only when told to."""
    chunks = queue.Queue()
    tap = Tap(chunks)
    threading.Thread(target=_obey, args=(chunks, tap), daemon=True).start()
    try:
        listener = Listener(settings.load(), used=used)
    except (hearing.HearingError, Missing) as error:
        hearing.report("failed", why=str(error))
        return 1
    except Exception as error:      # a broken engine must not look like silence
        hearing.report("failed", why=f"The speech engine did not start ({error}).")
        return 1
    hearing.report("loaded")
    while True:
        try:
            got = chunks.get(timeout=1)
        except queue.Empty:
            if tap.shut:            # nothing is playing, so there are no words to wait for
                hearing.report("upto", at=time.time())
            continue
        if got is LAST:
            listener.finish()
            hearing.report("finished")
            return 0
        if got is NEW:
            listener.speech.new_video()
            continue
        if got is HOLD:
            listener.finish()
            continue
        if got is CHANGE:
            listener.finish()
            listener.speech.change(settings.load())
            continue
        at, chunk = got
        if at is None:
            hearing.report("failed", why=chunk)
            return 1
        if chunks.qsize() > 600 and tap.shut:
            # A minute behind: skip ahead rather than fall further back.
            orders = []
            while chunks.qsize() > 10:
                item = chunks.get()
                if not isinstance(item, tuple) or not isinstance(item[0], float):
                    orders.append(item)
            for order in orders:
                chunks.put(order)
            hearing.report("skipped")
            continue
        listener.behind = time.time() - at
        listener.feed(at, [s / 32768 for s in chunk])
