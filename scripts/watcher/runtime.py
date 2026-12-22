"""Private runtime folder, control socket and processes, on every system."""

import hmac
import json
import os
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading

from . import SLUG

WINDOWS = sys.platform == "win32"
KEY = 64                # length of the password on the control socket, where it needs one


def folder():
    """A folder only this user can open, in memory where the system offers it."""
    if WINDOWS:             # inside the user's own profile, which others can't open
        path = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), SLUG, "run")
        os.makedirs(path, exist_ok=True)
        return path
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and os.path.isdir(base) and os.access(base, os.W_OK):
        path = os.path.join(base, SLUG)
    else:
        path = os.path.join(tempfile.gettempdir(), f"{SLUG}-{os.getuid()}")
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError(f"{path} belongs to someone else. Remove it and try again.")
    os.chmod(path, 0o700)
    return path


def frames():
    return os.path.join(folder(), "live")


def reset_frames():
    shutil.rmtree(frames(), ignore_errors=True)
    os.mkdir(frames(), 0o700)


def socket_path():
    return os.path.join(folder(), "control")


def serve():
    """The socket the watcher answers on."""
    path = socket_path()
    if os.path.exists(path):
        os.unlink(path)
    if WINDOWS:
        # No file sockets for Python there. This one only listens to this computer,
        # and the password to it is in a file only this user can read.
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        _keys[server] = secrets.token_hex(KEY // 2)
        with open(path + ".new", "w") as file:
            file.write(f"{server.getsockname()[1]} {_keys[server]}")
        os.replace(path + ".new", path)
        return server
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    os.chmod(path, 0o600)
    server.listen(8)
    return server


_keys = {}


def accept(server):
    """The next one who wants something, or None if they may not ask."""
    try:
        client, _ = server.accept()
    except OSError:
        return None
    try:
        if server in _keys:
            client.settimeout(0.5)
            said = b""
            while len(said) < KEY:
                part = client.recv(KEY - len(said))
                if not part:
                    raise OSError
                said += part
            if not hmac.compare_digest(said, _keys[server].encode()):
                raise OSError
        client.settimeout(2)
        return client
    except OSError:
        client.close()
        return None


def connect(timeout=5):
    """A socket to the running watcher, or None."""
    key = b""
    if WINDOWS:
        try:
            with open(socket_path()) as file:
                port, key = file.read().split()
            where, key = ("127.0.0.1", int(port)), key.encode()
        except (OSError, ValueError):
            return None
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    else:
        where, sock = socket_path(), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(where)
        sock.sendall(key)
        return sock
    except OSError:
        sock.close()
        return None


def ask(timeout=5, **request):
    """Send one request and return the reply, or None if nothing is running."""
    sock = connect(timeout)
    if not sock:
        return None
    with sock:
        try:
            sock.sendall(json.dumps(request).encode() + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                part = sock.recv(65536)
                if not part:
                    break
                data += part
            return json.loads(data) if data else None
        except (OSError, ValueError):
            return None


# processes

def _quiet():
    """No console window may pop up."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}


def detach(command, log):
    """Start a process that outlives us. Returns the one line it reports first."""
    if WINDOWS:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(command + ["1"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                                   creationflags=flags, cwd=folder())
        with process.stdout as pipe:
            line = pipe.readline()
        process.returncode = 0          # not ours to wait for
        return line
    read, write = os.pipe()
    subprocess.Popen(command + [str(write)], stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=[write],
                     start_new_session=True, cwd="/")
    os.close(write)
    with os.fdopen(read, "rb") as pipe:
        return pipe.readline()


class _Pipe:
    """What a process says, through a socket, as Windows can only wait for those."""

    def __init__(self, source):
        self.out, into = socket.socketpair()
        self.out.setblocking(False)
        threading.Thread(target=self._pump, args=(source, into), daemon=True).start()

    @staticmethod
    def _pump(source, into):
        try:
            while True:
                data = os.read(source.fileno(), 65536)
                if not data:
                    break
                into.sendall(data)
        except (OSError, ValueError):
            pass
        into.close()
        source.close()

    def fileno(self):
        return self.out.fileno()

    def read(self, size):
        """None when there is nothing yet, empty at the end, as an unblocked pipe does it."""
        try:
            return self.out.recv(size)
        except BlockingIOError:
            return None
        except OSError:
            return b""

    def close(self):
        self.out.close()


def child(command):
    """Start a process of our own. Its stdout can be waited for and never blocks."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **_quiet())
    if WINDOWS:
        process.stdout = _Pipe(process.stdout)
    else:
        os.set_blocking(process.stdout.fileno(), False)
    return process


def alive(number):
    """Is there a process with this number?"""
    if WINDOWS:             # there, os.kill would end it
        import ctypes as C
        kernel = C.WinDLL("kernel32")
        kernel.OpenProcess.restype = C.c_void_p
        found = kernel.OpenProcess(0x100000, 0, number)             # SYNCHRONIZE
        if not found:
            return False
        going = kernel.WaitForSingleObject(C.c_void_p(found), 0) == 0x102
        kernel.CloseHandle(C.c_void_p(found))
        return going
    try:
        os.kill(number, 0)
        return True
    except OSError:
        return False


def same_path(a, b):
    """Windows writes one path in many ways: C:\\x, c:/x and, in Git Bash, /c/x."""
    return plain_path(a) == plain_path(b)


def plain_path(path):
    if not WINDOWS:
        return path
    path = path.replace("\\", "/")
    if path[:1] == "/" and path[2:3] == "/" and path[1:2].isalpha():
        path = path[1] + ":" + path[2:]
    return path.lower()


def utf8():
    """Speak UTF-8 with Claude Code, whatever the system prefers."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if WINDOWS and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n" if stream is not sys.stdin else None)
