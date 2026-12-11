"""
Signal processing for real IQ data: spectrum, peak detection, channel
extraction and demodulation.

Nothing here knows any "expected" frequency. Peaks are whatever rises above
the capture's OWN noise floor, estimated from the capture itself.

Power units: dBFS, i.e. relative to the SDR's full-scale sample value. These
are only comparable between captures made with the same receiver and gain,
which is why distance estimation needs a calibration made at that gain.
"""
import base64
import io
import math
import wave
from fractions import Fraction

import numpy as np
from scipy import signal as sps
from scipy.ndimage import median_filter

BLOCK_SECONDS = 0.1  # time resolution for "when was this signal on the air"
CHANNEL_HZ = 12500.0  # narrowest band power is measured over (one land-mobile channel)


def choose_nfft(fs, target_bin_hz=250.0):
    n = 2 ** int(round(math.log2(max(fs / target_bin_hz, 256))))
    return int(min(max(n, 256), 16384))


def spectrogram_blocks(iq, fs, nfft=None):
    """
    Block-averaged power spectra, shape (n_blocks, nfft), frequency-shifted so
    bin 0 is -fs/2. Each value is power in that bin, scaled so that summing
    bins over a band gives the band's power per sample (dBFS after 10*log10).
    """
    nfft = nfft or choose_nfft(fs)
    win = np.hanning(nfft).astype(np.float32)
    norm = nfft * float(np.sum(win ** 2))
    frames_per_block = max(1, int(round(BLOCK_SECONDS * fs / nfft)))
    n_frames = len(iq) // nfft
    n_blocks = n_frames // frames_per_block
    if n_blocks == 0:
        raise ValueError("Capture is too short to analyse (need at least ~0.1 s).")
    blocks = np.empty((n_blocks, nfft), dtype=np.float32)
    step = frames_per_block * nfft
    for b in range(n_blocks):
        seg = iq[b * step:(b + 1) * step].reshape(frames_per_block, nfft)
        spec = np.fft.fft(seg * win, axis=1)
        blocks[b] = np.fft.fftshift(np.mean(np.abs(spec) ** 2, axis=0)) / norm
    block_seconds = step / fs
    return blocks, nfft, block_seconds


def db(x):
    return 10.0 * np.log10(np.maximum(x, 1e-20))


