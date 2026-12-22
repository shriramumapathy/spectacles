"""What a missing part is called on this Linux, and the command that installs it."""

import os

# Each family: how to install, then the packages for each part.
FAMILIES = {
    "debian": ("sudo apt install", {
        "x11": "libx11-6", "xrandr": "libxrandr2", "cairo": "libcairo2", "pulse": "libpulse0",
        "portal": "python3-gi gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-base gstreamer1.0-pipewire"}),
    "fedora": ("sudo dnf install", {
        "x11": "libX11", "xrandr": "libXrandr", "cairo": "cairo", "pulse": "pulseaudio-libs",
        "portal": "python3-gobject gstreamer1-plugins-base pipewire-gstreamer"}),
    "arch": ("sudo pacman -S", {
        "x11": "libx11", "xrandr": "libxrandr", "cairo": "cairo", "pulse": "libpulse",
        "portal": "python-gobject gst-plugins-base gst-plugin-pipewire"}),
    "suse": ("sudo zypper install", {
        "x11": "libX11-6", "xrandr": "libXrandr2", "cairo": "libcairo2", "pulse": "libpulse0",
        "portal": "python3-gobject typelib-1_0-GstApp-1_0 gstreamer-plugins-base gstreamer-plugin-pipewire"}),
    "alpine": ("sudo apk add", {
        "x11": "libx11", "xrandr": "libxrandr", "cairo": "cairo", "pulse": "libpulse",
        "portal": "py3-gobject3 gst-plugins-base gst-plugin-pipewire"}),
}
LIKE = {"ubuntu": "debian", "rhel": "fedora", "centos": "fedora", "opensuse": "suse", "sles": "suse"}


def _names(path="/etc/os-release"):
    """What this system calls itself, then what it says it resembles."""
    found = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            for line in file:
                key, _, value = line.strip().partition("=")
                found[key] = value.strip("\"'").lower()
    except OSError:
        pass
    return [found.get("ID", "")] + found.get("ID_LIKE", "").split()


def family():
    """debian, fedora, arch, suse, alpine, nixos or None."""
    for name in _names():
        name = LIKE.get(name, "suse" if name.startswith("opensuse") else name)
        if name in FAMILIES or name == "nixos":
            return name
    return None


def advice(part):
    """One sentence that says how to get a part."""
    here = family()
    if here == "nixos":
        return ("NixOS keeps libraries where other programs can't find them. Start Claude Code from a shell that has "
                "this one, with its folder in LD_LIBRARY_PATH.")
    if here:
        how, names = FAMILIES[here]
        if here == "fedora" and os.path.exists("/run/ostree-booted"):
            return f"Run: sudo rpm-ostree install {names[part]}, then restart the computer."
        return f"Run: {how} {names[part]}"
    known = ", ".join(f"{name.capitalize()}: {names[part]}" for name, (_how, names) in FAMILIES.items())
    return f"Install it with your package manager ({known})."
