"""What the speakers are playing on Windows, through WASAPI loopback. Never the
microphone. Windows does the conversion to the rate and format we ask for."""

import array
import ctypes as C
import uuid

from .hearing import HearingError
from .steady import Steady

P, U, I64 = C.c_void_p, C.c_uint32, C.c_int64
SILENT = 2              # flag on a packet that holds nothing
TROUBLE = "This computer's sound could not be reached. Check that Windows has a speaker or headphones to play to."


class _Format(C.Structure):
    _pack_ = 1
    _fields_ = [("kind", C.c_uint16), ("channels", C.c_uint16), ("rate", U), ("bytes", U), ("align", C.c_uint16),
                ("bits", C.c_uint16), ("extra", C.c_uint16)]


def _id(text):
    return (C.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(thing, number, kinds, *args):
    """Method by its place in a COM interface. Raises if Windows says no."""
    table = C.cast(thing, C.POINTER(C.POINTER(P))).contents
    code = C.WINFUNCTYPE(C.c_int32, P, *kinds)(table[number])(thing, *args)
    if code < 0:
        raise OSError(f"0x{code & 0xFFFFFFFF:08X}")
    return code


class LoopbackSource(Steady):
    """The default speakers. While nothing plays, Windows sends nothing."""

    def __init__(self, rate, chunk):
        super().__init__(rate, chunk)
        self.ole = C.OleDLL("ole32")
        self.ole.CoCreateInstance.argtypes = [P, P, U, P, C.POINTER(P)]
        self.ole.CoTaskMemFree.restype, self.ole.CoTaskMemFree.argtypes = None, [P]
        self.things = []
        self.joined = set()
        self.open()

    def _join(self):
        """Every thread that uses COM has to say so once."""
        import threading
        me = threading.get_ident()
        if me not in self.joined:
            self.joined.add(me)
            try:
                self.ole.CoInitializeEx(None, 0)
            except OSError:
                pass

    def open(self):
        self._join()
        self.close()
        try:
            devices, device, client, capture = P(), P(), P(), P()
            self.ole.CoCreateInstance(_id("bcde0395-e52f-467c-8e3d-c4579291692e"), None, 23,
                                      _id("a95664d2-9614-4f35-a746-de8db63617e6"), C.byref(devices))
            self.things.append(devices)
            # The speakers that are the default now, for sound and video.
            _call(devices, 4, [C.c_int, C.c_int, P], 0, 1, C.byref(device))
            self.things.append(device)
            _call(device, 3, [P, U, P, P], _id("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2"), 23, None, C.byref(client))
            self.things.append(client)
            shape = _Format(1, 1, self.rate, self.rate * 2, 2, 16, 0)
            # Loopback, shared, a second of room, converted for us.
            _call(client, 3, [C.c_int, U, I64, I64, P, P], 0, 0x00020000 | 0x80000000 | 0x08000000, 10_000_000, 0,
                  C.byref(shape), None)
            _call(client, 14, [P, P], _id("c8adbd64-e71e-48a0-a4de-185c395cd317"), C.byref(capture))
            self.things.append(capture)
            _call(client, 10, [])
            self.client, self.capture = client, capture
        except OSError as error:
            self.close()
            raise HearingError(f"{TROUBLE} ({error})") from error
        self.reset()

    def fetch(self):
        self._join()
        try:
            self._packets()
        except OSError:             # headphones were unplugged, for example
            self.open()

    def _packets(self):
        while True:
            size = U()
            _call(self.capture, 5, [P], C.byref(size))
            if not size.value:
                return
            data, frames, flags = P(), U(), U()
            _call(self.capture, 3, [P, P, P, P, P], C.byref(data), C.byref(frames), C.byref(flags), None, None)
            if flags.value & SILENT:
                self.put([0] * frames.value)
            else:
                self.put(array.array("h", C.string_at(data, frames.value * 2)))
            _call(self.capture, 4, [U], frames)

    def close(self):
        while self.things:
            thing = self.things.pop()
            table = C.cast(thing, C.POINTER(C.POINTER(P))).contents
            C.WINFUNCTYPE(U, P)(table[2])(thing)
