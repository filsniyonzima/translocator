"""
RSSI-based geolocation core.
Converts signal strength (dBm) to an estimated distance, then combines
3+ (position, distance) readings to estimate the transmitter's location
via linear-algebra trilateration (no scipy needed, just numpy).

Works on the receiver's real GPS position and the RF transmitter's RSSI
(VHF/UHF), converted to local meters for the math.
"""
import math
import numpy as np


def rssi_to_distance(rssi_dbm, rssi_ref_at_1m=-40, path_loss_exponent=2.7):
    """
    Log-distance path loss model: converts a signal strength reading into
    an estimated distance in meters.

    rssi_ref_at_1m: the signal strength you'd measure exactly 1 meter from
        the source. -40 dBm is only a starting default; calibrate it by
        standing exactly 1m from the transmitter and reading its RSSI.
    path_loss_exponent: how fast signal fades with distance.
        ~2.0 = free space/outdoors, ~2.7-3.5 = indoors with walls/furniture.
    """
    return 10 ** ((rssi_ref_at_1m - rssi_dbm) / (10 * path_loss_exponent))


def trilaterate(points):
    """
    points: list of (x, y, distance) tuples, at least 3 required.
    Returns (x_est, y_est) -- the estimated transmitter location.

    Uses the standard linearized trilateration method: subtract the last
    point's circle equation from every other point's circle equation to
    cancel the squared terms, producing a linear system solved by least
    squares (robust even with imperfect/noisy distance estimates).
    """
    if len(points) < 3:
        raise ValueError("Need at least 3 points to trilaterate.")

    xN, yN, dN = points[-1]
    A = []
    b = []
    for (xi, yi, di) in points[:-1]:
        A.append([2 * (xN - xi), 2 * (yN - yi)])
        b.append((di**2 - dN**2) + (xN**2 - xi**2) + (yN**2 - yi**2))

    A = np.array(A)
    b = np.array(b)
    solution, *_ = np.linalg.lstsq(A, b, rcond=None)
    return float(solution[0]), float(solution[1])


def local_to_latlon(origin_lat, origin_lon, x, y):
    """
    Converts a local (x, y) offset in meters -- measured from an origin point --
    into real latitude/longitude. Uses a flat-earth approximation, which is
    accurate to within centimeters at room/building scale (this breaks down
    over many kilometers, but is perfect for our use case).

    x = east-west offset in meters (positive = east)
    y = north-south offset in meters (positive = north)
    """
    meters_per_degree_lat = 111320.0
    meters_per_degree_lon = 111320.0 * math.cos(math.radians(origin_lat))

    lat = origin_lat + (y / meters_per_degree_lat)
    lon = origin_lon + (x / meters_per_degree_lon)
    return lat, lon


def latlon_to_local(origin_lat, origin_lon, lat, lon):
    """
    The reverse of local_to_latlon(): converts a real GPS point into a local
    (x, y) meter offset from an origin point. Needed so that several real
    receiver GPS fixes (one per capture) can be fed into trilaterate(),
    which works in flat local meters, not lat/lon degrees.
    """
    meters_per_degree_lat = 111320.0
    meters_per_degree_lon = 111320.0 * math.cos(math.radians(origin_lat))

    y = (lat - origin_lat) * meters_per_degree_lat
    x = (lon - origin_lon) * meters_per_degree_lon
    return x, y


def bearing_distance_to_latlon(origin_lat, origin_lon, bearing_deg, distance_m):
    """
    Single-receiver estimate: given the receiver's real GPS position, a
    bearing in degrees (0=North, 90=East, measured by hand-rotating the
    directional antenna to the strongest signal), and a distance estimate
    in meters, returns the estimated transmitter lat/lon.

    This is the "one receiver only" path -- less precise than multi-point
    trilateration, but it's what the hardware can produce standing in one
    spot, which is the realistic field case.
    """
    bearing_rad = math.radians(bearing_deg)
    x = distance_m * math.sin(bearing_rad)   # east component
    y = distance_m * math.cos(bearing_rad)   # north component
    return local_to_latlon(origin_lat, origin_lon, x, y)


if __name__ == "__main__":
    # Quick self-test with made-up numbers: a transmitter actually at (5, 5)
    test_points = [
        (0, 0, 7.07),
        (10, 0, 7.07),
        (0, 10, 7.07),
    ]
    est = trilaterate(test_points)
    print(f"Test trilateration result: {est} (should be close to (5.0, 5.0))")

    # Round-trip test: local_to_latlon then latlon_to_local should cancel out.
    origin = (-1.9441, 30.0619)  # Kigali, as an arbitrary real-world origin
    lat2, lon2 = local_to_latlon(origin[0], origin[1], x=120.0, y=-45.0)
    x2, y2 = latlon_to_local(origin[0], origin[1], lat2, lon2)
    print(f"Round-trip test: expected (120.0, -45.0), got ({x2:.3f}, {y2:.3f})")

    # Single-receiver bearing+distance test.
    est_lat, est_lon = bearing_distance_to_latlon(origin[0], origin[1], bearing_deg=45, distance_m=200)
    print(f"Bearing-only estimate from one receiver: ({est_lat:.6f}, {est_lon:.6f})")
