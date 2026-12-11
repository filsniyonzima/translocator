# EMSO — RF Signal Detection and Bearing-Based Geolocation Tool

Final-year group project, University of Rwanda CST , CE-LEV 4.
Team: Fils Niyonzima, Abdul Sibo, Justine Irafasha. GitHub repo: translocator.
Defense is very near — prioritize working/demoable over polished.

## Scope (explicit — do not expand beyond this)

Receive-only detection of VHF/UHF walkie-talkie-band radio signals. No
jamming. The tool:
1. Estimates a transmitter's bearing (hand-rotated directional antenna + RSSI)
2. Estimates distance (RSSI path-loss model)
3. Combines bearing/distance with the receiver's own real GPS position to
   estimate the transmitter's geocoordinates
4. Classifies the signal type (AM/NBFM/Noise) via a trained ML model
5. AI/ML classification and show the band name

Hardware (RTL-SDR dongle, GPS module, ESP32, antenna) has not arrived yet,
so everything is being proven in software first, then will be wired to
real hardware when it ships. No real device has been used yet — all
"real" testing so far uses an actual downloaded VHF IQ capture file and
real GPS NMEA sentences, not simulations.

## Hard constraints — never violate these

- **No hardcoded signal lists.** Signal/peak detection must come from
  actually analyzing whatever IQ data is in a file or stream — never a
  fixed list of "known" transmitters or frequencies.
- **No hardcoded geographic bounding boxes.** Every coordinate the tool
  outputs must be derived only from real GPS positions and real
  measurements (bearing, RSSI) the user supplies — never a canned region.
  ONE world map (decided 2026-12-10): the map opens centred on the
  receiver's live position and every computed position is plotted,
  wherever it is. The 5 named areas (`regions/operating_areas.geojson`:
  Rubavu, Rusizi, Nyagatare, Bugesera, Uvira — real admin boundaries) are
  only an optional overlay + a label ("in Rubavu"). They never hide,
  generate or snap a position. (Their one real future use: pre-downloading
  map tiles for offline field use.)
- **No decryption claims.** Analog FM/AM walkie-talkie voice is demodulated
  to audio (it carries no encryption). Digital/encrypted radios
  (DMR/P25/TETRA) are reported as not decodable — never pretend otherwise.
- **Distance needs calibration.** dBFS → metres only via a calibration made
  with the same receiver and gain (reference power at a measured distance).
  No calibration → say "distance unavailable", never assume a Tx power.
- **No fake multi-node TDOA claims.** True time-difference-of-arrival
  geolocation needs GPS-disciplined, nanosecond-synced receiver clocks —
  out of scope. Only RSSI-based bearing/trilateration is implemented.
- **Honesty over impressiveness.** If a result can't be computed from real
  supplied data, say so (e.g. "bearing only, no distance given") rather
  than inventing a number. This has been a repeated, explicit instruction.
- RF (VHF/UHF) only. The earlier Wi-Fi scanning/locating demo was removed
  on purpose — do not re-add Wi-Fi features.

## Project layout

The app is a **pywebview** dashboard (Python backend + HTML/JS page in
WebView2). Run from `ui/`: `python app.py` (`--debug` for dev tools).
"Analyse signal" has two sources that share ONE pipeline:
1. Live from SDR — scan bands, operator picks a signal, it is recorded to
   `ui/captures/*.cf32` + `.sigmf-meta`, then analysed like a file.
2. Uploaded file — raw IQ (cf32/ci16/cu8/ci8) with SigMF metadata if
   present, otherwise the operator enters it (and can save it as SigMF).

- `app.py` — creates the window. `api.py` — every call the page makes
  (settings in `~/.emso/settings.json`).
- `web/` — `index.html`, `app.js` (UI only, no processing), `style.css`,
  `vendor/leaflet` (map library; tiles still need internet).
- `analysis.py` — the pipeline: spectrum → detect → channel → ML classify →
  demodulate → power → distance → position → area check.
- `dsp.py` — block spectra, peak detection vs the capture's own noise floor,
  channel extraction, NBFM/AM demod to WAV.
- `iq_io.py` — IQ read/write, SigMF meta (`emso:` extension keys for
  bearing, gain, calibration, synthetic flag).
- `locate.py` — calibrated log-distance ranging with uncertainty, single-
  receiver bearing+distance position, ring when no bearing, out-of-bounds.
- `regions.py` + `regions/` — operating areas, point-in-polygon.
- `sdr_live.py` — RTL-SDR scan/record (pyrtlsdr; fixed gain, never AGC).
- `gps_nmea.py` — GPS module (NMEA GGA/RMC over serial).
- `windows_location.py` — this computer's position via Windows Location
  (pywinrt). The dev laptop has NO GPS chip: Windows answers with Wi-Fi
  positioning (~90 m measured) or IP (km-level). Always show source +
  accuracy; >500 m is flagged too coarse. Receiver priority in `api.py`:
  GPS module → Windows location → typed position.
- `geolocation.py` — RSSI↔distance, trilateration, lat/lon↔local metres.
- `tools/make_test_capture.py` — SYNTHETIC test capture generator (always
  flagged synthetic in its metadata and in the UI).
- `tests/test_pipeline.py` — end-to-end test (synthetic cases + the real
  NOAA capture). `../ml/classifier.py` — model; the app trains on
  `build_channel_dataset()` / `extract_channel_features()`.
- The old PyQt5 app (`main.py`, `geomap.py`) was deleted; PyQt5 is no
  longer a dependency. Do not reintroduce it.

## Environment notes

- Primary dev environment is **Windows**, using a clean Python venv
  (NOT the radioconda/GNU Radio conda environment — keep those separate,
  mixing their Qt5 builds caused repeated crashes before).
- `python` vs `py` on Windows: `py` always ignores the active venv and
  jumps to system Python — if a package "is missing" despite being
  installed, check which one was run.
- GNU Radio / RTL-SDR driver work (when hardware arrives) belongs in the
  radioconda/GNU Radio environment, not the app venv.
- No API keys are needed (map uses OpenStreetMap/Esri tiles via Leaflet).
  Git history was checked (2026-12-07): no Google API key was ever committed.

## Current status

Software-proven (no hardware yet): pywebview dashboard, file pipeline
(detect/classify/demodulate/range/locate/area check), ESP32 NMEA/GPS
parsing in Wokwi. On the real NOAA capture (`signal-processing/
real_capture.dat`, 4 NBFM stations) all 4 are detected and classified NBFM.
GPS (2026-12-11): real NEO-6M-style GPS → ESP32 (`firmware/gps_bridge`,
PlatformIO, flashed on COM5) → app at 115200 baud WORKS end to end; the
app auto-reconnects to the saved port at start-up. The ESP32's previous
drone firmware is backed up (verified) in `firmware/backup/` (git-ignored).
The USB link to this ESP32 is noisy: uploads at 115200 only, retry on
"serial noise"/"Packet content transfer stopped".
Live SDR scan/record code exists but has NEVER run on hardware — test it
first when the RTL-SDR arrives. Real ranging accuracy is unproven until
field-calibrated (synthetic tests only prove the pipeline is consistent).
