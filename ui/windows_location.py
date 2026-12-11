"""
The computer's own position from the Windows Location Service
(Windows.Devices.Geolocation via pywinrt).

Windows picks the source itself and reports it honestly:
  SATELLITE  - a real GNSS/GPS receiver in the laptop (rare)
  WI_FI      - looked up from nearby Wi-Fi networks (typ. 20-150 m in towns)
  CELLULAR   - from mobile-network cells
  IP_ADDRESS - from the internet connection (often kilometres off)
We pass source and accuracy through to the UI so a coarse fix is never shown
as if it were GPS. Requires Settings > Privacy & security > Location = On.
"""
import asyncio
import threading
import time

COARSE_M = 500.0   # worse than this is too rough to anchor a transmitter estimate

try:
    from winrt.windows.devices.geolocation import Geolocator, GeolocationAccessStatus, PositionAccuracy
    AVAILABLE = True
except Exception as _e:  # not Windows, or pywinrt not installed
    AVAILABLE = False
    _IMPORT_ERROR = str(_e)

SOURCE_TEXT = {
    "SATELLITE": "GPS satellites", "WI_FI": "Wi-Fi positioning", "CELLULAR": "mobile network",
    "IP_ADDRESS": "internet address", "CELLULAR_AND_WIFI": "mobile network + Wi-Fi",
    "DEFAULT": "Windows default location", "OBFUSCATED": "approximate (obfuscated)",
    "UNKNOWN": "unknown source",
}


async def _read(timeout_s):
    access = await Geolocator.request_access_async()
    if access != GeolocationAccessStatus.ALLOWED:
        raise PermissionError("Windows Location is off or blocked for desktop apps. Turn on "
                              "Settings > Privacy & security > Location (and 'Let desktop apps access your location').")
    g = Geolocator()
    g.desired_accuracy = PositionAccuracy.HIGH
    pos = await asyncio.wait_for(g.get_geoposition_async(), timeout=timeout_s)
    c = pos.coordinate
    src = c.position_source.name
    return {"lat": c.point.position.latitude, "lon": c.point.position.longitude,
            "accuracy_m": float(c.accuracy), "source": src,
            "source_text": SOURCE_TEXT.get(src, src.lower()), "time": time.time()}


def read_position(timeout_s=20):
    """One fix. Raises on failure (no permission, no fix within timeout)."""
    if not AVAILABLE:
        raise RuntimeError("Windows location not available: " + _IMPORT_ERROR)
    return asyncio.run(_read(timeout_s))


class WindowsLocation:
    """Keeps a recent fix in the background while enabled."""

    def __init__(self, interval_s=30):
        self.interval_s = interval_s
        self.fix = None
        self.error = None
        self.enabled = False
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.enabled = True
        if self._thread and self._thread.is_alive() and not self._stop.is_set():
            return  # already running
        # A fresh stop-event per run: an old thread still finishing its last read
        # keeps its own (set) event and exits; it can't block the new one.
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
        self._thread.start()

    def stop(self):
        self.enabled = False
        self._stop.set()

    def refresh_now(self):
        try:
            self.fix, self.error = read_position(), None
        except Exception as e:
            self.error = str(e) or type(e).__name__
        return self.status()

    def _run(self, stop):
        while not stop.is_set():
            self.refresh_now()
            stop.wait(self.interval_s)

    def status(self):
        age = None if not self.fix else time.time() - self.fix["time"]
        return {"available": AVAILABLE, "enabled": self.enabled, "fix": self.fix,
                "fix_age_s": age, "error": self.error,
                "coarse": bool(self.fix and self.fix["accuracy_m"] > COARSE_M)}
