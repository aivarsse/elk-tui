"""NightLight against a fake KWin on a private D-Bus session bus."""
import os
import subprocess
import sys
import time

import pytest
from helpers import FAKES, require_tools, wait_for

from elk_tui.nightlight import NEUTRAL_K, NightLight

pytestmark = pytest.mark.integration


@pytest.fixture
def bus(tmp_path):
    require_tools("dbus-daemon")
    pytest.importorskip("jeepney")
    daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    saved = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = daemon.stdout.readline().strip()
    temp_file = tmp_path / "temp"
    procs = []

    def kwin(style, temp=4200, on=True):
        temp_file.write_text(f"{temp} {'on' if on else 'off'}")
        procs.append(subprocess.Popen([sys.executable, os.path.join(FAKES, "fake_kwin_nightlight.py")],
                                      env=dict(os.environ, FAKE_KWIN_STYLE=style, FAKE_KWIN_TEMP_FILE=str(temp_file)),
                                      stderr=subprocess.DEVNULL))
        time.sleep(0.6)
        return lambda temp, on=True: temp_file.write_text(f"{temp} {'on' if on else 'off'}")
    yield kwin
    for p in procs:
        p.kill()
    daemon.kill()
    if saved is None:
        os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
    else:
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = saved


@pytest.mark.parametrize("style", ["plasma6", "plasma5"])
def test_follows_kwin(bus, style):
    set_temp = bus(style, 4200)
    night = NightLight(interval=0.2)
    night.start()
    try:
        assert wait_for(lambda: night.kelvin == 4200, 5), night.status
        set_temp(3300)                                     # evening transition
        assert wait_for(lambda: night.kelvin == 3300, 3)
        set_temp(3300, on=False)                           # switched off in KDE settings
        assert wait_for(lambda: night.kelvin == NEUTRAL_K, 3)
    finally:
        night.stop()
    assert night.kelvin is None and night.status == "off"


def test_no_kwin_reports_not_found(bus):
    night = NightLight(interval=0.2)
    night.start()
    try:
        assert wait_for(lambda: "not found" in night.status, 5), night.status
        assert night.kelvin is None
    finally:
        night.stop()
