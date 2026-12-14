"""KDE / GNOME Wayland capture via the xdg-desktop-portal ScreenCast API and PipeWire."""
import os
import random
import shutil
import subprocess
import threading
import time

from .base import ScreenError


class PortalGrabber:
    """KDE / GNOME (any Wayland desktop with xdg-desktop-portal) via the
    ScreenCast portal and PipeWire. The desktop shows its screen-sharing
    dialog once; the choice is kept with a restore token, so later starts
    don't ask again. GStreamer receives the stream and scales it down to
    the analysis grid, so only a few kB per frame reach Python."""
    name = "portal"
    count = 1
    picks_own_monitor = True
    # pipewiresrc settings, leanest first. By default pipewiresrc negotiates 8+
    # full-resolution buffers and copies every frame: ~550 MB and ~16 % CPU at
    # 4K. Two buffers without copying: ~76 MB and ~1 % CPU. If a compositor
    # won't deliver frames that way, fall back to the heavier settings.
    PIPELINES = (
        ("lean", ["min-buffers=2", "max-buffers=2"]),
        ("copying", ["always-copy=true", "min-buffers=2", "max-buffers=3"]),
        ("default buffers", ["always-copy=true"]),
    )
    FIRST_FRAME_TIMEOUT = 5.0
    BUS = "org.freedesktop.portal.Desktop"
    PATH = "/org/freedesktop/portal/desktop"
    SC = "org.freedesktop.portal.ScreenCast"

    def __init__(self, settings, stop, set_status, gw=64):
        self.s, self._stop, self.gw = settings, stop, gw
        self.monitor = settings.monitor
        self.conn = self.proc = self.session = None
        self._frame = None
        self._ended = None
        self._cond = threading.Condition()  # signals new frames to wait_frame()
        self._seq = 0                       # frames received
        self._seen = 0                      # frames already handed out
        self.pipeline = None  # name of the PIPELINES entry in use
        try:
            import jeepney  # noqa: F401
        except ImportError:
            raise ScreenError("Wayland screen sync needs jeepney: pip install jeepney")
        self.gst = shutil.which("gst-launch-1.0")
        if not self.gst:
            raise ScreenError("Wayland screen sync needs GStreamer (gst-launch-1.0) with its PipeWire plugin")
        inspect = shutil.which("gst-inspect-1.0")
        if inspect and subprocess.run([inspect, "pipewiresrc"], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL).returncode != 0:
            raise ScreenError("GStreamer's PipeWire plugin is missing "
                              "(gstreamer1.0-pipewire / pipewire-gstreamer / gst-plugin-pipewire)")
        try:
            self._start(set_status)
        except BaseException:
            self.close()
            raise

    def _start(self, set_status):
        from jeepney import DBusAddress, MatchRule, MessageType, Properties, new_method_call
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import open_dbus_connection

        try:
            self.conn = conn = open_dbus_connection(bus="SESSION", enable_fds=True)
        except Exception as e:
            raise ScreenError(f"no D-Bus session bus: {e}")
        portal = DBusAddress(self.PATH, bus_name=self.BUS, interface=self.SC)

        def call(msg, what):
            reply = conn.send_and_get_reply(msg, timeout=10)
            if reply.header.message_type == MessageType.error:
                detail = reply.body[0] if reply.body else reply.header.fields
                raise ScreenError(f"{what}: {detail}")
            return reply.body

        try:
            version = call(Properties(portal).get("version"), "portal")[0][1]
        except ScreenError:
            raise ScreenError("the desktop's screen-sharing portal isn't available "
                              "(install xdg-desktop-portal and xdg-desktop-portal-kde)")
        try:
            cursors = call(Properties(portal).get("AvailableCursorModes"), "portal")[0][1]
        except ScreenError:
            cursors = 0
        try:
            sources = call(Properties(portal).get("AvailableSourceTypes"), "portal")[0][1]
        except ScreenError:
            sources = 1
        # 1 = monitor, 2 = window. Offering windows lets you share just the video
        # player, so panels and the desktop don't color the light.
        types = 3 if sources & 2 else 1
        sender = conn.unique_name[1:].replace(".", "_")

        def request(method, sig, make_args):
            """Call a portal method and wait for its Request.Response signal."""
            token = f"elk{random.randrange(1 << 30)}"
            path = f"{self.PATH}/request/{sender}/{token}"
            rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request",
                             member="Response", path=path)
            call(message_bus.AddMatch(rule), "D-Bus")
            with conn.filter(rule) as queue:
                call(new_method_call(portal, method, sig, make_args(token)), f"portal {method}")
                while True:
                    if self._stop.is_set():
                        raise ScreenError("stopped")
                    try:
                        msg = conn.recv_until_filtered(queue, timeout=0.5)
                        break
                    except TimeoutError:
                        continue
            code, results = msg.body
            if code == 1:
                raise ScreenError("screen sharing was cancelled; press Enter on Screen sync to ask again")
            if code != 0:
                raise ScreenError(f"the portal refused {method} (code {code})")
            return results

        res = request("CreateSession", "a{sv}", lambda t: (
            {"handle_token": ("s", t), "session_handle_token": ("s", "s" + t)},))
        self.session = res["session_handle"][1]

        def select_opts(t):
            o = {"handle_token": ("s", t), "types": ("u", types), "multiple": ("b", False)}
            if cursors & 1:
                o["cursor_mode"] = ("u", 1)  # hidden: the pointer shouldn't tint the lights
            if version >= 4:
                o["persist_mode"] = ("u", 2)  # remember until revoked
                if self.s.portal_token:
                    o["restore_token"] = ("s", self.s.portal_token)
            return (self.session, o)
        request("SelectSources", "oa{sv}", select_opts)

        set_status("waiting for the screen-sharing dialog (pick a screen)..."
                   if not self.s.portal_token else "starting screen share...")
        res = request("Start", "osa{sv}", lambda t: (self.session, "", {"handle_token": ("s", t)}))
        streams = res.get("streams", ("", []))[1]
        if not streams:
            raise ScreenError("no screen was shared")
        if "restore_token" in res:
            self.s.portal_token = res["restore_token"][1]  # single-use; saved for next start
        node, props = streams[0]
        w, h = props.get("size", ("(ii)", (1920, 1080)))[1]
        self.size = (w, h)
        self.gh = max(8, round(self.gw * h / w))

        def open_remote():
            return call(new_method_call(portal, "OpenPipeWireRemote", "oa{sv}", (self.session, {})),
                        "portal OpenPipeWireRemote")[0].to_raw_fd()

        for name, props in self.PIPELINES:
            self._spawn(open_remote(), node, props)
            if self._wait_first_frame(self.FIRST_FRAME_TIMEOUT):
                self.pipeline = name
                return
            self._kill()
        raise ScreenError("the screen share sent no picture")

    def _spawn(self, fd, node, props):
        self._frame = self._ended = None
        try:
            self.proc = subprocess.Popen(
                # Scale first, then convert: converting a 4K frame costs ~3x more CPU.
                [self.gst, "-q", "pipewiresrc", f"fd={fd}", f"path={node}", *props,
                 "!", "videoscale", "add-borders=false", "!", f"video/x-raw,width={self.gw},height={self.gh}",
                 "!", "videoconvert", "!", "video/x-raw,format=RGB", "!", "fdsink", "fd=1"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(fd,))
        finally:
            os.close(fd)
        threading.Thread(target=self._reader, args=(self.proc, self.gw * self.gh * 3), daemon=True).start()

    def _wait_first_frame(self, timeout):
        end = time.monotonic() + timeout
        while self._frame is None and self._ended is None and time.monotonic() < end:
            if self._stop.is_set():
                raise ScreenError("stopped")
            time.sleep(0.05)
        return self._frame is not None

    def _kill(self):
        proc, self.proc = self.proc, None
        if proc:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass

    def _reader(self, proc, n):
        while True:
            data = proc.stdout.read(n)
            if len(data) < n:
                break
            if proc is self.proc:
                with self._cond:
                    self._frame = data
                    self._seq += 1
                    self._cond.notify_all()
        proc.wait()
        if proc is not self.proc:
            return  # an abandoned attempt
        with self._cond:
            self._cond.notify_all()  # wake the capture loop so it sees the end
        err = proc.stderr.read().decode(errors="replace").strip().splitlines()
        line = next((ln for ln in err if ln.startswith("ERROR")), err[0] if err else f"exit code {proc.returncode}")
        self._ended = line.rsplit("error: ", 1)[-1]  # "...: stream error: target not found" -> "target not found"

    def wait_frame(self, timeout):
        """Block until a new frame arrives (or `timeout`). KWin only sends frames
        when the screen changes, so this keeps a still picture almost free."""
        with self._cond:
            got = self._cond.wait_for(lambda: self._seq != self._seen or self._ended is not None, timeout)
            self._seen = self._seq
            return got

    def grid(self, gw):
        if self._ended is not None:
            raise ScreenError(f"screen sharing ended ({self._ended[:60]}); press Enter on Screen sync to restart")
        data, gw, gh = self._frame, self.gw, self.gh
        rows = [[tuple(data[o:o + 3]) for o in range(j * gw * 3, (j + 1) * gw * 3, 3)] for j in range(gh)]
        return self.size[0], self.size[1], rows

    def close(self):
        self._kill()
        if self.conn:
            if self.session:
                try:
                    from jeepney import DBusAddress, new_method_call
                    addr = DBusAddress(self.session, bus_name=self.BUS, interface="org.freedesktop.portal.Session")
                    self.conn.send_and_get_reply(new_method_call(addr, "Close"), timeout=2)
                except Exception:
                    pass
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
