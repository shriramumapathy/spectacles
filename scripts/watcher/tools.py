"""A small tool server (MCP over standard input and output) with one tool.

The helper agent calls `next` to wait for something worth seeing, and gets the
picture and the words straight back. It has no other tool, so nothing it sees on
the screen can make it do anything but talk.
"""

import base64
import json
import socket
import sys
import threading

from . import NAME, SLUG, __version__, runtime

NEXT = {
    "name": "next",
    "title": "Wait for the next look",
    "description": ("Only for the Spectacles watcher agent. Hands over your remark, if you have one, then waits "
                    "until there is something new in the user's box and returns it."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "remark": {"type": "string",
                       "description": "What to tell the user now, in one or two sentences. Leave it out to say nothing."},
            "important": {"type": "boolean",
                          "description": "True only if the user asked to be told about exactly this, or must know at "
                                         "once. It then reaches the chat too."},
            "first": {"type": "boolean", "description": "True in your very first call only."}},
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
    "_meta": {"anthropic/maxResultSizeChars": 20000},
}
OVER = "Watching has ended ({}). Don't call next again. Finish with your notes."

_lock = threading.Lock()
_open = {}


def _send(message):
    with _lock:
        sys.stdout.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
        sys.stdout.flush()


def _wait(number, given):
    """Ask the watcher for the next thing. Returns tool result content."""
    sock = runtime.connect()
    if not sock:
        return [{"type": "text", "text": OVER.format("nothing is being watched")}]
    _open[number] = sock
    data = b""
    try:
        sock.settimeout(None)
        sock.sendall(json.dumps(dict(given, do="next")).encode() + b"\n")
        while not data.endswith(b"\n"):
            part = sock.recv(65536)
            if not part:
                break
            data += part
    except OSError:
        pass
    finally:
        _open.pop(number, None)
        sock.close()
    try:
        reply = json.loads(data)
    except ValueError:
        alive = runtime.ask(do="status")
        return [{"type": "text", "text": "Another watcher took over. Don't call next again." if alive
                 else OVER.format("the watcher quit")}]
    if "ended" in reply:
        return [{"type": "text", "text": "\n".join(reply.get("lines", []) + [OVER.format(reply["ended"])])}]
    content = [{"type": "text", "text": "\n".join(reply["lines"])}] if reply["lines"] else []
    for path in reply["pictures"]:
        try:
            with open(path, "rb") as file:
                content.append({"type": "image", "mimeType": "image/png",
                                "data": base64.b64encode(file.read()).decode()})
        except OSError:
            content.append({"type": "text", "text": "(That picture is gone already.)"})
    return content


def _call(number, params):
    asked = params.get("arguments") or {}
    given = {"remark": asked["remark"] if isinstance(asked.get("remark"), str) else "",
             "important": asked.get("important") is True, "first": asked.get("first") is True}
    try:
        if params.get("name") != "next":
            raise ValueError("unknown tool")
        content = _wait(number, given)
        _send({"id": number, "result": {"content": content}})
    except Exception as error:
        _send({"id": number, "result": {"content": [{"type": "text", "text": str(error)}], "isError": True}})


def serve():
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, number, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method == "initialize":
            _send({"id": number, "result": {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SLUG, "title": NAME, "version": __version__}}})
        elif method == "tools/list":
            _send({"id": number, "result": {"tools": [NEXT]}})
        elif method == "tools/call":
            threading.Thread(target=_call, args=(number, params), daemon=True).start()
        elif method == "notifications/cancelled":
            sock = _open.pop(params.get("requestId"), None)
            if sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        elif number is not None:
            _send({"id": number, "result": {}} if method == "ping"
                  else {"id": number, "error": {"code": -32601, "message": "Method not found"}})
    return 0
