"""
The Python side of the dashboard. pywebview exposes every public method of
Api to the page as window.pywebview.api.<name>(...) returning a Promise.
Internal state uses leading underscores so pywebview doesn't expose it.
"""
import functools
import json
import os
import threading
import time
import traceback

import analysis
import gps_nmea
import iq_io
import regions
import sdr_live
import windows_location

SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".emso", "settings.json")
DEFAULT_SETTINGS = {
    "receiver": {"lat": None, "lon": None},   # manual fallback when no GPS
    "calibration": None,                      # {ref_power_dbfs, ref_distance_m, path_loss_exponent, gain_db}
    "gps": {"port": None, "baud": 115200},  # ESP32 gps_bridge speed
    "sdr": {"gain_db": 30.0, "bands": sdr_live.DEFAULT_BANDS},
    "last_capture_params": {},
    "use_windows_location": True,             # this computer's own position (Wi-Fi/GPS via Windows)
}
GPS_MAX_AGE_S = 10.0
WINLOC_MAX_AGE_S = 120.0


def _safe(fn):
    """Return {'ok': False, 'error': ...} to the page instead of a raw exception."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        try:
            out = fn(self, *a, **kw)
            return {"ok": True, **out} if isinstance(out, dict) else {"ok": True, "result": out}
        except Exception as e:
            traceback.print_exc()
            return {"ok": False, "error": str(e)}
    return wrapper


class Api:
    def __init__(self):
        self._window = None
        self._captures = {}
        self._next_id = 1
        self._sdr = sdr_live.LiveSdr()
        self._gps = gps_nmea.GpsReader()
        self._settings = self._load_settings()
        self._winloc = windows_location.WindowsLocation()
        if self._settings.get("use_windows_location") and windows_location.AVAILABLE:
            self._winloc.start()
        threading.Thread(target=analysis.get_classifier, daemon=True).start()

    def _set_window(self, w):
        self._window = w

    # ---------------- settings ----------------
    def _load_settings(self):
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                s.update(json.load(f))
        except (OSError, ValueError):
            pass
        return s

    def _save(self):
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(self._settings, f, indent=2)

    @_safe
    def init(self):
        ok, msg, _ = sdr_live.driver_status()
        return {"areas": regions.summary(), "areas_geojson": regions.load(),
                "settings": self._settings, "sdr": {"driver_ok": ok, "message": msg},
                "gps_ports": gps_nmea.list_ports(), "model_ready": analysis.classifier_ready()}

    @_safe
    def save_settings(self, patch):
        self._settings.update(patch or {})
        self._save()
        return {"settings": self._settings}

    @_safe
    def model_status(self):
        return {"ready": analysis.classifier_ready()}

    # ---------------- receiver position ----------------
    def _receiver_position(self):
        """Best available position, in priority order:
        1. GPS module (real satellite fix)  2. Windows location (this computer)
        3. position typed in by hand. Always says where it came from."""
        st = self._gps.status()
        if st["fix"] and st["fix_age_s"] is not None and st["fix_age_s"] < GPS_MAX_AGE_S:
            hdop = st["fix"].get("hdop")
            return {"lat": st["fix"]["lat"], "lon": st["fix"]["lon"], "source": "gps",
                    "source_text": "GPS module", "accuracy_m": hdop * 5.0 if hdop else None}
        w = self._winloc.status()
        if w["enabled"] and w["fix"] and w["fix_age_s"] < WINLOC_MAX_AGE_S:
            f = w["fix"]
            return {"lat": f["lat"], "lon": f["lon"], "source": "windows",
                    "source_text": "Windows location · " + f["source_text"], "accuracy_m": f["accuracy_m"]}
        r = self._settings.get("receiver") or {}
        if r.get("lat") is not None and r.get("lon") is not None:
            return {"lat": r["lat"], "lon": r["lon"], "source": "manual",
                    "source_text": "typed in", "accuracy_m": None}
        return {"lat": None, "lon": None, "source": None, "source_text": None, "accuracy_m": None}

    @_safe
    def winloc_enable(self, enabled):
        self._settings["use_windows_location"] = bool(enabled)
        self._save()
        if enabled:
            self._winloc.start()
        else:
            self._winloc.stop()
        return self._winloc.status()

    @_safe
    def winloc_refresh(self):
        """Read the Windows position right now (blocks a few seconds)."""
        return self._winloc.refresh_now()

    @_safe
    def gps_ports(self):
        return {"ports": gps_nmea.list_ports()}

    @_safe
    def gps_connect(self, port, baud=115200):
        self._gps.start(port, int(baud))
        self._settings["gps"] = {"port": port, "baud": int(baud)}
        self._save()
        return self._gps.status()

    @_safe
    def gps_disconnect(self):
        self._gps.stop()
        return self._gps.status()

    @_safe
    def receiver_status(self):
        pos = self._receiver_position()
        pos.update(gps=self._gps.status(), windows=self._winloc.status(),
                   coarse=bool(pos["accuracy_m"] and pos["accuracy_m"] > windows_location.COARSE_M),
                   area=regions.find(pos["lat"], pos["lon"]) if pos["lat"] is not None else None)
        return pos

    # ---------------- files ----------------
    @_safe
    def pick_file(self):
        import webview
        start = self._settings.get("last_dir")
        if not start or not os.path.isdir(start):
            start = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  "..", "signal-processing"))
        res = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False, directory=start,
            # pywebview only accepts [A-Za-z0-9_] in extensions, so ".sigmf-data"
            # can't be listed here -- pick those via "All files".
            file_types=("IQ captures (*.cf32;*.cfile;*.dat;*.iq;*.cu8;*.bin;*.ci16;*.cs16;*.ci8;*.cs8)",
                        "All files (*.*)"))
        path = res[0] if res else None
        if path:
            self._settings["last_dir"] = os.path.dirname(path)
            self._save()
        return {"path": path}

    @_safe
    def inspect_file(self, path):
        meta = iq_io.load_meta(path)
        guess = {"datatype": iq_io.guess_datatype(path)}
        missing = [k for k in analysis.REQUIRED if k not in meta]
        return {"path": path, "name": os.path.basename(path), "size_bytes": os.path.getsize(path),
                "meta": meta, "guess": guess, "missing": missing,
                "last": self._settings.get("last_capture_params", {})}

    def _open_capture(self, path, params, source):
        cap = analysis.Capture(path, params)
        info = cap.scan()
        cid = self._next_id
        self._next_id += 1
        cap.source = source
        self._captures[cid] = cap
        peaks = [{k: v for k, v in p.items() if k != "active_blocks"} for p in cap.peaks]
        return {"capture_id": cid, "source": source, "file": os.path.basename(path), "info": info,
                "peaks": peaks, "spectrum": cap.spectrum,
                "params": {k: v for k, v in params.items() if k != "meta_file"}}

    @_safe
    def load_capture(self, path, params, save_meta=False):
        p = iq_io.load_meta(path)
        p.update({k: v for k, v in (params or {}).items() if v not in (None, "")})
        if save_meta:
            iq_io.write_meta(path, p, description=p.get("description"), hardware=p.get("hardware"),
                             synthetic=bool(p.get("synthetic")))
        self._settings["last_capture_params"] = {k: p.get(k) for k in
                                                 ("datatype", "sample_rate_hz", "center_freq_hz")}
        self._save()
        return self._open_capture(path, p, "file")

    @_safe
    def analyse(self, capture_id, peak_id):
        cap = self._captures[int(capture_id)]
        return cap.analyse(int(peak_id))

    @_safe
    def calibrate_from_peak(self, capture_id, peak_id, known_distance_m, path_loss_exponent=2.7):
        """Operator stood a KNOWN distance from a walkie-talkie: its measured power becomes the reference."""
        cap = self._captures[int(capture_id)]
        pk = next(p for p in cap.peaks if p["id"] == int(peak_id))
        cal = {"ref_power_dbfs": pk["power_dbfs"], "ref_distance_m": float(known_distance_m),
               "path_loss_exponent": float(path_loss_exponent), "gain_db": cap.p.get("gain_db"),
               "made_from": os.path.basename(cap.path), "made_at": time.strftime("%Y-%m-%d %H:%M")}
        self._settings["calibration"] = cal
        self._save()
        return {"calibration": cal}

    # ---------------- live SDR ----------------
    @_safe
    def sdr_status(self):
        ok, msg, n = sdr_live.driver_status()
        return {"driver_ok": ok, "message": msg, "devices": n, **self._sdr.snapshot()}

    @_safe
    def sdr_start(self, bands=None, gain_db=None):
        bands = bands or self._settings["sdr"]["bands"]
        gain_db = float(gain_db if gain_db is not None else self._settings["sdr"]["gain_db"])
        self._settings["sdr"] = {"gain_db": gain_db, "bands": bands}
        self._save()
        self._sdr.start_scan(bands=bands, gain_db=gain_db)
        return self._sdr.snapshot()

    @_safe
    def sdr_stop(self):
        self._sdr.stop()
        return self._sdr.snapshot()

    @_safe
    def sdr_record(self, freq_hz, seconds=5, bearing_deg=None, bearing_unc_deg=None):
        pos = self._receiver_position()
        if pos["lat"] is None:
            raise RuntimeError("No receiver position yet: wait for a Windows location fix, connect the "
                               "GPS module, or type the position in (Receiver button).")
        meta = {"rx_lat": pos["lat"], "rx_lon": pos["lon"], "rx_pos_source": pos["source_text"],
                "rx_pos_accuracy_m": pos["accuracy_m"], "bearing_deg": bearing_deg,
                "bearing_unc_deg": bearing_unc_deg, "calibration": self._settings.get("calibration")}
        path = self._sdr.record(float(freq_hz), float(seconds), meta)
        return self._open_capture(path, iq_io.load_meta(path), "live")
