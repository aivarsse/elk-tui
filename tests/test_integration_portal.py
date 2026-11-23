"""KDE/GNOME Wayland capture through a fake xdg-desktop-portal and a real
PipeWire stream: private D-Bus, PipeWire, WirePlumber and a letterboxed
green test "screen". Needs dbus-daemon, pipewire, wireplumber, pw-cli,
GStreamer with pipewiresrc, and jeepney."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest
from helpers import FAKES, require_tools, wait_for

from elk_tui.color import rgb_hsv
from elk_tui.screen import ScreenSource

pytestmark = pytest.mark.integration


def gst_count():
    return len(subprocess.run(["pgrep", "-f", "pipewiresrc"], capture_output=True, text=True).stdout.split())


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    require_tools("dbus-daemon", "pipewire", "wireplumber", "pw-cli", "gst-launch-1.0")
    pytest.importorskip("jeepney")
    if subprocess.run(["gst-inspect-1.0", "pipewiresrc"], capture_output=True).returncode:
        pytest.skip("needs GStreamer's PipeWire plugin")
    rt = tmp_path_factory.mktemp("xdg")
    os.chmod(rt, 0o700)
    keys = ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP")
    saved = {k: os.environ.get(k) for k in keys}
    procs = []
    dbus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    procs.append(dbus)
    os.environ.update(DBUS_SESSION_BUS_ADDRESS=dbus.stdout.readline().strip(), XDG_RUNTIME_DIR=str(rt),
                      WAYLAND_DISPLAY="wayland-test", XDG_CURRENT_DESKTOP="KDE")
    for cmd in (["pipewire"], ["wireplumber"]):
        procs.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(1.5)
    yield {"rt": rt, "log": str(rt / "portal.log")}
    for p in reversed(procs):
        p.kill()
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def start_screen(letterbox):
    """A 1280x720 green PipeWire video source, like a shared monitor. The
    letterboxed version (videobox) only ever delivers its first frame, so use
    it for picture checks and the plain one for anything about frame rates."""
    if letterbox:
        caps = ["video/x-raw,format=BGRx,width=1280,height=540,framerate=20/1",
                "!", "videobox", "top=-90", "bottom=-90", "fill=black",
                "!", "video/x-raw,format=BGRx,width=1280,height=720"]
    else:
        caps = ["video/x-raw,format=BGRx,width=1280,height=720,framerate=20/1"]
    gst = subprocess.Popen(
        ["gst-launch-1.0", "-q", "videotestsrc", "pattern=solid-color", "foreground-color=0xff20a040", "is-live=true",
         "!", *caps, "!", "pipewiresink", "mode=provide",
         "stream-properties=p,media.class=Video/Source,node.name=fakescreen"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    node = None
    for _ in range(50):
        out = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True).stdout
        cur = None
        for line in out.splitlines():
            if line.startswith("\tid "):
                cur = line.split()[1].rstrip(",")
            if 'node.name = "fakescreen"' in line:
                node = cur
        if node:
            break
        time.sleep(0.1)
    assert node, "test video source did not appear in PipeWire"
    return gst, node


@pytest.fixture
def screen_node(session):
    """Letterboxed green screen (delivers one frame)."""
    gst, node = start_screen(letterbox=True)
    yield gst, node
    gst.kill()


@pytest.fixture
def live_node(session):
    """Plain green screen streaming at 20 frames/s."""
    gst, node = start_screen(letterbox=False)
    yield gst, node
    gst.kill()


@pytest.fixture
def portal(session):
    procs = []

    def start(mode="ok", node="0", script=None):
        open(session["log"], "w").close()
        env = dict(os.environ, FAKE_PORTAL_MODE=mode, FAKE_NODE=str(node), FAKE_PORTAL_LOG=session["log"])
        procs.append(subprocess.Popen([sys.executable, script or os.path.join(FAKES, "fake_portal.py")], env=env,
                                      stderr=subprocess.DEVNULL))
        time.sleep(0.8)
        return lambda: [json.loads(l) for l in open(session["log"])]
    yield start
    for p in procs:
        p.kill()


@pytest.fixture
def screen(settings):
    settings.smoothing = 0
    src = ScreenSource(settings)
    yield src
    src.deactivate()


def test_capture_colour_letterbox_and_token(screen_node, portal, screen, settings):
    log = portal(node=screen_node[1])
    screen.activate(time.monotonic())
    assert wait_for(lambda: screen.target is not None, 10), screen.status
    time.sleep(1.5)
    assert screen.backend == "portal" and 125 < rgb_hsv(screen.tick(time.monotonic()))[0] * 360 < 150
    assert screen.crop[0] >= 4 and screen.crop[1] >= 4
    assert settings.portal_token == "tok-1"
    select = [e for e in log() if e["member"] == "SelectSources"][-1]["body"]
    assert "restore_token" not in select and "'cursor_mode': ('u', 1)" in select
    assert "'types': ('u', 3)" in select          # screens and windows are offered
    assert gst_count() == 1
    screen.deactivate()
    assert any(e["member"] == "Close" for e in log()) and wait_for(lambda: gst_count() == 0, 3)

    screen.activate(time.monotonic())           # second start: no dialog
    assert wait_for(lambda: screen.target is not None, 10)
    select = [e for e in log() if e["member"] == "SelectSources"][-1]["body"]
    assert "'restore_token': ('s', 'tok-1')" in select and settings.portal_token == "tok-2"


def test_stream_ending_is_reported(screen_node, portal, screen):
    portal(node=screen_node[1])
    screen.activate(time.monotonic())
    assert wait_for(lambda: screen.target is not None, 10)
    screen_node[0].send_signal(signal.SIGTERM)          # "stop sharing" from the desktop
    assert wait_for(lambda: "ended" in screen.status, 10), screen.status
    assert wait_for(lambda: gst_count() == 0, 3)


def test_cancelled_dialog(screen_node, portal, screen):
    portal(mode="cancel", node=screen_node[1])
    screen.activate(time.monotonic())
    assert wait_for(lambda: "cancelled" in screen.status, 10), screen.status
    assert gst_count() == 0


def test_missing_portal_service(session, screen):
    screen.activate(time.monotonic())
    assert wait_for(lambda: "portal isn't available" in screen.status, 15), screen.status


def test_quitting_with_the_dialog_open(session, portal, screen, tmp_path):
    never_answers = tmp_path / "silent_portal.py"
    never_answers.write_text(
        "from jeepney.bus_messages import message_bus\n"
        "from jeepney.io.blocking import open_dbus_connection\n"
        "from jeepney import new_method_return, MessageType, HeaderFields\n"
        "c = open_dbus_connection(bus='SESSION')\n"
        "c.send_and_get_reply(message_bus.RequestName('org.freedesktop.portal.Desktop'))\n"
        "while True:\n"
        "    m = c.receive()\n"
        "    if m.header.message_type != MessageType.method_call: continue\n"
        "    if m.header.fields[HeaderFields.member] == 'Get': c.send(new_method_return(m, 'v', (('u', 4),)))\n"
        "    else: c.send(new_method_return(m, 'o', ('/x',)))\n")
    portal(script=str(never_answers))
    screen.activate(time.monotonic())
    time.sleep(1.5)
    t = time.monotonic()
    screen.deactivate()
    assert time.monotonic() - t < 1.5


def gst_pss_mb():
    """Proportional memory (MB) of the running pipewiresrc process."""
    pid = subprocess.run(["pgrep", "-f", "pipewiresrc"], capture_output=True, text=True).stdout.split()[0]
    for line in open(f"/proc/{pid}/smaps_rollup"):
        if line.startswith("Pss:"):
            return int(line.split()[1]) / 1024


def test_lean_buffers_are_used(live_node, portal, screen):
    portal(node=live_node[1])
    screen.activate(time.monotonic())
    assert wait_for(lambda: "fps" in screen.status, 10), screen.status
    time.sleep(1.5)
    assert screen.status.endswith(", lean"), screen.status
    assert screen.fps >= 15       # one analysis per new frame: keeps up with the 20 frames/s source
    assert gst_pss_mb() < 40      # 720p test screen: ~10-15 MB lean vs ~50+ MB with default buffers


def test_falls_back_when_the_first_settings_fail(screen_node, portal, screen, monkeypatch):
    from elk_tui.screen.portal import PortalGrabber
    monkeypatch.setattr(PortalGrabber, "PIPELINES", (
        ("fails", ["path=999999"]),                          # stream can't be set up, like a format mismatch
        ("lean", ["min-buffers=2", "max-buffers=2"])))
    monkeypatch.setattr(PortalGrabber, "FIRST_FRAME_TIMEOUT", 2.0)
    portal(node=screen_node[1])
    screen.activate(time.monotonic())
    assert wait_for(lambda: "fps" in screen.status, 15), screen.status
    assert screen.status.endswith(", lean") and gst_count() == 1


def test_dark_scene_is_not_reported_as_a_capture_problem(screen_node, portal, screen):
    screen.process_frame = lambda rows, now: 0.0   # every frame now looks black
    portal(node=screen_node[1])
    screen.activate(time.monotonic())        # every frame now looks black, like long end credits
    assert wait_for(lambda: "fps" in screen.status, 10), screen.status
    time.sleep(6)
    assert "black" not in screen.status, screen.status


def test_frames_are_analysed_as_they_arrive(live_node, portal, screen):
    """Event-driven capture: each new frame is analysed right away, none are skipped."""
    from elk_tui.screen import capture
    import elk_tui.screen.source as source
    grabbers = []
    orig = capture.make_grabber
    source.make_grabber = lambda *a, **k: grabbers.append(orig(*a, **k)) or grabbers[-1]
    try:
        portal(node=live_node[1])
        screen.activate(time.monotonic())
        assert wait_for(lambda: grabbers and grabbers[0]._seq > 5, 10), screen.status
        g = grabbers[0]
        seq0, t0 = g._seq, time.monotonic()
        time.sleep(3)
        arriving = (g._seq - seq0) / (time.monotonic() - t0)
        assert arriving > 15 and abs(screen.fps - arriving) < 3, (arriving, screen.fps)
    finally:
        source.make_grabber = orig
