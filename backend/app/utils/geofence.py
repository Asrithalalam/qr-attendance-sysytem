import math


EARTH_RADIUS_METRES = 6_371_000.0


def _validate_coordinates(latitude: float, longitude: float) -> None:
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        raise ValueError("Coordinates must be finite numbers")
    if not (-90.0 <= latitude <= 90.0):
        raise ValueError("Latitude must be between -90 and 90")
    if not (-180.0 <= longitude <= 180.0):
        raise ValueError("Longitude must be between -180 and 180")


def calculate_haversine_distance_metres(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Calculate the great-circle distance in metres between two GPS points."""
    _validate_coordinates(lat1, lon1)
    _validate_coordinates(lat2, lon2)

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    sin_half_phi = math.sin(delta_phi / 2.0)
    sin_half_lambda = math.sin(delta_lambda / 2.0)

    a = (
        sin_half_phi * sin_half_phi
        + math.cos(phi1) * math.cos(phi2) * sin_half_lambda * sin_half_lambda
    )
    # Clamp against minor floating-point overshoot beyond [0, 1]
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_METRES * c


def is_within_geofence(distance_metres: float, radius_metres: int | float) -> bool:
    """Return True if distance_metres is finite, non-negative, and <= radius_metres."""
    if not math.isfinite(distance_metres) or distance_metres < 0:
        raise ValueError("distance_metres must be a finite non-negative number")
    if not math.isfinite(radius_metres) or radius_metres <= 0:
        raise ValueError("radius_metres must be a finite positive number")
    return distance_metres <= radius_metres
