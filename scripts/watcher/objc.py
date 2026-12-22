"""Just enough of the Objective-C runtime to talk to macOS, through ctypes."""

import ctypes as C
import platform

P, D = C.c_void_p, C.c_double


class Point(C.Structure):
    _fields_ = [("x", D), ("y", D)]


class Rect(C.Structure):
    _fields_ = [("x", D), ("y", D), ("w", D), ("h", D)]


class Matrix(C.Structure):
    _fields_ = [(n, D) for n in ("a", "b", "c", "d", "tx", "ty")]


class Time(C.Structure):
    """CMTime. Valid when the flag is 1."""
    _fields_ = [("value", C.c_int64), ("scale", C.c_int32), ("flags", C.c_uint32), ("epoch", C.c_int64)]


def framework(name):
    return C.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def bind(lib, table):
    for name, (result, args) in table.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args


lib = C.CDLL("/usr/lib/libobjc.A.dylib")
bind(lib, {
    "objc_getClass": (P, [C.c_char_p]), "sel_registerName": (P, [C.c_char_p]), "objc_getProtocol": (P, [C.c_char_p]),
    "objc_allocateClassPair": (P, [P, C.c_char_p, C.c_size_t]), "objc_registerClassPair": (None, [P]),
    "class_addMethod": (C.c_bool, [P, P, P, C.c_char_p]), "class_addProtocol": (C.c_bool, [P, P]),
    "objc_autoreleasePoolPush": (P, []), "objc_autoreleasePoolPop": (None, [P]),
})
foundation, appkit = framework("Foundation"), framework("AppKit")      # AppKit has to come before any font
_send = C.cast(lib.objc_msgSend, P).value
_calls, _selectors, _kept = {}, {}, []


def cls(name):
    found = lib.objc_getClass(name.encode())
    if not found:
        raise AttributeError(name)
    return found


def sel(name):
    if name not in _selectors:
        _selectors[name] = lib.sel_registerName(name.encode())
    return _selectors[name]


def send(thing, name, *args, res=P, kinds=()):
    """[thing name:args]. kinds are the types of the arguments, all pointers unless given."""
    kinds = tuple(kinds) or (P,) * len(args)
    key = (res, kinds)
    if key not in _calls:
        _calls[key] = C.CFUNCTYPE(res, P, P, *kinds)(_send)
    return _calls[key](thing, sel(name), *args)


def can(thing, name):
    return send(thing, "respondsToSelector:", sel(name), res=C.c_bool)


def new(name):
    return send(send(cls(name), "alloc"), "init")


def release(thing):
    if thing:
        send(thing, "release", res=None)


def string(text):
    """An NSString that is released with the pool."""
    return send(cls("NSString"), "stringWithUTF8String:", text.encode(), kinds=(C.c_char_p,))


def text(thing):
    return (send(thing, "UTF8String", res=C.c_char_p) or b"").decode("utf-8", "replace") if thing else ""


def items(array):
    """The things in an NSArray."""
    count = send(array, "count", res=C.c_ulong) if array else 0
    return [send(array, "objectAtIndex:", i, kinds=(C.c_ulong,)) for i in range(count)]


def array_of(things):
    return send(cls("NSArray"), "arrayWithObjects:count:", (P * max(1, len(things)))(*things), len(things),
                kinds=(P, C.c_ulong))


def make_class(name, parent, methods, protocols=()):
    """A class of our own. methods is {selector: (result, argument types, encoding, function(self, *args))}."""
    made = lib.objc_allocateClassPair(cls(parent), name.encode(), 0)
    for method, (res, kinds, encoding, function) in methods.items():
        call = C.CFUNCTYPE(res, P, P, *kinds)(lambda me, _sel, *args, f=function: f(me, *args))
        _kept.append(call)
        lib.class_addMethod(made, sel(method), C.cast(call, P), encoding)
    for protocol in protocols:
        found = lib.objc_getProtocol(protocol.encode())
        if found:
            lib.class_addProtocol(made, found)
    lib.objc_registerClassPair(made)
    return made


class _Shape(C.Structure):
    _fields_ = [("reserved", C.c_ulong), ("size", C.c_ulong)]


class _Block(C.Structure):
    _fields_ = [("isa", P), ("flags", C.c_int), ("reserved", C.c_int), ("invoke", P), ("shape", C.POINTER(_Shape))]


_shape = _Shape(0, C.sizeof(_Block))


def block(function, *kinds):
    """A block that calls function(*args). It is global, so that nobody copies or frees it."""
    call = C.CFUNCTYPE(None, P, *kinds)(lambda _me, *args: function(*args))
    made = _Block(C.addressof(C.c_char.in_dll(lib_system, "_NSConcreteGlobalBlock")), 1 << 28, 0, C.cast(call, P),
                  C.pointer(_shape))
    _kept.append((call, made))
    return C.addressof(made)


lib_system = C.CDLL("/usr/lib/libSystem.B.dylib")


def version():
    """(major, minor) of macOS."""
    parts = (platform.mac_ver()[0] or "0.0").split(".")
    return int(parts[0]), int(parts[1]) if len(parts) > 1 else 0


class Pool:
    """Frees what macOS lends us in between."""

    def __enter__(self):
        self.pool = lib.objc_autoreleasePoolPush()

    def __exit__(self, *_):
        lib.objc_autoreleasePoolPop(self.pool)
