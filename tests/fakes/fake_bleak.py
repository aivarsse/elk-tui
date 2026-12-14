"""Fake bleak for tests: scriptable scan/connect/write failures and latency (installed as sys.modules["bleak"])."""
import asyncio
import time


class Cfg:
    @classmethod
    def reset(c):
        c.scan_fail = 0
        c.scan_delay = 0.02
        c.connect_fail = 0
        c.write_delay = 0.0
        c.write_fail_next = 0
        c.drop_after = None
        c.writes = []
        c.connects = 0
        c.disconnects = 0
        c.known_address = None


Cfg.reset()


class _Dev:
    name = "ELK-BLEDOM"
    address = "BE:00:00:00:00:01"


class _Adv:
    local_name = "ELK-BLEDOM"


class BleakScanner:
    @staticmethod
    async def find_device_by_filter(f, timeout=10):
        await asyncio.sleep(Cfg.scan_delay)
        if Cfg.scan_fail > 0:
            Cfg.scan_fail -= 1
            return None
        d = _Dev()
        return d if f(d, _Adv()) else None

    @staticmethod
    async def find_device_by_address(a, timeout=10):
        await asyncio.sleep(Cfg.scan_delay)
        if Cfg.known_address and a != Cfg.known_address:
            return None
        return _Dev()


class BleakClient:
    def __init__(self, dev, timeout=15, **kw):
        self._c = False
        self._n = 0

    async def connect(self, **kw):
        await asyncio.sleep(0.02)
        if Cfg.connect_fail > 0:
            Cfg.connect_fail -= 1
            raise OSError("fake connect failure")
        self._c = True
        Cfg.connects += 1
        return True

    async def disconnect(self):
        if self._c:
            Cfg.disconnects += 1
        self._c = False
        return True

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *a):
        await self.disconnect()

    @property
    def is_connected(self):
        return self._c

    async def write_gatt_char(self, uuid, data, response=False):
        if not self._c:
            raise OSError("fake: not connected")
        await asyncio.sleep(Cfg.write_delay)
        if Cfg.write_fail_next > 0:
            Cfg.write_fail_next -= 1
            raise OSError("fake write failure")
        Cfg.writes.append((time.monotonic(), bytes(data)))
        self._n += 1
        if Cfg.drop_after and self._n >= Cfg.drop_after:
            self._c = False
