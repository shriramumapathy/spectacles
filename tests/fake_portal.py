#!/usr/bin/python3
"""A stand-in ScreenCast portal for machines without a GPU.

Speaks the real D-Bus protocol and streams live pictures of a wlroots desktop
(taken with grim) over real PipeWire. Needs PyGObject, GStreamer, grim, pw-dump.
"""

import json
import os
import socket
import subprocess
import sys

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

XML = """<node><interface name="org.freedesktop.portal.ScreenCast">
<method name="CreateSession"><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<method name="SelectSources"><arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<method name="Start"><arg type="o" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
<method name="OpenPipeWireRemote"><arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="h" direction="out"/></method>
</interface></node>"""
REQUEST = "org.freedesktop.portal.Request"
W, H = int(sys.argv[1]), int(sys.argv[2])
Gst.init(None)
pipe = Gst.parse_launch(
    f"appsrc name=in is-live=true max-buffers=1 leaky-type=downstream do-timestamp=true format=time caps=video/x-raw,format=BGRx,width={W},height={H},"
    "framerate=5/1 ! pipewiresink name=out mode=provide sync=false "
    "stream-properties=props,node.name=fake-monitor,media.class=Video/Source")
feed = pipe.get_by_name("in")


def push():
    ppm = subprocess.run(["grim", "-t", "ppm", "-"], capture_output=True).stdout
    if len(ppm) > W * H * 3:
        rgb, body = ppm[-W * H * 3:], bytearray(W * H * 4)
        body[0::4], body[1::4], body[2::4] = rgb[2::3], rgb[1::3], rgb[0::3]
        body = bytes(body)
        feed.emit("push-buffer", Gst.Buffer.new_wrapped(body))
    return True


def node_id():
    for item in json.loads(subprocess.run(["pw-dump"], capture_output=True).stdout):
        if item.get("info", {}).get("props", {}).get("node.name") == "fake-monitor":
            return item["id"]
    raise RuntimeError("no node")


def call(bus, sender, _path, _iface, method, params, invocation):
    args = params.unpack()
    if method == "OpenPipeWireRemote":
        sock = socket.socket(socket.AF_UNIX)
        sock.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], "pipewire-0"))
        fds = Gio.UnixFDList.new()
        invocation.return_value_with_unix_fd_list(GLib.Variant("(h)", (fds.append(sock.fileno()),)), fds)
        return
    who = sender[1:].replace(".", "_")
    request = f"/org/freedesktop/portal/desktop/request/{who}/{args[-1]['handle_token']}"
    results = {}
    if method == "CreateSession":
        results["session_handle"] = GLib.Variant("s", f"/org/freedesktop/portal/desktop/session/{who}/s1")
    if method == "Start":
        results["streams"] = GLib.Variant("a(ua{sv})", [(node_id(), {
            "position": GLib.Variant("(ii)", (0, 0)), "size": GLib.Variant("(ii)", (W, H))})])
    invocation.return_value(GLib.Variant("(o)", (request,)))
    code = 1 if method == "Start" and os.environ.get("FAKE_PORTAL_DENY") else 0
    bus.emit_signal(sender, request, REQUEST, "Response", GLib.Variant("(ua{sv})", (code, results)))


push()
pipe.set_state(Gst.State.PLAYING)
GLib.timeout_add(200, push)
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE,
                 lambda bus, _n: bus.register_object("/org/freedesktop/portal/desktop", info, call, None, None),
                 None, None)
GLib.MainLoop().run()
