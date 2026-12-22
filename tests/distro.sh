#!/bin/sh
# For the workflow: get what the tests need on this Linux, with the packages Spectacles itself would name.
set -e
. /etc/os-release
case "$ID" in
  debian|ubuntu)
    export DEBIAN_FRONTEND=noninteractive; apt-get update -qq
    get="apt-get install -y -qq --no-install-recommends"
    tools="python3 ca-certificates xvfb xdotool openbox wmctrl ffmpeg x11-xserver-utils x11-utils fonts-dejavu-core
           sway xwayland xdg-desktop-portal pipewire pipewire-bin dbus dbus-daemon" ;;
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
    tools="python3 xvfb xvfb-run xdotool openbox wmctrl ffmpeg xsetroot xprop font-dejavu
           sway xwayland xdg-desktop-portal pipewire pipewire-tools dbus" ;;
esac
$get $tools >/dev/null
for part in x11 xrandr cairo pulse portal; do
  names=$(cd "$(dirname "$0")/../scripts" && python3 -c "
from watcher import packages
print(packages.FAMILIES[packages.family()][1]['$part'])")
  echo "$part: $names"
  $get $names >/dev/null
done
