import os, subprocess
if "Arch" in open("/etc/os-release").read():
    os.system("python3 tests/test_video.py VideoDesktop.test_strip_and_folding_tab 2>&1 | tail -5; pacman -Q xorg-server-xvfb xdotool libx11; uniq -c -f1 /tmp/tester/fold | tail -60")
else:
    os.makedirs("/tmp/tester/run", mode=0o700)
    open("/tmp/tester/a.sh", "w").write(r'''
pipewire >/tmp/tester/pw.log 2>&1 & sleep 1
try() {  # name, producer, consumer
  echo "#### $1"
  sh -c "exec gst-launch-1.0 -q videotestsrc is-live=true ! $2 ! pipewiresink mode=provide $4 stream-properties=props,node.name=src,media.class=Video/Source" >/tmp/tester/p.log 2>&1 & P=$!; sleep 1.5
  ID=$(pw-dump | python3 -c "import json,sys;[print(t['id']) for t in json.load(sys.stdin) if ((t.get('info')or{}).get('props')or{}).get('node.name')=='src']")
  GST_DEBUG=pipewire*:5 timeout 5 gst-launch-1.0 pipewiresrc path=$ID $3 num-buffers=3 ! fakesink silent=false -v >/tmp/tester/c.log 2>&1 & C=$!; sleep 1.5
  pw-link -o; pw-link -i; pw-link $(pw-link -o | head -1) $(pw-link -i | head -1); echo link $?
  sleep 1; pw-dump | python3 -c "import json,sys;[print(t['type'][-5:],t['info'].get('state'),t['info'].get('error'),t['info'].get('format')) for t in json.load(sys.stdin) if t['type'][-4:]in('Node','Link')]"
  wait $C; grep -c 'chain' /tmp/tester/c.log; tail -12 /tmp/tester/c.log | cut -c1-260; echo -- producer; tail -4 /tmp/tester/p.log | cut -c1-300; kill $P; wait $P; }
C='video/x-raw,format=BGRx,width=1280,height=800,framerate=10/1'
try plain "$C" "always-copy=true do-timestamp=true"
try nocopy "$C" ""
try conv "$C ! videoconvert ! $C" "always-copy=true"
try i420 "video/x-raw,format=I420,width=320,height=240,framerate=10/1" ""
tail -20 /tmp/tester/pw.log | cut -c1-250
''')
    os.system("XDG_RUNTIME_DIR=/tmp/tester/run timeout 90 dbus-run-session -- sh /tmp/tester/a.sh 2>&1")
