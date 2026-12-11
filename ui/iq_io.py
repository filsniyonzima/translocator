"""
Reading and writing raw IQ captures, plus their SigMF metadata.

Supported sample formats (SigMF names):
  cf32_le  complex float32  -- GNU Radio File Sink (gr_complex), .cfile/.dat/.cf32/.iq
  ci16_le  complex int16    -- many SDR tools (.ci16/.cs16)
  cu8      complex uint8    -- rtl_sdr command-line tool (.cu8/.bin)
  ci8      complex int8     -- HackRF (.ci8/.cs8)

A raw IQ file holds ONLY samples: no sample rate, no centre frequency, no
receiver position. Those come from a SigMF .sigmf-meta file next to the
capture (written by our live recorder, by the "save metadata" option in the
app, or by any SigMF-aware tool), or the operator types them in.

Files are read with open()+np.frombuffer rather than np.fromfile: on some
Windows setups Controlled Folder Access blocks numpy's low-level file access.
"""
import datetime
import json
import os

import numpy as np

DATATYPES = {
    "cf32_le": (np.float32, 8),
    "ci16_le": (np.int16, 4),
    "cu8": (np.uint8, 2),
    "ci8": (np.int8, 2),
}

EXT_GUESS = {
    ".cu8": "cu8", ".bin": "cu8",
    ".ci16": "ci16_le", ".cs16": "ci16_le",
    ".ci8": "ci8", ".cs8": "ci8",
}


def guess_datatype(path):
    """Best guess from the extension only; GNU Radio's default is cf32_le."""
    return EXT_GUESS.get(os.path.splitext(path)[1].lower(), "cf32_le")


def meta_path_for(data_path):
    """Where a SigMF metadata file for this capture lives (or would live)."""
    if data_path.lower().endswith(".sigmf-data"):
        return data_path[: -len(".sigmf-data")] + ".sigmf-meta"
    return data_path + ".sigmf-meta"


def find_meta(data_path):
    candidates = [meta_path_for(data_path), os.path.splitext(data_path)[0] + ".sigmf-meta"]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def load_meta(data_path):
    """Returns a flat dict of whatever the SigMF file provides (missing keys absent)."""
    mp = find_meta(data_path)
    if not mp:
        return {}
    with open(mp, "r", encoding="utf-8") as f:
        doc = json.load(f)
    g = doc.get("global", {})
    caps = doc.get("captures", [{}])
    c0 = caps[0] if caps else {}
    out = {"meta_file": mp}
    if "core:datatype" in g:
        out["datatype"] = g["core:datatype"]
    if "core:sample_rate" in g:
        out["sample_rate_hz"] = float(g["core:sample_rate"])
    if "core:frequency" in c0:
        out["center_freq_hz"] = float(c0["core:frequency"])
    if "core:datetime" in c0:
        out["datetime"] = c0["core:datetime"]
    if "core:description" in g:
        out["description"] = g["core:description"]
    if "core:hw" in g:
        out["hardware"] = g["core:hw"]
    geo = g.get("core:geolocation")
    if geo and geo.get("type") == "Point":
        lon, lat = geo["coordinates"][0], geo["coordinates"][1]
        out["rx_lat"], out["rx_lon"] = float(lat), float(lon)
    for key, field in (("emso:antenna_bearing_deg", "bearing_deg"),
                       ("emso:bearing_uncertainty_deg", "bearing_unc_deg"),
                       ("emso:rx_gain_db", "gain_db"),
                       ("emso:rx_position_accuracy_m", "rx_pos_accuracy_m")):
        if g.get(key) is not None:
            out[field] = float(g[key])
    if g.get("emso:rx_position_source"):
        out["rx_pos_source"] = g["emso:rx_position_source"]
    cal = g.get("emso:calibration")
    if cal:
        out["calibration"] = {k: float(v) for k, v in cal.items() if v is not None}
    if g.get("emso:synthetic"):
        out["synthetic"] = True
    return out


def write_meta(data_path, p, description=None, hardware=None, synthetic=False):
    """Writes a SigMF .sigmf-meta for a capture. p uses the same flat keys load_meta returns."""
    g = {
        "core:version": "1.0.0",
        "core:datatype": p["datatype"],
        "core:sample_rate": p["sample_rate_hz"],
        "core:recorder": "EMSO RF Transmitter Locator",
    }
    if description:
        g["core:description"] = description
    if hardware:
        g["core:hw"] = hardware
    if p.get("rx_lat") is not None and p.get("rx_lon") is not None:
        g["core:geolocation"] = {"type": "Point", "coordinates": [p["rx_lon"], p["rx_lat"]]}
    if p.get("rx_pos_source"):
        g["emso:rx_position_source"] = p["rx_pos_source"]
    if p.get("rx_pos_accuracy_m") is not None:
        g["emso:rx_position_accuracy_m"] = p["rx_pos_accuracy_m"]
    if p.get("bearing_deg") is not None:
        g["emso:antenna_bearing_deg"] = p["bearing_deg"]
    if p.get("bearing_unc_deg") is not None:
        g["emso:bearing_uncertainty_deg"] = p["bearing_unc_deg"]
    if p.get("gain_db") is not None:
        g["emso:rx_gain_db"] = p["gain_db"]
    if p.get("calibration"):
        g["emso:calibration"] = p["calibration"]
    if synthetic:
        g["emso:synthetic"] = True
    cap = {"core:sample_start": 0, "core:frequency": p["center_freq_hz"]}
    cap["core:datetime"] = p.get("datetime") or datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {"global": g, "captures": [cap], "annotations": []}
    mp = meta_path_for(data_path)
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    return mp


def read_iq(path, datatype, max_samples=None, offset_samples=0):
    """Returns complex64 samples scaled so full scale is ~1.0 (dBFS reference)."""
    if datatype not in DATATYPES:
        raise ValueError(f"Unsupported sample format '{datatype}'.")
    dt, bytes_per_sample = DATATYPES[datatype]
    with open(path, "rb") as f:
        f.seek(offset_samples * bytes_per_sample)
        nbytes = -1 if max_samples is None else max_samples * bytes_per_sample
        raw = f.read(nbytes)
    usable = len(raw) - (len(raw) % bytes_per_sample)
    a = np.frombuffer(raw[:usable], dtype=dt).astype(np.float32)
    if datatype == "cu8":
        a = (a - 127.5) / 127.5
    elif datatype == "ci16_le":
        a = a / 32768.0
    elif datatype == "ci8":
        a = a / 128.0
    return (a[0::2] + 1j * a[1::2]).astype(np.complex64)


def count_samples(path, datatype):
    return os.path.getsize(path) // DATATYPES[datatype][1]


def write_cf32(path, iq):
    iq = np.asarray(iq, dtype=np.complex64)
    with open(path, "wb") as f:
        f.write(iq.tobytes())
