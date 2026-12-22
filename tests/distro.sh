#!/bin/sh
# For the workflow: get what the tests need on this Linux, with the packages Spectacles itself would name.
set -e
. /etc/os-release
case "$ID" in
  debian|ubuntu)
    export DEBIAN_FRONTEND=noninteractive; apt-get update -qq
    get="apt-get install -y -qq --no-install-recommends"
    tools="python3 ca-certificates xvfb xdotool openbox wmctrl ffmpeg x11-xserver-utils x11-utils fonts-dejavu-core
           sway xwayland xdg-desktop-portal pipewire pipewire-bin gstreamer1.0-tools dbus dbus-daemon" ;;
  fedora)
    get="dnf install -y -q --setopt=install_weak_deps=False"
    tools="python3 xorg-x11-server-Xvfb xdotool openbox wmctrl ffmpeg-free xsetroot xprop dejavu-sans-fonts
           sway xorg-x11-server-Xwayland xdg-desktop-portal pipewire pipewire-utils dbus-daemon" ;;
  rocky)
    dnf install -y -q epel-release dnf-plugins-core; dnf config-manager --set-enabled crb
    get="dnf install -y -q --setopt=install_weak_deps=False"
    tools="python3 xorg-x11-server-Xvfb xdotool openbox wmctrl xorg-x11-server-utils xorg-x11-utils dejavu-sans-fonts" ;;
  arch)
    pacman -Syu --noconfirm --noprogressbar >/dev/null
    get="pacman -S --noconfirm --needed --noprogressbar"
    tools="python xorg-server-xvfb xdotool openbox wmctrl ffmpeg xorg-xsetroot xorg-xprop ttf-dejavu
           sway xorg-xwayland xdg-desktop-portal pipewire dbus" ;;
  opensuse*)
    get="zypper -n -q install --no-recommends"
    tools="python3 xorg-x11-server-Xvfb xdotool openbox wmctrl ffmpeg xsetroot xprop dejavu-fonts
           sway xwayland xdg-desktop-portal pipewire pipewire-tools dbus-1-daemon" ;;
  alpine)
    get="apk add -q"
    tools="python3 xvfb xvfb-run xdotool openbox ffmpeg xsetroot xprop font-dejavu
           sway xwayland xdg-desktop-portal pipewire pipewire-tools dbus" ;;
esac
# A mirror can be in the middle of an update.
for wait in 20 40 60 0; do
  $get $tools >/dev/null && break
  [ $wait = 0 ] && exit 1
  sleep $wait
done
for part in x11 xrandr cairo pulse portal; do
  names=$(cd "$(dirname "$0")/../scripts" && python3 -c "
from watcher import packages
print(packages.FAMILIES[packages.family()][1]['$part'])")
  echo "$part: $names"
  $get $names >/dev/null
done

# As a normal user from here on, which is what desktops expect.
echo "tester:x:1000:1000::/tmp/tester:/bin/sh" >> /etc/passwd
mkdir -p /tmp/tester /tmp/.X11-unix; chown 1000:1000 /tmp/tester; chmod 1777 /tmp/.X11-unix
exec env HOME=/tmp/tester python3 -c '
import os, sys
os.setgroups([]); os.setgid(1000); os.setuid(1000)
failed = 0
for name in sys.argv[1:]:
    print("==", name, flush=True)
    failed |= os.system(f"python3 tests/test_{name}.py -v")
sys.exit(bool(failed))' "$@"
