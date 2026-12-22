"""Private runtime folder, control socket and the client side of it."""

import json
import os
import shutil
import socket
import stat
import tempfile

from . import SLUG


def folder():
    """A folder only this user can open, in memory where the system offers it."""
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


def connect(timeout=5):
    """A socket to the running watcher, or None."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(socket_path())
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
