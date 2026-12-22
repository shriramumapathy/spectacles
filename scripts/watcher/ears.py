"""The listening process: turns what the computer is playing into words.

It runs only while Claude is connected and nothing is paused. The watcher ends
it to stop hearing, so there is no state in which it listens but should not.
Sound is held in memory for a few seconds and never written to disk.
"""

import array
import ctypes as C
import os
import queue
import sys
import threading
import time

from . import NAME, hearing
from .xlib import Missing, _load

RATE = 16000
CHUNK = RATE // 10
LONGEST = 12            # seconds of unbroken speech before it is cut
SOUND_SPAN = 5          # seconds per guess at music, laughter and so on
SOUND_SURE = 0.35
QUIET = 0.003           # softer than this is silence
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


class Listener:
    """Feeds sound in, reports words and sounds."""

    def __init__(self, language, report=hearing.report):
        self.report = report
        so = hearing.engine()
        part = hearing.part
        vad = so.VadModelConfig()
        vad.silero_vad.model = part("voice", "silero_vad.onnx")
        vad.silero_vad.threshold = 0.45
        vad.silero_vad.min_silence_duration = 0.45
        vad.silero_vad.min_speech_duration = 0.25
        vad.silero_vad.max_speech_duration = LONGEST
        vad.sample_rate = RATE
        self.vad = so.VoiceActivityDetector(vad, buffer_size_in_seconds=60)
        self.window = vad.silero_vad.window_size
        if language == "english":
            self.words = so.OfflineRecognizer.from_moonshine(
                preprocessor=part("english", "preprocess.onnx"), encoder=part("english", "encode.int8.onnx"),
                uncached_decoder=part("english", "uncached_decode.int8.onnx"),
                cached_decoder=part("english", "cached_decode.int8.onnx"),
                tokens=part("english", "tokens.txt"), num_threads=1)
        elif language == "european":
            self.words = so.OfflineRecognizer.from_transducer(
                encoder=part("european", "encoder.int8.onnx"), decoder=part("european", "decoder.int8.onnx"),
                joiner=part("european", "joiner.int8.onnx"), tokens=part("european", "tokens.txt"),
                model_type="nemo_transducer", num_threads=2)
        else:
            size = "small" if language == "world" else "base"
            self.words = so.OfflineRecognizer.from_whisper(
                encoder=part(language, f"{size}-encoder.int8.onnx"),
                decoder=part(language, f"{size}-decoder.int8.onnx"),
                tokens=part(language, f"{size}-tokens.txt"), num_threads=2)
        self.tagger = so.AudioTagging(so.AudioTaggingConfig(
            model=so.AudioTaggingModelConfig(ced=part("sounds", "model.int8.onnx"), num_threads=1,
                                             provider="cpu"),
            labels=part("sounds", "class_labels_indices.csv"), top_k=6))
        self.pending, self.span = [], []
        self.fed = 0

    def feed(self, now, samples):
        """samples are floats from -1 to 1. now is when the last one was played."""
        self.pending += samples
        self.span += samples
        while len(self.pending) >= self.window:
            self.vad.accept_waveform(self.pending[:self.window])
            self.fed += self.window
            del self.pending[:self.window]
            self._speech(now)
        if len(self.span) >= RATE * SOUND_SPAN:
            self._sounds(now)

    def _speech(self, now):
        while not self.vad.empty():
            segment = self.vad.front
            samples, start = segment.samples, segment.start
            stream = self.words.create_stream()
            stream.accept_waveform(RATE, samples)
            self.vad.pop()
            self.words.decode_stream(stream)
            text = " ".join(stream.result.text.split())
            if any(c.isalnum() for c in text):
                self.report("said", at=now - (self.fed - start) / RATE, text=text)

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


def _leave_with_parent():
    """The watcher holds our stdin open. When it goes, so do we."""
    while sys.stdin.buffer.read(1):
        pass
    os._exit(0)


def _capture(source, chunks):
    """Keep reading, so nothing is lost while words are being worked out."""
    still = 0
    try:
        while True:
            chunk = source.read()
            still = 0 if any(chunk) else still + 1
            if still * CHUNK >= STALE * RATE:
                still = 0
                source.open()
            chunks.put((time.time(), chunk))
    except hearing.HearingError as error:
        chunks.put((None, str(error)))


def listen(language):
    threading.Thread(target=_leave_with_parent, daemon=True).start()
    try:
        listener = Listener(language)
        source = PulseSource()
    except (hearing.HearingError, Missing) as error:
        hearing.report("failed", why=str(error))
        return 1
    except Exception as error:      # a broken engine must not look like silence
        hearing.report("failed", why=f"The speech engine did not start ({error}).")
        return 1
    hearing.report("listening")
    chunks = queue.Queue()
    threading.Thread(target=_capture, args=(source, chunks), daemon=True).start()
    while True:
        at, chunk = chunks.get()
        if at is None:
            hearing.report("failed", why=chunk)
            return 1
        if chunks.qsize() > 600:    # a minute behind: skip ahead rather than fall further back
            while chunks.qsize() > 10:
                chunks.get()
            hearing.report("skipped")
            continue
        listener.feed(at, [s / 32768 for s in chunk])
