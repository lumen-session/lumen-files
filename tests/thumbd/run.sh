#!/bin/bash
# lumen-thumbd on a session bus of its own: what it supports, a picture's thumbnail (made, stamped for its file and
# found by lumen-files' reader), a file nobody can thumbnail (an Error, not a hang) and a second service refused.
#
#   tests/thumbd/run.sh PREFIX
set -u
PREFIX=${1:-/usr/local}
if [ -z "${THUMBD_BUS:-}" ]; then THUMBD_BUS=1 exec dbus-run-session -- "$0" "$@"; fi
WORK=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null; wait 2>/dev/null; rm -rf "$WORK"' EXIT
export HOME=$WORK/home XDG_CACHE_HOME=$WORK/cache PATH=$PREFIX/bin:$PATH PYTHONPATH=$PREFIX/share/lumen-wm
mkdir -p "$HOME"
n=0 fails=0
ok() { n=$((n + 1)); if [ "$1" = 0 ]; then echo "ok $n - $2"; else fails=$((fails + 1)); echo "not ok $n - $2"; fi; }
convert -size 600x400 xc:'#336699' "$WORK/pic.png"
echo hola >"$WORK/a.xyz"
# thumbnailers of our own, that try what a hostile file could make a real one do; each makes its picture only when
# it is held back
mkdir -p "$HOME/.local/share/thumbnailers"
probe() {   # NAME TEST: a thumbnailer for application/x-NAME
    printf '[Thumbnailer Entry]\nExec=sh -c '\''%s && cp "$1" "$2"'\'' sh %%i %%o\nMimeType=application/x-%s;\n' \
        "$2" "$1" >"$HOME/.local/share/thumbnailers/$1.thumbnailer"
}
SANDBOX=; bwrap --ro-bind / / --unshare-net true 2>/dev/null && SANDBOX=1
probe memory '[ "$(ulimit -v)" != unlimited ] && [ "$(ulimit -t)" != unlimited ]'
probe net "[ \"\$(readlink /proc/self/ns/net)\" != \"$(readlink /proc/self/ns/net)\" ]"
probe write "{ echo x >\"$WORK/home/written\" || true; }"
lumen-thumbd 2>"$WORK/err" &
sleep 1
python3 -I - "$WORK" "$PREFIX" <<'P'
import os, sys, time
sys.path.insert(0, sys.argv[2] + "/share/lumen-wm")
import gi
from gi.repository import Gio, GLib
work = sys.argv[1]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
N = "org.freedesktop.thumbnails.Thumbnailer1"
P = "/org/freedesktop/thumbnails/Thumbnailer1"
seen = []
bus.signal_subscribe(N, N, None, P, None, 0, lambda c, s, p, i, n, v: seen.append((n, v.unpack())))
def call(m, args, t):
    return bus.call_sync(N, P, N, m, args, GLib.VariantType(t), 0, 5000, None).unpack()
res = []
schemes, mimes = call("GetSupported", None, "(asas)")
res.append(("supports file: and image/png, as a pair", ("file", "image/png") in zip(schemes, mimes)))
res.append(("a scheme for each type", len(schemes) == len(mimes) > 1))
u1 = Gio.File.new_for_path(work + "/pic.png").get_uri()
u2 = Gio.File.new_for_path(work + "/a.xyz").get_uri()
h = call("Queue", GLib.Variant("(asasssu)", ([u1, u2], ["image/png", "application/x-xyz"], "large", "default", 0)), "(u)")[0]
for _ in range(100):
    if any(n == "Finished" for n, _v in seen):
        break
    GLib.MainContext.default().iteration(False); time.sleep(0.05)
names = [n for n, _v in seen]
res.append(("Started, Ready, Error and Finished come, in order", names == ["Started", "Ready", "Error", "Finished"]))
import lumen_files_thumbs as t
png = t._text(t.cache_dir() + "/" + __import__("hashlib").md5(u1.encode()).hexdigest() + ".png")
res.append(("the thumbnail is in the cache, stamped with its URI", bool(png) and png.get("Thumb::URI") == u1))
res.append(("and with the file's time", bool(png) and png.get("Thumb::MTime") == str(int(os.stat(work + "/pic.png").st_mtime))))
for i, (text, good) in enumerate(res):
    print("%s %s" % ("ok" if good else "not ok", text))
sys.exit(0 if all(g for _t, g in res) else 1)
P
rc=$?; ok $rc "the service answers and makes thumbnails"

# thumbs NAME: ask for the thumbnail of a file of type application/x-NAME; true if it was made
thumbs() {
    cp "$WORK/pic.png" "$WORK/probe.$1"
    gdbus call --session --dest org.freedesktop.thumbnails.Thumbnailer1 \
        --object-path /org/freedesktop/thumbnails/Thumbnailer1 --method org.freedesktop.thumbnails.Thumbnailer1.Queue \
        "['file://$WORK/probe.$1']" "['application/x-$1']" large default 0 >/dev/null
    local out=$XDG_CACHE_HOME/thumbnails/large/$(printf %s "file://$WORK/probe.$1" | md5sum | cut -d' ' -f1).png
    for _i in $(seq 50); do [ -s "$out" ] && return 0; sleep 0.1; done
    return 1
}
thumbs memory; ok $? "a thumbnailer has its memory and time limited"
if [ -n "$SANDBOX" ]; then
    thumbs net; ok $? "and no network"
    thumbs write; rc=$?; [ $rc = 0 ] && [ ! -e "$WORK/home/written" ]; ok $? "and writes nothing but its picture"
else
    echo "# skipped: no usable bwrap, no sandbox to check"
fi
[ -z "$(find "$XDG_CACHE_HOME/thumbnails" -mindepth 2 ! -name '*.png')" ]; ok $? "nothing is left beside the pictures"
lumen-thumbd 2>"$WORK/err2"; [ $? = 1 ]; ok $? "a second service is refused"
! grep -E -A12 "Traceback" "$WORK/err"; ok $? "with nothing to complain about"
echo "1..$n"
[ "$fails" = 0 ]
