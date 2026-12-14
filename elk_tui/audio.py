"""cava subprocess: raw ASCII bars in, frames out on a reader thread. Restarts after crashes."""
import os
import subprocess
import tempfile
import threading


class Cava:
    def __init__(self, on_frame, bars=16, framerate=60, input_method=None, source=None, exe="cava"):
        self.on_frame = on_frame
        self.bars = bars
        self.framerate = framerate
        self.input_method = input_method
        self.source = source
        self.exe = exe
        self.proc = None
        self.status = "stopped"
        self._want = False  # True between start() and stop(); enables auto-restart
        self._lock = threading.Lock()

    def _config(self):
        lines = [
            "[general]",
            f"bars = {self.bars}",
            f"framerate = {self.framerate}",
            "autosens = 1",
            "sensitivity = 20",  # start low: autosens ramps up fast but comes down slowly
            "lower_cutoff_freq = 40",
            "higher_cutoff_freq = 10000",
            "",
        ]
        if self.input_method or self.source:
            lines.append("[input]")
            if self.input_method:
                lines.append(f"method = {self.input_method}")
            if self.source:
                lines.append(f"source = {self.source}")
            lines.append("")
        lines += [
            "[output]",
            "method = raw",
            "raw_target = /dev/stdout",
            "data_format = ascii",
            "ascii_max_range = 1000",
            "bar_delimiter = 59",   # ';'
            "frame_delimiter = 10",  # '\n'
            "channels = mono",
            "mono_option = average",
            "",
        ]
        return "\n".join(lines)

    def start(self):
        with self._lock:
            self._want = True
            self._start_locked()

    def _start_locked(self):
        if self.proc:
            return
        fd, cfg = tempfile.mkstemp(prefix="elk_cava_", suffix=".conf")
        with os.fdopen(fd, "w") as f:
            f.write(self._config())
        try:
            proc = subprocess.Popen(
                [self.exe, "-p", cfg],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1,
            )
        except FileNotFoundError:
            self.status = "cava not found: install it (apt/pacman/dnf/brew install cava)"
            _unlink(cfg)
            return
        except OSError as e:
            self.status = f"cannot run cava ({self.exe}): {e.strerror or e}"
            _unlink(cfg)
            return
        self.proc = proc
        self.status = "starting cava..."
        threading.Thread(target=self._reader, args=(proc, cfg), daemon=True).start()

    def stop(self):
        with self._lock:
            self._want = False
            proc, self.proc = self.proc, None
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.status = "stopped"

    def _restart(self):
        with self._lock:
            if self._want and not self.proc:
                self._start_locked()

    def _reader(self, proc, cfg):
        got_frames = False
        try:
            for line in proc.stdout:
                try:
                    vals = [int(p) / 1000 for p in line.strip().rstrip(";").split(";") if p]
                except ValueError:
                    continue
                if not vals or proc is not self.proc:
                    continue
                if not got_frames:
                    got_frames = True
                    _unlink(cfg)  # cava has read it by now
                    self.status = "listening"
                try:
                    self.on_frame(vals)
                except Exception as e:  # never let one bad frame kill the stream
                    self.status = f"audio engine error: {type(e).__name__}: {e}"
        finally:
            proc.wait()
            _unlink(cfg)
        with self._lock:
            if proc is not self.proc:
                return  # stopped on purpose
            self.proc = None
            restart = self._want and got_frames  # it had worked, so retry
        err = proc.stderr.read().strip().splitlines()
        why = err[-1] if err else f"code {proc.returncode}"
        if restart:
            self.status = f"cava exited ({why}); restarting..."
            t = threading.Timer(2.0, self._restart)
            t.daemon = True
            t.start()
        else:
            self.status = f"cava exited: {why}"


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass
