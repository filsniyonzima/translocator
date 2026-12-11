"""
Distance and position estimation for ONE receiver.

Distance (log-distance path-loss model, calibrated):
    P(d) = P_ref - 10 * n * log10(d / d_ref)
    =>  d = d_ref * 10 ** ((P_ref - P) / (10 * n))
P_ref is the power (dBFS) measured from the same kind of radio at a known
distance d_ref, WITH THE SAME RECEIVER AND GAIN. Without that calibration a
dBFS number cannot be turned into metres honestly, so we don't.

Position needs the receiver's real GPS position plus the bearing the
directional antenna was pointed at (strongest signal). Without a bearing a
single receiver only knows "somewhere on a ring", and we show the ring.

Every result carries an uncertainty range, because RSSI ranging is coarse:
shadowing (buildings, terrain, body) is typically several dB.
"""
import math

import regions
from geolocation import bearing_distance_to_latlon

SHADOWING_DB = 6.0      # typical log-normal shadowing std-dev outdoors
EXPONENT_SPREAD = 0.3   # uncertainty in the path-loss exponent
DEFAULT_BEARING_UNC = 15.0  # hand-rotated directional antenna, degrees


def fmt_m(m):
    return f"{m / 1000:.2f} km" if m >= 1000 else f"{m:.0f} m"


def estimate_distance(power_dbfs, cal):
    """cal: {ref_power_dbfs, ref_distance_m, path_loss_exponent}. Returns dict or None."""
    try:
        p_ref = float(cal["ref_power_dbfs"])
        d_ref = float(cal["ref_distance_m"])
        n = float(cal["path_loss_exponent"])
    except (KeyError, TypeError, ValueError):
        return None
    if d_ref <= 0 or n <= 0:
        return None

    def d(delta, exp):
        return d_ref * 10 ** (delta / (10 * exp))

    delta = p_ref - power_dbfs
    cands = [d(delta + s, n + e) for s in (-SHADOWING_DB, SHADOWING_DB)
             for e in (-EXPONENT_SPREAD, EXPONENT_SPREAD)]
    return {
        "distance_m": d(delta, n),
        "min_m": max(1.0, min(cands)),
        "max_m": max(cands),
        "model": "log-distance path loss",
        "ref_power_dbfs": p_ref, "ref_distance_m": d_ref, "path_loss_exponent": n,
        "shadowing_db": SHADOWING_DB,
    }


def _sector(lat, lon, bearing, unc, d_min, d_max, steps=16):
    pts = []
    for i in range(steps + 1):
        b = bearing - unc + 2 * unc * i / steps
        pts.append(bearing_distance_to_latlon(lat, lon, b, d_max))
    for i in range(steps + 1):
        b = bearing + unc - 2 * unc * i / steps
        pts.append(bearing_distance_to_latlon(lat, lon, b, d_min))
    return [[p[0], p[1]] for p in pts]


def locate(rx_lat, rx_lon, bearing_deg, bearing_unc_deg, dist):
    """
    Returns a dict the UI renders directly. 'status' is one of:
      no_receiver, no_distance, ring, point
    """
    res = {}
    if rx_lat is None or rx_lon is None:
        res.update(status="no_receiver",
                   message="Receiver position not provided, so the transmitter cannot be placed on a map.")
        return res
    res["receiver"] = {"lat": rx_lat, "lon": rx_lon, "area": regions.find(rx_lat, rx_lon)}
    if dist is None:
        res.update(status="no_distance",
                   message="No calibration for this receiver/gain, so distance can't be "
                           "computed honestly. Add a calibration to get distance and position.")
        return res
    res["distance"] = dist

    # One world map: a position is ALWAYS plotted. The named operating areas are
    # only used to label where it falls ("in Rubavu"), never to hide a result.
    if bearing_deg is None:
        res.update(status="ring", area=res["receiver"]["area"],
                   message="No antenna bearing given: the transmitter is somewhere on this ring, "
                           f"about {fmt_m(dist['distance_m'])} away (likely {fmt_m(dist['min_m'])} to "
                           f"{fmt_m(dist['max_m'])}).")
        return res

    unc = bearing_unc_deg if bearing_unc_deg is not None else DEFAULT_BEARING_UNC
    lat, lon = bearing_distance_to_latlon(rx_lat, rx_lon, bearing_deg, dist["distance_m"])
    res["estimate"] = {"lat": lat, "lon": lon, "bearing_deg": bearing_deg, "bearing_unc_deg": unc}
    res["area"] = regions.find(lat, lon)
    res["uncertainty_polygon"] = _sector(rx_lat, rx_lon, bearing_deg, unc, dist["min_m"], dist["max_m"])
    res["status"] = "point"
    res["message"] = "Estimated transmitter position (single receiver: bearing + RSSI distance)."
    return res
