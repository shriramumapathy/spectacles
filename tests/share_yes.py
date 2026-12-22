"""For test_wayland.py: the part of a desktop that asks the user what to share. This one always says yes,
and shares a plain picture through PipeWire. Everything around it is the real thing."""

import json
import subprocess
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

SHAPE = """<node><interface name="org.freedesktop.impl.portal.ScreenCast">
<method name="CreateSession"><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="s" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="u" direction="out"/><arg type="a{sv}" direction="out"/></method>
<method name="SelectSources"><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="s" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="u" direction="out"/><arg type="a{sv}" direction="out"/></method>
<method name="Start"><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="u" direction="out"/>
<arg type="a{sv}" direction="out"/></method>
<property name="AvailableSourceTypes" type="u" access="read"/><property name="AvailableCursorModes" type="u" access="read"/>
<property name="version" type="u" access="read"/></interface>
<interface name="org.freedesktop.impl.portal.Session"><method name="Close"/><signal name="Closed"/>
<property name="version" type="u" access="read"/></interface></node>"""

Gst.init(None)
picture = Gst.parse_launch(
    "videotestsrc is-live=true pattern=smpte ! video/x-raw,format=BGRx,width=1280,height=800,framerate=10/1 ! "
    "pipewiresink mode=provide stream-properties=props,node.name=share_yes,media.class=Video/Source")
picture.set_state(Gst.State.PLAYING)


def things():
    """[(id, kind, properties)] of everything PipeWire knows."""
    found = json.loads(subprocess.run(["pw-dump"], stdout=subprocess.PIPE).stdout or b"[]")
    return [(t["id"], t["type"].rsplit(":", 1)[-1], (t.get("info") or {}).get("props") or {}) for t in found]


def connect():
    """Join the picture to whoever wants it. A session manager does this on a desktop, but needs a login."""
    now = things()
    ports = [(i, str(p.get("node.id")), p.get("port.direction")) for i, kind, p in now if kind == "Port"]
    out = [i for i, owner, way in ports if owner == str(NODE) and way == "out"]
    wants = {str(i) for i, kind, p in now if kind == "Node" and p.get("media.class") == "Stream/Input/Video"}
    for i, owner, way in ports:
        if out and owner in wants and way == "in" and i not in joined:
            joined.add(i)
            done = subprocess.run(["pw-link", str(out[0]), str(i)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            print("linked", out[0], i, done.returncode, done.stdout.decode(), flush=True)
    note = str((NODE, ports, wants, [(i, p.get("node.name"), p.get("media.class")) for i, kind, p in now if kind == "Node"]))
    if note != getattr(connect, "note", ""):
        connect.note = note
        print("share_yes:", note, flush=True)
    return True


def node():
    for _ in range(50):
        for number, _kind, props in things():
            if props.get("node.name") == "share_yes":
                return number
        time.sleep(0.1)
    raise SystemExit("PipeWire never showed the picture")


NODE, joined = node(), set()
shape = Gio.DBusNodeInfo.new_for_xml(SHAPE)


def called(bus, _sender, _path, _interface, method, args, invocation):
    out = {}
    if method == "Close":
        return invocation.return_value(None)
    if method == "CreateSession":
        bus.register_object(args.unpack()[1], shape.interfaces[1], called, asked, None)
    if method == "Start":
        out = {"streams": GLib.Variant("a(ua{sv})", [(NODE, {
            "position": GLib.Variant("(ii)", (0, 0)), "size": GLib.Variant("(ii)", (1280, 800)),
            "source_type": GLib.Variant("u", 1)})])}
    invocation.return_value(GLib.Variant("(ua{sv})", (0, out)))


def asked(_bus, _sender, _path, _interface, name):
    return GLib.Variant("u", {"AvailableSourceTypes": 1, "AvailableCursorModes": 7}.get(name, 4))


bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.register_object("/org/freedesktop/portal/desktop", shape.interfaces[0], called, asked, None)
Gio.bus_own_name_on_connection(bus, "org.freedesktop.impl.portal.desktop.shareyes", Gio.BusNameOwnerFlags.NONE,
                               None, None)
GLib.timeout_add(300, connect)
GLib.MainLoop().run()
