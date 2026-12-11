"""
End-to-end check of the analysis pipeline through the same Api the dashboard
uses (no window needed). Generates synthetic captures in a temp folder.

Run from ui/:   python tests/test_pipeline.py
"""
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
UI = os.path.dirname(HERE)
sys.path.insert(0, UI)

from api import Api  # noqa: E402
from geolocation import bearing_distance_to_latlon  # noqa: E402
import gps_nmea  # noqa: E402
import regions  # noqa: E402

# name, receiver lat, lon, bearing, true distance, modulation, expected status, expected area
CASES = [
    ("rubavu_point", -1.6950, 29.2580, 60, 1500, "nbfm", "point", "rubavu"),
    ("bugesera_ring", -2.2000, 30.1500, None, 3000, "nbfm", "ring", "bugesera"),
    ("kigali_anywhere", -1.9441, 30.0619, 90, 2000, "nbfm", "point", None),  # outside the 5 areas: still plotted
    ("rusizi_am", -2.4800, 28.9100, 200, 800, "am", "point", "rusizi"),
    ("uvira_point", -3.3900, 29.1400, 270, 1200, "nbfm", "point", "uvira"),
]


def make(tmp, name, lat, lon, bearing, dist, mod):
    out = os.path.join(tmp, name + ".cf32")
    cmd = [sys.executable, os.path.join(UI, "tools", "make_test_capture.py"), "--lat", str(lat),
           "--lon", str(lon), "--distance", str(dist), "--mod", mod, "--out", out]
    if bearing is not None:
        cmd += ["--bearing", str(bearing)]
    subprocess.run(cmd, check=True, capture_output=True)
    return out


def main():
    fails = 0

    def check(cond, msg):
        nonlocal fails
        print(("  ok   " if cond else "  FAIL ") + msg)
        fails += 0 if cond else 1

    # --- regions sanity: well-known towns fall in the right area ---
    for town, lat, lon, area in [("Gisenyi", -1.70, 29.26, "rubavu"), ("Kamembe", -2.47, 28.91, "rusizi"),
                                 ("Nyagatare town", -1.30, 30.33, "nyagatare"), ("Nyamata", -2.15, 30.10, "bugesera"),
                                 ("Uvira town", -3.40, 29.14, "uvira"), ("Kigali", -1.9441, 30.0619, None)]:
        check(regions.find(lat, lon) == area, f"{town} -> {regions.find(lat, lon)}")

    # --- NMEA parsing ---
    fix = gps_nmea.parse("$GPGGA,123519,0141.700,S,02915.480,E,1,08,0.9,1460.0,M,,,,*09")
    check(fix is None, "GGA with wrong checksum rejected")
    body = "GPGGA,123519,0141.700,S,02915.480,E,1,08,0.9,1460.0,M,,,,"
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    fix = gps_nmea.parse(f"${body}*{cs:02X}")
    check(fix and abs(fix["lat"] + 1.695) < 1e-6 and abs(fix["lon"] - 29.258) < 1e-6, f"GGA parsed: {fix}")

    api = Api()
    with tempfile.TemporaryDirectory() as tmp:
        for name, lat, lon, brg, dist, mod, exp_status, exp_area in CASES:
            print(name)
            path = make(tmp, name, lat, lon, brg, dist, mod)
            cap = api.load_capture(path, {})
            check(cap["ok"], "capture loads from its SigMF metadata")
            json.dumps(cap)
            pk = max(cap["peaks"], key=lambda p: p["snr_db"])
            check(abs(pk["freq_hz"] - 446.09375e6) < 500, f"found signal at {pk['freq_hz'] / 1e6:.5f} MHz")
            a = api.analyse(cap["capture_id"], pk["id"])
            check(a["ok"], "analysis runs")
            json.dumps(a)
            check(a["classification"]["label"] == mod.upper(),
                  f"classified {a['classification']['label']} ({a['classification']['confidence']:.0%})")
            check(a["audio_seconds"] > 3, f"demodulated {a['audio_seconds']:.1f} s of audio")
            loc = a["location"]
            check(loc["status"] == exp_status, f"status {loc['status']}: {loc['message']}")
            d = loc.get("distance")
            if d:
                check(d["min_m"] <= dist <= d["max_m"],
                      f"distance {d['distance_m']:.0f} m (true {dist}), range {d['min_m']:.0f}-{d['max_m']:.0f}")
            if exp_status == "point":
                check(loc.get("area") == exp_area, f"area {loc.get('area')}")
                tl, tn = bearing_distance_to_latlon(lat, lon, brg, dist)
                e = loc["estimate"]
                err = math.hypot((e["lat"] - tl) * 111320, (e["lon"] - tn) * 111320 * math.cos(math.radians(tl)))
                check(err < 0.25 * dist, f"position error {err:.0f} m")

    real = os.path.join(UI, "..", "signal-processing", "real_capture.dat")
    if os.path.exists(real):
        print("real_capture.dat (NOAA weather radio, no receiver position)")
        # Bypass any .sigmf-meta saved next to the file: this test needs the true values.
        import analysis
        c = analysis.Capture(real, {"datatype": "cf32_le", "sample_rate_hz": 256000, "center_freq_hz": 162475000})
        c.scan()
        api._captures[999] = c
        cap = {"capture_id": 999, "peaks": c.peaks}
        nbfm = 0
        for p in cap["peaks"]:
            a = api.analyse(cap["capture_id"], p["id"])
            nbfm += a["classification"]["label"] == "NBFM"
            last = a
        check(nbfm >= 4, f"{nbfm} of {len(cap['peaks'])} detected signals classified NBFM (4 real stations)")
        check(last["location"]["status"] == "no_receiver", last["location"]["message"])

    print("\nALL PASSED" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
