"""
Live capture from an RTL-SDR (pyrtlsdr + librtlsdr driver).

Scanning: hops the tuner across the configured walkie-talkie bands, takes a
short burst at each step, and runs the same peak detector used for files.
Every signal seen is kept with when it was last heard.

Recording: when the operator picks a signal, the tuner parks next to it
(offset, so the SDR's DC spike isn't on top of the signal), records a few
seconds to a .cf32 file with a SigMF .sigmf-meta beside it (receiver GPS,
antenna bearing, gain, calibration). That file then goes through exactly the
same analysis as an uploaded file.

The gain is FIXED (never AGC): distance estimates compare power against a
calibration made at the same gain.
"""
import datetime
import os
import threading
import time

import numpy as np

import dsp
import iq_io

SAMPLE_RATE = 1.024e6
HOP_BW = 0.8e6            # usable span per hop (edges are filter roll-off)
RECORD_OFFSET = 200e3     # park this far from the signal when recording

DEFAULT_BANDS = [
    {"id": "pmr446", "name": "PMR446 (licence-free UHF)", "start_hz": 446.0e6, "stop_hz": 446.2e6, "on": True},
    {"id": "vhf", "name": "VHF land mobile 136-174 MHz", "start_hz": 136.0e6, "stop_hz": 174.0e6, "on": True},
    {"id": "uhf", "name": "UHF land mobile 400-470 MHz", "start_hz": 400.0e6, "stop_hz": 470.0e6, "on": False},
]

CAPTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "captures")


def driver_status():
    """(ok, message, device_count). Never raises."""
    try:
        from rtlsdr import RtlSdr
    except Exception as e:
        return False, ("RTL-SDR driver (librtlsdr) not found. Install the RTL-SDR driver "
                       f"(Zadig/WinUSB + librtlsdr.dll on PATH). Detail: {e}"), 0
    try:
        serials = RtlSdr.get_device_serial_addresses()
    except Exception as e:
        return False, f"Driver loaded but devices can't be listed: {e}", 0
    if not serials:
        return False, "Driver OK, but no RTL-SDR is plugged in.", 0
    return True, f"{len(serials)} RTL-SDR device(s) ready.", len(serials)


class LiveSdr:
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self.signals = {}   # channel key -> info
        self.state = "idle"
        self.error = None
        self.current_hz = None
        self.gain_db = 30.0
        self.bands = [dict(b) for b in DEFAULT_BANDS]

    def _open(self):
        from rtlsdr import RtlSdr
        sdr = RtlSdr()
        sdr.sample_rate = SAMPLE_RATE
        sdr.gain = self.gain_db
        return sdr

    # ---------- scanning ----------
    def start_scan(self, bands=None, gain_db=None, threshold_db=12.0):
        ok, msg, _ = driver_status()
        if not ok:
            raise RuntimeError(msg)
        self.stop()
        if bands is not None:
            self.bands = bands
        if gain_db is not None:
            self.gain_db = float(gain_db)
        self._stop.clear()
        self.error = None
        self._thread = threading.Thread(target=self._scan_loop, args=(threshold_db,), daemon=True)
        self._thread.start()

    def _hops(self):
        for b in self.bands:
            if not b.get("on"):
                continue
            f = b["start_hz"] + HOP_BW / 2
            while f - HOP_BW / 2 < b["stop_hz"]:
                yield f
                f += HOP_BW

    def _scan_loop(self, threshold_db):
        self.state = "scanning"
        try:
            sdr = self._open()
            try:
                while not self._stop.is_set():
                    for fc in self._hops():
                        if self._stop.is_set():
                            break
                        sdr.center_freq = fc
                        self.current_hz = fc
                        sdr.read_samples(16384)  # discard samples from before the retune settled
                        iq = sdr.read_samples(262144).astype(np.complex64)
                        blocks, _, _ = dsp.spectrogram_blocks(iq, SAMPLE_RATE)
                        peaks = dsp.detect_peaks(blocks, SAMPLE_RATE, fc, threshold_db=threshold_db)[0]
                        now = time.time()
                        with self._lock:
                            for p in peaks:
                                if abs(p["offset_hz"]) > HOP_BW / 2:
                                    continue
                                key = int(round(p["freq_hz"] / 6250.0))  # 6.25 kHz channel raster
                                s = self.signals.setdefault(key, {"hits": 0, "first_seen": now})
                                s.update(freq_hz=p["freq_hz"], bandwidth_hz=p["bandwidth_hz"],
                                         power_dbfs=p["power_dbfs"], snr_db=p["snr_db"],
                                         last_seen=now, key=key)
                                s["hits"] += 1
            finally:
                sdr.close()
        except Exception as e:
            self.error = str(e)
        finally:
            self.state = "idle"
            self.current_hz = None

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._thread = None

    def snapshot(self):
        now = time.time()
        with self._lock:
            sig = sorted(self.signals.values(), key=lambda s: -s["last_seen"])
        out = [dict(s, age_s=now - s["last_seen"]) for s in sig]
        return {"state": self.state, "error": self.error, "current_hz": self.current_hz,
                "gain_db": self.gain_db, "signals": out}

    # ---------- recording one signal ----------
    def record(self, freq_hz, seconds, extra_meta):
        """Records `seconds` around freq_hz. Returns the path of the .cf32 file."""
        self.stop()
        self.state = "recording"
        try:
            sdr = self._open()
            try:
                fc = freq_hz - RECORD_OFFSET
                sdr.center_freq = fc
                sdr.read_samples(16384)
                n = int(seconds * SAMPLE_RATE)
                chunks, got = [], 0
                while got < n:
                    c = sdr.read_samples(min(262144, n - got)).astype(np.complex64)
                    chunks.append(c)
                    got += len(c)
                iq = np.concatenate(chunks)
            finally:
                sdr.close()
        finally:
            self.state = "idle"
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(CAPTURE_DIR, f"live_{freq_hz / 1e6:.4f}MHz_{stamp}.cf32")
        iq_io.write_cf32(path, iq)
        p = dict(extra_meta)
        p.update(datatype="cf32_le", sample_rate_hz=SAMPLE_RATE, center_freq_hz=fc, gain_db=self.gain_db)
        iq_io.write_meta(path, p, description=f"Live RTL-SDR recording, target {freq_hz / 1e6:.4f} MHz",
                         hardware="RTL-SDR")
        return path