def detect_peaks(blocks, fs, center_hz, threshold_db=10.0, min_gap_hz=2000.0):
    """
    Finds signals from block spectra. Returns (peaks, info).

    - Noise floor: running median across frequency of the time-averaged
      spectrum (follows the SDR's passband roll-off, ignores narrow signals).
    - Detection: the max-hold spectrum (strongest block) must exceed the
      floor by threshold_db, so short push-to-talk bursts are not averaged away.
    """
    n_blocks, nfft = blocks.shape
    bin_hz = fs / nfft
    avg = blocks.mean(axis=0)
    maxhold = blocks.max(axis=0)
    floor_db = median_filter(db(avg), size=max(31, nfft // 16) | 1, mode="nearest")
    floor_lin = 10 ** (floor_db / 10)
    above = db(maxhold) > floor_db + threshold_db

    # The centre bin of most SDRs carries a DC spike / LO leak, not a signal.
    dc = nfft // 2
    above[max(0, dc - 1):dc + 2] = False
    # Ignore the outer 2% where the anti-alias filter makes the floor meaningless.
    edge = max(2, nfft // 50)
    above[:edge] = False
    above[-edge:] = False

    idx = np.flatnonzero(above)
    groups = []
    gap_bins = max(1, int(min_gap_hz / bin_hz))
    for i in idx:
        if groups and i - groups[-1][1] <= gap_bins:
            groups[-1][1] = i
        else:
            groups.append([i, i])

    freqs = center_hz + (np.arange(nfft) - nfft // 2) * bin_hz
    peaks = []
    for lo, hi in groups:
        sl = slice(lo, hi + 1)
        excess = np.maximum(maxhold[sl] - floor_lin[sl], 0)
        if excess.sum() <= 0:
            continue
        f_c = float(np.sum(freqs[sl] * excess) / excess.sum())
        # Power is measured over a FIXED channel width around the signal (at
        # least one 12.5 kHz walkie-talkie channel), not just the bins that
        # crossed the threshold -- otherwise strong signals would be measured
        # over a wider band than weak ones and distance would be biased.
        width_hz = max((hi - lo + 1) * bin_hz, CHANNEL_HZ)
        c_bin = int(round((f_c - center_hz) / bin_hz)) + nfft // 2
        half = int(math.ceil(width_hz / bin_hz / 2))
        psl = slice(max(0, c_bin - half), min(nfft, c_bin + half + 1))
        # Per-block channel power, minus the noise that sits in the same band.
        band = blocks[:, psl].sum(axis=1)
        noise_band = floor_lin[psl].sum()
        active = band > noise_band * 10 ** (6 / 10)  # >= 6 dB over noise in that block
        if not active.any():
            active = band >= band.max()
        sig_power = np.median(band[active]) - noise_band
        peaks.append({
            "freq_hz": f_c,
            "offset_hz": f_c - center_hz,
            "bandwidth_hz": float((hi - lo + 1) * bin_hz),
            "peak_dbfs": float(db(maxhold[sl].max())),
            "power_dbfs": float(db(max(sig_power, 1e-20))),
            "noise_dbfs_in_band": float(db(noise_band)),
            "snr_db": float(db(max(sig_power, 1e-20)) - db(noise_band)),
            "active_blocks": [int(b) for b in np.flatnonzero(active)],
            "duty_cycle": float(active.mean()),
        })
    info = {
        "bin_hz": bin_hz,
        "nfft": nfft,
        "noise_floor_dbfs_per_bin": float(np.median(floor_db)),
        "threshold_db": threshold_db,
    }
    return peaks, info, freqs, avg, maxhold, floor_db


def downsample_for_plot(freqs, *series, max_points=1500):
    """Max-pool so narrow peaks survive on screen."""
    n = len(freqs)
    if n <= max_points:
        return [freqs.tolist()] + [s.tolist() for s in series]
    k = int(math.ceil(n / max_points))
    m = n // k
    out = [freqs[: m * k].reshape(m, k).mean(axis=1).tolist()]
    for s in series:
        out.append(s[: m * k].reshape(m, k).max(axis=1).tolist())
    return out


def extract_channel(iq, fs, offset_hz, bandwidth_hz):
    """Shifts the signal to 0 Hz, filters it and resamples to a channel rate."""
    fs_out = float(max(48000.0, 2.5 * bandwidth_hz))
    fs_out = min(fs_out, fs)
    n = np.arange(len(iq), dtype=np.float64)
    shifted = iq * np.exp(-2j * np.pi * offset_hz / fs * n).astype(np.complex64)
    frac = Fraction(fs_out / fs).limit_denominator(1000)
    if frac != 1:
        shifted = sps.resample_poly(shifted, frac.numerator, frac.denominator)
        fs_out = fs * frac.numerator / frac.denominator
    cutoff = min(max(bandwidth_hz * 0.65, 6000.0), fs_out * 0.45)
    taps = sps.firwin(129, cutoff, fs=fs_out)
    ch = sps.lfilter(taps, 1.0, shifted)
    return ch.astype(np.complex64), fs_out


def demod_nbfm(ch, fs):
    return np.angle(ch[1:] * np.conj(ch[:-1])) * fs / (2 * np.pi)


def demod_am(ch, fs):
    env = np.abs(ch)
    return env - env.mean()


def to_audio_wav_b64(audio, fs_in, fs_audio=16000, max_seconds=30):
    if len(audio) == 0:
        return None, 0.0
    frac = Fraction(fs_audio / fs_in).limit_denominator(1000)
    a = sps.resample_poly(audio, frac.numerator, frac.denominator)
    fs_real = fs_in * frac.numerator / frac.denominator
    a = a[: int(max_seconds * fs_real)]
    sos = sps.butter(4, [300, min(3400, fs_real * 0.45)], btype="bandpass", fs=fs_real, output="sos")
    a = sps.sosfilt(sos, a)
    peak = np.percentile(np.abs(a), 99.9) or 1.0
    pcm = np.clip(a / peak * 0.9, -1, 1)
    pcm = (pcm * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(fs_real)))
        w.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii"), len(pcm) / fs_real
