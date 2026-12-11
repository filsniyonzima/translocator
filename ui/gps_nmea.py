"""
Receiver position from a GPS module (e.g. NEO-6M on the ESP32 forwarding
NMEA over USB serial). Parses $..GGA and $..RMC sentences.
"""
import threading
import time


def _coord(value, hemi):
    if not value:
        return None
    dot = value.index(".")
    deg = float(value[: dot - 2])
    minutes = float(value[dot - 2:])
    v = deg + minutes / 60.0
    return -v if hemi in ("S", "W") else v


def _checksum_ok(line):
    if "*" not in line:
        return True
    body, cs = line[1:].split("*", 1)
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    try:
        return calc == int(cs[:2], 16)
    except ValueError:
        return False


def parse(line):
    """Returns a dict for a valid GGA/RMC fix, else None."""
    line = line.strip()
    if not line.startswith("$") or not _checksum_ok(line):
        return None
    f = line.split("*")[0].split(",")
    kind = f[0][3:]
    try:
        if kind == "GGA" and len(f) > 9 and f[6] not in ("", "0"):
            return {"lat": _coord(f[2], f[3]), "lon": _coord(f[4], f[5]),
                    "fix_quality": int(f[6]), "satellites": int(f[7] or 0),
                    "hdop": float(f[8] or 0), "alt_m": float(f[9] or 0)}
        if kind == "RMC" and len(f) > 6 and f[2] == "A":
            return {"lat": _coord(f[3], f[4]), "lon": _coord(f[5], f[6])}
    except (ValueError, IndexError):
        return None
    return None


def list_ports():
    try:
        from serial.tools import list_ports
        return [{"device": p.device, "description": p.description} for p in list_ports.comports()]
    except ImportError:
        return []


class GpsReader:
    def __init__(self):
        self._thread = None
        self._stop = threading.Event()
        self.port = None
        self.fix = None
        self.fix_time = None
        self.error = None

    def start(self, port, baud=115200):
        self.stop()
        import serial
        self.port, self.error, self.fix = port, None, None
        ser = serial.Serial()
        ser.port, ser.baudrate, ser.timeout = port, baud, 1
        # Keep DTR/RTS released: on ESP32 boards they drive the EN/BOOT pins, and
        # toggling them on open would reset the bridge every time we connect.
        ser.dtr = False
        ser.rts = False
        ser.open()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(ser,), daemon=True)
        self._thread.start()

    def _run(self, ser):
        try:
            while not self._stop.is_set():
                raw = ser.readline().decode("ascii", errors="ignore")
                fix = parse(raw)
                if fix and fix["lat"] is not None:
                    merged = dict(self.fix or {})
                    merged.update(fix)
                    self.fix, self.fix_time = merged, time.time()
        except Exception as e:  # unplugged, permission, etc.
            self.error = str(e)
        finally:
            ser.close()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None

    def status(self):
        age = None if self.fix_time is None else time.time() - self.fix_time
        return {"connected": self._thread is not None and self._thread.is_alive(),
                "port": self.port, "fix": self.fix, "fix_age_s": age, "error": self.error}
