"""
The one pipeline every capture goes through, whether it was recorded live
from the SDR a moment ago or uploaded from disk:

    read IQ -> spectrum -> detect signals -> (operator clicks one)
            -> extract channel -> ML classify -> demodulate to audio
            -> measure power -> distance -> position -> operating-area check
"""
import os
import sys
import threading

import numpy as np

import dsp
import iq_io
import locate

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ml"))

MAX_SECONDS = 60          # analyse at most this much of a long file
MAX_CHANNEL_SECONDS = 30  # demodulate at most this much of one signal
CLASSIFY_WINDOWS = 40

_clf = None
_clf_lock = threading.Lock()


def get_classifier():
    """Trains the AM/NBFM/Noise RandomForest (ml/classifier.py) once per run,
    on the channel-level training set that matches what analyse() feeds it."""
    global _clf
    with _clf_lock:
        if _clf is None:
            from classifier import build_channel_dataset
            from sklearn.ensemble import RandomForestClassifier
            X, y = build_channel_dataset()
            clf = RandomForestClassifier(n_estimators=150, random_state=42)
            clf.fit(X, y)
            _clf = clf
    return _clf


def classifier_ready():
    return _clf is not None


REQUIRED = ("datatype", "sample_rate_hz", "center_freq_hz")


class Capture:
    def __init__(self, path, params):
        missing = [k for k in REQUIRED if params.get(k) in (None, "")]
        if missing:
            raise ValueError("Missing capture parameters: " + ", ".join(missing))
        self.path = path
        self.p = dict(params)
        self.fs = float(params["sample_rate_hz"])
        self.fc = float(params["center_freq_hz"])
        total = iq_io.count_samples(path, params["datatype"])
        self.total_seconds = total / self.fs
        n = int(min(total, MAX_SECONDS * self.fs))
        self.iq = iq_io.read_iq(path, params["datatype"], max_samples=n)
        self.peaks = []
        self.spectrum = None

    def scan(self, threshold_db=10.0):
        blocks, nfft, self.block_seconds = dsp.spectrogram_blocks(self.iq, self.fs)
        peaks, info, freqs, avg, maxhold, floor_db = dsp.detect_peaks(
            blocks, self.fs, self.fc, threshold_db=threshold_db)
        for i, pk in enumerate(peaks):
            pk["id"] = i
            pk["first_seen_s"] = pk["active_blocks"][0] * self.block_seconds
            pk["on_air_s"] = len(pk["active_blocks"]) * self.block_seconds
        self.peaks = peaks
        f, a, m, fl = dsp.downsample_for_plot(freqs, dsp.db(avg), dsp.db(maxhold), floor_db)
        self.spectrum = {"freq_hz": f, "avg_dbfs": a, "maxhold_dbfs": m, "floor_dbfs": fl,
                         "threshold_db": threshold_db}
        info.update(analysed_seconds=len(self.iq) / self.fs, total_seconds=self.total_seconds)
        return info

    def _active_samples(self, pk):
        """The stretch of samples where this signal was actually on the air."""
        blk = int(round(self.block_seconds * self.fs))
        act = pk["active_blocks"]
        start = max(0, act[0] - 1) * blk
        stop = min(len(self.iq), (act[-1] + 2) * blk)
        stop = min(stop, start + int(MAX_CHANNEL_SECONDS * self.fs))
        return self.iq[start:stop]

    def analyse(self, peak_id):
        pk = next(p for p in self.peaks if p["id"] == peak_id)
        seg = self._active_samples(pk)
        ch, fs_ch = dsp.extract_channel(seg, self.fs, pk["offset_hz"], pk["bandwidth_hz"])

        # --- ML classification, majority vote over windows ---
        from classifier import extract_channel_features, WINDOW
        clf = get_classifier()
        skip = int(0.01 * fs_ch)  # skip filter start-up
        usable = ch[skip:]
        n_win = min(CLASSIFY_WINDOWS, len(usable) // WINDOW)
        feats = []
        if n_win > 0:
            starts = np.linspace(0, len(usable) - WINDOW, n_win).astype(int)
            for s in starts:
                w = usable[s:s + WINDOW]
                w = w / (np.abs(w).mean() + 1e-12)  # no mean removal: see classifier._ch_window
                feats.append(extract_channel_features(w))
        if feats:
            preds = clf.predict(np.array(feats))
            labels, counts = np.unique(preds, return_counts=True)
            label = str(labels[np.argmax(counts)])
            votes = {str(l): int(c) for l, c in zip(labels, counts)}
            confidence = float(counts.max() / counts.sum())
        else:
            label, votes, confidence = "UNKNOWN", {}, 0.0

        # --- demodulate (analog voice is plain FM/AM: no encryption to remove) ---
        audio_b64, audio_s = None, 0.0
        if label == "NBFM":
            audio_b64, audio_s = dsp.to_audio_wav_b64(dsp.demod_nbfm(ch, fs_ch), fs_ch)
            content = "Analog FM voice channel - demodulated audio below. Analog FM carries no encryption."
        elif label == "AM":
            audio_b64, audio_s = dsp.to_audio_wav_b64(dsp.demod_am(ch, fs_ch), fs_ch)
            content = "Analog AM channel - demodulated audio below. Analog AM carries no encryption."
        else:
            content = ("Not recognised as analog AM/FM voice. If this is a digital or encrypted "
                       "radio (DMR/P25/TETRA), this tool does not decode it.")

        # --- distance and position ---
        dist = locate.estimate_distance(pk["power_dbfs"], self.p.get("calibration") or {})
        cal = self.p.get("calibration") or {}
        warnings = []
        if dist and cal.get("gain_db") is not None and self.p.get("gain_db") is not None \
                and abs(cal["gain_db"] - self.p["gain_db"]) > 0.5:
            warnings.append(f"Calibration was made at {cal['gain_db']} dB gain but this capture used "
                            f"{self.p['gain_db']} dB - distance is not reliable.")
        acc = self.p.get("rx_pos_accuracy_m")
        if acc is not None and acc > 500:
            warnings.append(f"Receiver position is only accurate to about {acc:.0f} m "
                            f"({self.p.get('rx_pos_source', 'unknown source')}), so the transmitter "
                            "position is at least that uncertain. Use the GPS module outdoors.")
        if pk["snr_db"] < 10:
            warnings.append("Weak signal (SNR under 10 dB): power, class and distance are less reliable.")
        loc = locate.locate(self.p.get("rx_lat"), self.p.get("rx_lon"), self.p.get("bearing_deg"),
                            self.p.get("bearing_unc_deg"), dist)

        return {
            "peak": {k: v for k, v in pk.items() if k != "active_blocks"},
            "classification": {"label": label, "confidence": confidence, "votes": votes,
                               "windows": len(feats), "model": "RandomForest (ml/classifier.py)"},
            "content": content,
            "audio_wav_b64": audio_b64,
            "audio_seconds": audio_s,
            "location": loc,
            "warnings": warnings,
            "capture": {"file": os.path.basename(self.path), "center_freq_hz": self.fc,
                        "sample_rate_hz": self.fs, "datetime": self.p.get("datetime"),
                        "description": self.p.get("description"), "synthetic": bool(self.p.get("synthetic")),
                        "rx_pos_source": self.p.get("rx_pos_source"),
                        "rx_pos_accuracy_m": self.p.get("rx_pos_accuracy_m")},
        }
