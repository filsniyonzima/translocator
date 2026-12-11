"""
Generates a SYNTHETIC walkie-talkie test capture to exercise the full
pipeline before the SDR arrives. Output is the same format a GNU Radio File
Sink writes (complex float32) plus a SigMF .sigmf-meta that is marked
"emso:synthetic": true, so the dashboard always labels it as a test file.

The received power is set from the same log-distance model the app inverts,
using the calibration written into the metadata. So the app recovering the
distance/position you asked for proves the pipeline is wired correctly; it
does NOT prove real-world ranging accuracy (only field tests can).

Example (receiver in Gisenyi, transmitter 1.5 km away at bearing 60 deg):
    python tools/make_test_capture.py --lat -1.6950 --lon 29.2580 \
        --bearing 60 --distance 1500 --out ../signal-processing/test_rubavu.cf32
"""
import argparse
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import iq_io  # noqa: E402


def voice_like(t, rng):
    m = np.zeros_like(t)
    for _ in range(3):
        m += rng.uniform(0.3, 1.0) * np.sin(2 * np.pi * rng.uniform(300, 2500) * t + rng.uniform(0, 6.3))
    m *= 0.55 + 0.45 * np.sin(2 * np.pi * 3.2 * t)
    return m / np.abs(m).max()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lat", type=float, required=True, help="receiver latitude")
    ap.add_argument("--lon", type=float, required=True, help="receiver longitude")
    ap.add_argument("--bearing", type=float, help="antenna bearing to the transmitter (deg); omit = unknown")
    ap.add_argument("--distance", type=float, required=True, help="true transmitter distance (m)")
    ap.add_argument("--center-mhz", type=float, default=446.05, help="SDR centre frequency")
    ap.add_argument("--offset-khz", type=float, default=43.75, help="transmitter offset from centre")
    ap.add_argument("--mod", choices=["nbfm", "am"], default="nbfm")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--fs", type=float, default=256000.0)
    ap.add_argument("--ref-power", type=float, default=-30.0, help="calibration: dBFS at --ref-distance")
    ap.add_argument("--ref-distance", type=float, default=10.0)
    ap.add_argument("--exponent", type=float, default=2.7)
    ap.add_argument("--noise-dbfs", type=float, default=-95.0, help="total noise power over the full band")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    rng = np.random.default_rng(a.seed)
    n = int(a.seconds * a.fs)
    t = np.arange(n) / a.fs
    rx_dbfs = a.ref_power - 10 * a.exponent * math.log10(a.distance / a.ref_distance)

    # push-to-talk: keyed from 1 s until 1 s before the end
    key = ((t > 1.0) & (t < a.seconds - 1.0)).astype(np.float32)
    msg = voice_like(t, rng)
    f_off = a.offset_khz * 1e3
    if a.mod == "nbfm":
        phase = 2 * np.pi * f_off * t + 2 * np.pi * 2500.0 * np.cumsum(msg) / a.fs
        sig = np.exp(1j * phase)
    else:
        sig = (1 + 0.7 * msg) * np.exp(1j * 2 * np.pi * f_off * t)
        sig /= np.sqrt(np.mean(np.abs(sig) ** 2))
    sig = sig * 10 ** (rx_dbfs / 20) * key
    noise = (rng.normal(size=n) + 1j * rng.normal(size=n)) / np.sqrt(2) * 10 ** (a.noise_dbfs / 20)
    iq = (sig + noise).astype(np.complex64)

    iq_io.write_cf32(a.out, iq)
    p = {"datatype": "cf32_le", "sample_rate_hz": a.fs, "center_freq_hz": a.center_mhz * 1e6,
         "rx_lat": a.lat, "rx_lon": a.lon, "bearing_deg": a.bearing, "bearing_unc_deg": 15.0,
         "calibration": {"ref_power_dbfs": a.ref_power, "ref_distance_m": a.ref_distance,
                         "path_loss_exponent": a.exponent}}
    mp = iq_io.write_meta(a.out, p, synthetic=True,
                          description=f"SYNTHETIC test capture: {a.mod.upper()} at "
                                      f"{a.center_mhz + a.offset_khz / 1e3:.5f} MHz, true distance "
                                      f"{a.distance:.0f} m" + (f", bearing {a.bearing:.0f} deg" if a.bearing is not None else ""))
    print(f"Wrote {a.out} ({os.path.getsize(a.out) / 1e6:.1f} MB) and {mp}")
    print(f"Signal: {a.center_mhz + a.offset_khz / 1e3:.5f} MHz, received {rx_dbfs:.1f} dBFS")


if __name__ == "__main__":
    main()
