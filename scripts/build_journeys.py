"""Build the map itinerary and cache OSRM-compatible driving routes."""

import argparse
import json
import math
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PERFORMANCES = ROOT / "data" / "performances.json"
DEFAULT_CONFIG = ROOT / "data" / "travel-config.json"
DEFAULT_OUTPUT = ROOT / "data" / "journeys.json"


class RouteError(RuntimeError):
    """A road route could not be retrieved or validated."""


def read_json(path):
    with Path(path).open(encoding="utf-8") as source:
        return json.load(source)


def valid_point(latitude, longitude):
    return (
        isinstance(latitude, (int, float))
        and not isinstance(latitude, bool)
        and isinstance(longitude, (int, float))
        and not isinstance(longitude, bool)
        and math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def point_for(record):
    latitude = record.get("latitude")
    longitude = record.get("longitude")
    return [latitude, longitude] if valid_point(latitude, longitude) else None


def canonical_state(value):
    value = str(value or "").strip().casefold()
    return "texas" if value in {"texas", "tx"} else value


def canonical_country(value):
    value = str(value or "").strip().casefold()
    if value in {"usa", "us", "united states", "united states of america"}:
        return "usa"
    return value


def is_local_destination(performance, config):
    city = str(performance.get("city") or "").strip().casefold()
    cities = {
        str(value).strip().casefold()
        for value in config.get("drivingCities", [])
        if str(value).strip()
    }
    return (
        city in cities
        and canonical_state(performance.get("state"))
        == canonical_state(config.get("drivingState", "Texas"))
        and canonical_country(performance.get("country"))
        == canonical_country(config.get("drivingCountry", "USA"))
    )


def travel_mode(performance, config):
    override = str(performance.get("travelMode") or "").strip().casefold()
    if override in {"", "auto"}:
        return "drive" if is_local_destination(performance, config) else "fly"
    if override in {"drive", "fly"}:
        return override
    raise ValueError(
        f"Performance {performance.get('id', '(unknown)')}: "
        "Travel Mode must be Auto, Drive, or Fly"
    )


def _cache_key(base_url, profile, start, end):
    return "|".join(
        [
            base_url,
            profile,
            *(f"{value:.5f}" for point in (start, end) for value in point),
        ]
    )


def _valid_geometry(coordinates):
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    points = []
    for coordinate in coordinates:
        if (
            not isinstance(coordinate, list)
            or len(coordinate) < 2
            or not valid_point(coordinate[1], coordinate[0])
        ):
            return None
        points.append([coordinate[1], coordinate[0]])
    return points


class RoadRouter:
    def __init__(self, settings, cache_path):
        self.base_url = str(settings.get("baseUrl", "")).rstrip("/")
        self.profile = str(settings.get("profile", "driving")).strip()
        self.timeout = float(settings.get("timeoutSeconds", 15))
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError("routing.baseUrl must be an HTTP(S) URL")
        if not self.profile or self.timeout <= 0:
            raise ValueError("routing profile and timeoutSeconds must be valid")
        self.cache_path = Path(cache_path)
        self.cache = read_json(self.cache_path) if self.cache_path.exists() else {}
        if not isinstance(self.cache, dict):
            raise ValueError(f"Route cache must contain a JSON object: {self.cache_path}")
        self.changed = False

    def route(self, start, end):
        direct_key = _cache_key(self.base_url, self.profile, start, end)
        if direct_key in self.cache:
            return self._cached_geometry(direct_key)

        coordinates = ";".join(
            f"{longitude:.6f},{latitude:.6f}"
            for latitude, longitude in (start, end)
        )
        url = (
            f"{self.base_url}/route/v1/{quote(self.profile, safe='')}/"
            f"{coordinates}?overview=full&geometries=geojson&steps=false"
        )
        request = Request(url, headers={"User-Agent": "RickyOnBass-Website/0.4.2"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RouteError(f"request to {self.base_url} failed: {error}") from error

        if not isinstance(payload, dict) or payload.get("code") != "Ok":
            raise RouteError(
                f"service returned an invalid response: "
                f"{payload.get('message', payload.get('code', 'unknown error')) if isinstance(payload, dict) else 'invalid JSON'}"
            )
        routes = payload.get("routes")
        geometry = (
            routes[0].get("geometry", {}).get("coordinates")
            if isinstance(routes, list) and routes and isinstance(routes[0], dict)
            else None
        )
        points = _valid_geometry(geometry)
        if points is None:
            raise RouteError("service response did not contain valid road geometry")

        self.cache[direct_key] = [[point[1], point[0]] for point in points]
        self.changed = True
        return points

    def _cached_geometry(self, key):
        points = _valid_geometry(self.cache[key])
        if points is None:
            raise RouteError(f"cached road geometry is invalid: {self.cache_path}")
        return points

    def save(self):
        if not self.changed:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.cache, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(self.cache_path)


def _location(record):
    return {
        "city": record.get("city", ""),
        "state": record.get("state", ""),
        "country": record.get("country", ""),
        "latitude": record["latitude"],
        "longitude": record["longitude"],
    }


def _home_location(home):
    return {
        "city": home["city"],
        "state": home.get("state", ""),
        "country": home.get("country", ""),
        "latitude": home["latitude"],
        "longitude": home["longitude"],
    }


def build_segments(performances, config, router, allow_fallback=False):
    home = config.get("homeBase")
    if not isinstance(home, dict) or not valid_point(
        home.get("latitude"), home.get("longitude")
    ):
        raise ValueError("travel-config.json must define a valid homeBase")

    home_point = [home["latitude"], home["longitude"]]
    home_location = _home_location(home)
    valid_performances = []
    skipped = []
    seen_ids = set()
    for performance in sorted(
        performances, key=lambda row: (str(row.get("date", "")), str(row.get("id", "")))
    ):
        point = point_for(performance)
        if point is None:
            skipped.append(str(performance.get("id") or "(missing id)"))
            valid_performances.append(None)
            continue
        ident = str(performance.get("id") or "").strip()
        if not ident or ident in seen_ids:
            raise ValueError(f"Performance has a missing or duplicate ID: {ident!r}")
        seen_ids.add(ident)
        valid_performances.append((performance, point))

    segments = []
    travel_number = 0

    def add_travel(start_location, end_location, start_point, end_point, mode,
                   performance, from_performance_id=None, returning=False):
        nonlocal travel_number
        if start_point == end_point:
            return
        route_source = "direct-flight"
        if mode == "drive":
            try:
                geometry = router.route(start_point, end_point)
                route_source = "osrm"
            except RouteError as error:
                if not allow_fallback:
                    raise RouteError(
                        f"{start_location['city']} to {end_location['city']}: {error}"
                    ) from error
                print(
                    f"WARNING: {start_location['city']} to {end_location['city']}: "
                    f"{error}; using illustrative straight-line fallback (not a road route).",
                    file=sys.stderr,
                )
                geometry = [start_point, end_point]
                route_source = "illustrative-fallback"
        else:
            geometry = [start_point, end_point]

        travel_number += 1
        associated = [performance["id"]]
        if from_performance_id:
            associated.insert(0, from_performance_id)
        segments.append(
            {
                "id": f"travel-{travel_number:04d}",
                "type": "travel",
                "performanceId": performance["id"],
                "performanceIds": associated,
                "fromPerformanceId": from_performance_id,
                "tourId": str(performance.get("tourId") or "").strip(),
                "departure": start_location,
                "arrival": end_location,
                "transportMode": mode,
                "isReturnHome": returning,
                "routeCoordinates": geometry,
                "routeSource": route_source,
            }
        )

    groups = []
    active_tour_id = None
    active_group = []

    def finish_group():
        nonlocal active_tour_id, active_group
        if active_group:
            groups.append((active_tour_id or "", active_group))
        active_tour_id = None
        active_group = []

    for entry in valid_performances:
        if entry is None:
            finish_group()
            continue
        performance, point = entry
        tour_id = str(performance.get("tourId") or "").strip()
        if not tour_id or (active_group and active_tour_id != tour_id):
            finish_group()
        active_tour_id = tour_id
        active_group.append((performance, point))
    finish_group()

    for tour_id, group in groups:
        current_point = home_point
        current_location = home_location
        previous_id = None
        final_mode = None
        for performance, point in group:
            mode = travel_mode(performance, config)
            destination = _location(performance)
            add_travel(
                current_location,
                destination,
                current_point,
                point,
                mode,
                performance,
                from_performance_id=previous_id,
            )
            segments.append(
                {
                    "id": f"performance-{performance['id']}",
                    "type": "performance",
                    "performanceId": performance["id"],
                    "performanceIds": [performance["id"]],
                    "tourId": tour_id,
                    "departure": destination,
                    "arrival": destination,
                    "transportMode": "none",
                    "isReturnHome": False,
                    "routeCoordinates": [],
                    "routeSource": "not-applicable",
                }
            )
            current_point = point
            current_location = destination
            previous_id = performance["id"]
            final_mode = mode

        if current_point != home_point:
            final_performance = group[-1][0]
            add_travel(
                current_location,
                home_location,
                current_point,
                home_point,
                final_mode,
                final_performance,
                from_performance_id=final_performance["id"] if len(group) > 1 else None,
                returning=True,
            )

    return segments, skipped


def build(performance_path=DEFAULT_PERFORMANCES, config_path=DEFAULT_CONFIG,
          output_path=DEFAULT_OUTPUT, cache_path=None, allow_fallback=False):
    performances = read_json(performance_path)
    config = read_json(config_path)
    if not isinstance(performances, list):
        raise ValueError("performances.json must contain a JSON array")
    if not isinstance(config, dict):
        raise ValueError("travel-config.json must contain a JSON object")
    routing = config.get("routing", {})
    if not isinstance(routing, dict):
        raise ValueError("travel-config.json routing must be an object")
    cache = Path(cache_path) if cache_path else ROOT / routing.get(
        "cacheFile", "data/.route-cache.json"
    )
    router = RoadRouter(routing, cache)
    try:
        segments, skipped = build_segments(
            performances, config, router, allow_fallback
        )
    finally:
        router.save()

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(segments, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    temporary.replace(destination)
    return segments, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--performances", type=Path, default=DEFAULT_PERFORMANCES)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache", type=Path)
    parser.add_argument(
        "--allow-illustrative-fallback",
        action="store_true",
        help="On routing failure, use a labeled straight-line illustration for drives.",
    )
    arguments = parser.parse_args()
    try:
        segments, skipped = build(
            arguments.performances,
            arguments.config,
            arguments.output,
            arguments.cache,
            arguments.allow_illustrative_fallback,
        )
    except (OSError, json.JSONDecodeError, ValueError, RouteError) as error:
        parser.exit(1, f"Journey build failed: {error}\n")
    if skipped:
        print(
            "Skipped performances missing valid coordinates: " + ", ".join(skipped),
            file=sys.stderr,
        )
    travel_count = sum(segment["type"] == "travel" for segment in segments)
    performance_count = sum(segment["type"] == "performance" for segment in segments)
    print(
        f"Built {len(segments)} journey segments "
        f"({performance_count} performances, {travel_count} travel legs) "
        f"to {arguments.output}"
    )


if __name__ == "__main__":
    main()
