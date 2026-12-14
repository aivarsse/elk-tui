"""ELK-BLEDOM protocol (9-byte packets) and the Bluetooth LE link (bleak, imported lazily)."""
import asyncio
import threading

from .color import clamp


CHAR_UUID = "0000fff3-0000-1000-8000-00805f9b34fb"

BUILTIN_EFFECTS = [
    (0x87, "Jump: red/green/blue"),
    (0x88, "Jump: 7 colors"),
    (0x89, "Crossfade: red/green/blue"),
    (0x8A, "Crossfade: 7 colors"),
    (0x8B, "Crossfade: red"),
    (0x8C, "Crossfade: green"),
    (0x8D, "Crossfade: blue"),
    (0x8E, "Crossfade: yellow"),
    (0x8F, "Crossfade: cyan"),
    (0x90, "Crossfade: magenta"),
    (0x91, "Crossfade: white"),
    (0x92, "Crossfade: red/green"),
    (0x93, "Crossfade: red/blue"),
    (0x94, "Crossfade: green/blue"),
    (0x95, "Blink: 7 colors"),
    (0x96, "Blink: red"),
    (0x97, "Blink: green"),
    (0x98, "Blink: blue"),
    (0x99, "Blink: yellow"),
    (0x9A, "Blink: cyan"),
    (0x9B, "Blink: magenta"),
    (0x9C, "Blink: white"),
]


class Proto:
    def __init__(self, variant):
        self.variant = variant

    def _pkt(self, *body):
        return bytes([0x7E, self.variant, *(int(clamp(b, 0, 255)) for b in body), 0xEF])

    def power(self, on):
        return self._pkt(0x04, 0xF0 if on else 0x00, 0x00, 0x01 if on else 0x00, 0xFF, 0x00)

    def color(self, r, g, b):
        return self._pkt(0x05, 0x03, r, g, b, 0x00)

    def brightness(self, pct):
        return self._pkt(0x01, pct, 0x00, 0x00, 0x00, 0x00)

    def effect(self, code):
        return self._pkt(0x03, code, 0x03, 0x00, 0x00, 0x00)

    def speed(self, pct):
        return self._pkt(0x02, pct, 0x00, 0x00, 0x00, 0x00)


class _Stopping(Exception):
    """Raised inside the BLE loop when the app is quitting."""


class Link:
    MIN_GAP = 0.02  # s between two writes by default, so the controller is never flooded

    def __init__(self, address=None, name_prefix="ELK-BLE", demo=False):
        self.address = address
        self.name_prefix = name_prefix
        self.demo = demo
        self.status = "starting..."
        self.last_tx = ""
        self.on_connect = None  # callback(address), called from the BLE thread
        self.enabled = True     # False: stay disconnected (e.g. only the keyboard is used)
        self.min_gap = self.MIN_GAP  # s between writes (setting "ble_gap")
        self._pending = {}
        self._lock = threading.Lock()
        self._loop = asyncio.new_event_loop()
        self._wake = None
        self._stopped = None
        self._stop = False
        self._force_reconnect = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def send(self, kind, payload):
        with self._lock:
            self._pending.pop(kind, None)
            self._pending[kind] = payload
        self._poke()

    def reconnect(self):
        self._force_reconnect = True
        self._poke()

    def set_enabled(self, on):
        self.enabled = bool(on)
        self._force_reconnect = not self.enabled
        self._poke()

    def close(self):
        self._stop = True
        self._call(lambda: self._stopped.set())
        self._poke()
        self._thread.join(timeout=3)

    def _call(self, fn):
        if self._wake is not None:
            try:
                self._loop.call_soon_threadsafe(fn)
            except RuntimeError:
                pass  # loop already closed

    def _poke(self):
        self._call(lambda: self._wake.set())

    def _take(self):
        with self._lock:
            items = list(self._pending.items())
            self._pending.clear()
        return items

    def _take_one(self):
        """The longest-waiting command kind with its newest payload, or None."""
        with self._lock:
            if not self._pending:
                return None
            kind = next(iter(self._pending))
            return kind, self._pending.pop(kind)

    def _requeue(self, items):
        """Put back unsent commands, unless a newer one of the same kind is waiting."""
        with self._lock:
            merged = {k: p for k, p in items if k not in self._pending}
            merged.update(self._pending)
            self._pending = merged

    async def _guard(self, coro):
        """Await coro, but abandon it immediately if the app is quitting."""
        task = asyncio.ensure_future(coro)
        stop = asyncio.ensure_future(self._stopped.wait())
        try:
            await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stop.cancel()
        if not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
            raise _Stopping
        return task.result()

    def _run(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._main())

    async def _wait(self, timeout):
        try:
            await asyncio.wait_for(self._wake.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    async def _main(self):
        self._wake = asyncio.Event()
        self._stopped = asyncio.Event()
        if self._stop:
            return

        if self.demo:
            self.status = "demo mode (no Bluetooth)"
            while not self._stop:
                for _, payload in self._take():
                    self.last_tx = payload.hex(" ")
                await self._wait(1)
            return

        try:
            from bleak import BleakClient, BleakScanner
        except ImportError:
            self.status = "bleak is not installed: pip install bleak"
            return

        def match(dev, adv):
            return (dev.name or adv.local_name or "").startswith(self.name_prefix)

        while not self._stop:
            if not self.enabled:
                self.status = "Bluetooth output off"
                await self._wait(1)
                continue
            self._force_reconnect = False
            client = None
            try:
                dev = None
                if self.address:  # saved/explicit address first: no full scan needed
                    self.status = f"looking for {self.address}..."
                    dev = await self._guard(BleakScanner.find_device_by_address(self.address, timeout=6))
                if dev is None:
                    self.status = "scanning..."
                    dev = await self._guard(BleakScanner.find_device_by_filter(match, timeout=10))
                if dev is None:
                    self.status = "device not found, retrying (disconnect phone app / OS connection)"
                    await self._wait(3)
                    continue

                label = f"{dev.name or '?'} [{dev.address}]"
                self.status = f"connecting to {label}..."
                client = BleakClient(dev, timeout=15)
                await self._guard(client.connect())
                self.status = f"connected: {label}"
                if self.on_connect:
                    self.on_connect(dev.address)
                last_write = 0.0
                while client.is_connected and not self._stop and not self._force_reconnect:
                    if not self._pending:
                        await self._wait(1)
                        continue
                    gap = self.min_gap - (self._loop.time() - last_write)
                    if gap > 0:
                        # Only when writes would come too close. Commands that arrive
                        # meanwhile replace older ones of their kind, so the write
                        # below always sends the newest color, not a stale one.
                        await asyncio.sleep(gap)
                    item = self._take_one()
                    if item is None:
                        continue
                    try:
                        await client.write_gatt_char(CHAR_UUID, item[1], response=False)
                    except Exception:
                        self._requeue([item])  # resend after reconnecting
                        raise
                    last_write = self._loop.time()
                    self.last_tx = item[1].hex(" ")
                if not self._stop:
                    self.status = "disconnected, reconnecting..."
            except _Stopping:
                break
            except Exception as e:  # keep the UI alive whatever bleak throws
                self.status = f"error: {type(e).__name__}: {e}"[:200]
                await self._wait(3)
            finally:
                if client is not None:  # always release the device
                    try:
                        await asyncio.wait_for(client.disconnect(), 3)
                    except Exception:
                        pass
