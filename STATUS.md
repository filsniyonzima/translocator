# EMSO / translocator — where we are (11 Dec 2026)

Final-year project, University of Rwanda, CE-LEV 4.
**Status in one line:** the software and the GPS hardware work. We are
waiting for the **RTL-SDR dongle** to test the live radio part.

## What works today (tested)

| Part | State | How it was proven |
|---|---|---|
| Dashboard app (pywebview) | Works | Run `python app.py` in `ui/`. Screenshots taken, no errors. |
| Analyse an uploaded IQ file (GNU Radio / rtl_sdr formats + SigMF) | Works | Real NOAA weather-radio recording plus synthetic test files |
| Signal detection on the spectrum | Works | All 4 real NOAA stations found |
| AI/ML classifier (AM / NBFM / noise) | Works | 4 of 4 real stations classified NBFM. Synthetic signals: 80–95 % confidence. |
| Demodulation to audio (NBFM/AM) | Works | Audio plays in the app |
| Distance from signal power | Works, **after calibration** | Pipeline consistent on synthetic files. Real accuracy unproven until field calibration. |
| Transmitter position on one world map | Works | Point (with a bearing) or ring (distance only), with uncertainty shown |
| Receiver position: Windows location | Works | Wi-Fi positioning, about ±90 m (the laptop has no GPS chip) |
| Receiver position: **ESP32 + GPS module** | Works end to end | Firmware `firmware/gps_bridge` flashed. The app reads it on COM5 at 115200. |
| End-to-end test | Passes | `python tests/test_pipeline.py` in `ui/` prints ALL PASSED |

**GPS note:** indoors the module saw 7 satellites but had **no position fix
yet**. Before the demo, test it near a window or outside. A first fix can take a few minutes.

**ESP32 wiring (breadboard):** GPS VCC→3.3V, GND→GND, TX→GPIO16, RX→GPIO17.
The old drone firmware is backed up in `firmware/backup/`. That folder is
not on GitHub, so keep it on the laptop.

## Waiting for the SDR: what to do when it arrives

The live-SDR code (`ui/sdr_live.py`) is written but has **never run on real
hardware**. Steps, in order:

1. **Install the driver.** Plug in the dongle. Run **Zadig**, pick
   "Bulk-In, Interface 0" (RTL2838), and install **WinUSB**. Then make
   `librtlsdr.dll` (from radioconda or the RTL-SDR Blog release) reachable on
   PATH, or put it in `ui/`.
2. **Check it outside the app.** Run `rtl_test` in the radioconda prompt. It
   should list the device.
3. **Check it in the app.** The SDR chip in the top bar should say
   "1 RTL-SDR device(s) ready".
4. **Scan live.** Use Analyse signal → 1. Live from SDR. Key a walkie-talkie
   (PMR446, 446.0–446.2 MHz) near the dongle. A signal should appear in the list.
5. **Record and analyse.** Pick the signal and record. The capture goes to
   `ui/captures/` and is analysed like a file (classification, audio).
6. **Calibrate the distance.** Put the walkie-talkie at a measured distance
   (for example 10 m), record it, and use "Calibrate from this signal". Keep
   the same receiver gain afterwards. Without calibration the app honestly
   says "distance unavailable".
7. **Field test.** Use the directional antenna to find the bearing (rotate it
   to the strongest signal), enter the bearing, and compare the map point
   with where the transmitter really is.

## Small things left

- [x] Merge the branch `pywebview-dashboard-gps` into `main` on GitHub
      (open a pull request, then Merge).
- [x] Delete `signal-processing/real_capture.dat.sigmf-meta` on the laptop.
      It has the wrong frequency (446.05 MHz) and a private position. It is
      git-ignored, so it never uploads.
- [ ] Get a GPS fix outdoors at least once before the defense.
- [ ] The ESP32 USB cable/port is noisy: upload firmware at 115200 baud
      only, and just retry if it fails.

## Honest limits (say these at the defense)

- Analog walkie-talkie voice is **demodulated**, not "decrypted": it is not
  encrypted. Digital radios (DMR/P25/TETRA) are reported as not decodable.
- One receiver gives **bearing + distance**, not exact multi-receiver
  triangulation. Distance from signal strength has real error (±6 dB fading
  is included in the uncertainty shown).
- Test files made by `ui/tools/make_test_capture.py` are **synthetic** and
  are labelled so in the app.

## How to run

```
cd C:\projects\translocator
.venv\Scripts\activate
cd ui
python app.py
```

More detail for developers is in `ui/CLAUDE.md`.
