import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from scripts import build_journeys
from scripts.update_performances import export


ROOT = Path(__file__).resolve().parents[1]
HOME = {
    "city": "Irving",
    "state": "Texas",
    "country": "USA",
    "latitude": 32.814,
    "longitude": -96.9489,
}


class FakeRouter:
    def __init__(self):
        self.calls = []

    def route(self, start, end):
        self.calls.append((start, end))
        return [start, [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2], end]


class FailingRouter:
    def route(self, start, end):
        raise build_journeys.RouteError("routing service unavailable")


def performance(ident, city, latitude, longitude, *, tour_id="", mode="",
                date="2027-01-01", state="Texas", country="USA"):
    return {
        "id": ident,
        "date": date,
        "artist": "Artist",
        "city": city,
        "state": state,
        "country": country,
        "latitude": latitude,
        "longitude": longitude,
        "travelMode": mode,
        "tourId": tour_id,
    }


def config():
    return {
        "homeBase": HOME,
        "drivingCities": ["Dallas"],
        "drivingState": "Texas",
        "drivingCountry": "USA",
    }


class BuildJourneysTests(unittest.TestCase):
    def build(self, performances, travel_config=None):
        return build_journeys.build_segments(
            performances, travel_config or config(), FakeRouter()
        )

    def test_current_data_has_expected_order_and_mode_counts(self):
        performances = json.loads((ROOT / "data/performances.json").read_text())
        router = FakeRouter()
        segments, skipped = build_journeys.build_segments(
            performances, json.loads((ROOT / "data/travel-config.json").read_text()),
            router,
        )
        self.assertEqual(skipped, [])
        self.assertEqual(
            [(segment["type"], segment["departure"]["city"],
              segment["arrival"]["city"], segment["transportMode"])
             for segment in segments],
            [
                ("travel", "Irving", "Charlotte", "fly"),
                ("performance", "Charlotte", "Charlotte", "none"),
                ("travel", "Charlotte", "Irving", "fly"),
                ("travel", "Irving", "Dallas", "drive"),
                ("performance", "Dallas", "Dallas", "none"),
                ("travel", "Dallas", "Irving", "drive"),
                ("travel", "Irving", "Anaheim", "fly"),
                ("performance", "Anaheim", "Anaheim", "none"),
                ("travel", "Anaheim", "Irving", "fly"),
                ("travel", "Irving", "Las Colinas", "drive"),
                ("performance", "Las Colinas", "Las Colinas", "none"),
                ("travel", "Las Colinas", "Irving", "drive"),
            ],
        )
        self.assertEqual(sum(s["transportMode"] == "drive" for s in segments), 4)
        self.assertEqual(sum(s["transportMode"] == "fly" for s in segments), 4)
        self.assertEqual(sum(s["type"] == "performance" for s in segments), 4)
        self.assertEqual(len(router.calls), 4)

    def test_independent_gigs_return_home_between_performances(self):
        first = performance("one", "Dallas", 32.7767, -96.797)
        second = performance("two", "Dallas", 32.78, -96.79, date="2027-01-02")
        segments, _ = self.build([first, second])
        travels = [segment for segment in segments if segment["type"] == "travel"]
        self.assertEqual(len(travels), 4)
        self.assertEqual(
            [(s["departure"]["city"], s["arrival"]["city"]) for s in travels],
            [("Irving", "Dallas"), ("Dallas", "Irving"),
             ("Irving", "Dallas"), ("Dallas", "Irving")],
        )

    def test_consecutive_matching_tour_id_uses_multiple_hops(self):
        first = performance("one", "Dallas", 32.7767, -96.797, tour_id="tour")
        second = performance(
            "two", "Fort Worth", 32.7555, -97.3308,
            tour_id="tour", date="2027-01-02",
        )
        segments, _ = self.build([first, second])
        travels = [segment for segment in segments if segment["type"] == "travel"]
        self.assertEqual(
            [(s["departure"]["city"], s["arrival"]["city"]) for s in travels],
            [("Irving", "Dallas"), ("Dallas", "Fort Worth"),
             ("Fort Worth", "Irving")],
        )
        self.assertEqual(travels[1]["performanceIds"], ["one", "two"])

    def test_different_tour_ids_return_home_between_groups(self):
        first = performance("one", "Dallas", 32.7767, -96.797, tour_id="A")
        second = performance(
            "two", "Fort Worth", 32.7555, -97.3308,
            tour_id="B", date="2027-01-02",
        )
        segments, _ = self.build([first, second])
        travels = [segment for segment in segments if segment["type"] == "travel"]
        self.assertEqual(
            [(s["departure"]["city"], s["arrival"]["city"]) for s in travels],
            [("Irving", "Dallas"), ("Dallas", "Irving"),
             ("Irving", "Fort Worth"), ("Fort Worth", "Irving")],
        )

    def test_identical_city_center_engagements_skip_intermediate_travel(self):
        first = performance("one", "Dallas", 32.7767, -96.797, tour_id="tour")
        second = performance(
            "two", "Dallas", 32.7767, -96.797,
            tour_id="tour", date="2027-01-02",
        )
        segments, _ = self.build([first, second])
        travels = [segment for segment in segments if segment["type"] == "travel"]
        self.assertEqual(
            [(s["departure"]["city"], s["arrival"]["city"]) for s in travels],
            [("Irving", "Dallas"), ("Dallas", "Irving")],
        )
        self.assertEqual(sum(s["type"] == "performance" for s in segments), 2)

    def test_aliases_overrides_and_same_coordinates(self):
        local = performance(
            "one", "dAlLaS", 32.7767, -96.797, state="TX", country="United States"
        )
        local_override = performance(
            "two", "Anaheim", 33.8366, -117.9143, mode="Drive",
            date="2027-01-02",
        )
        same_home = performance(
            "three", "Irving", HOME["latitude"], HOME["longitude"],
            date="2027-01-03",
        )
        us_alias = performance(
            "four", "dallas", 32.7767, -96.797,
            date="2027-01-04", state="tX", country="US", mode="Auto",
        )
        segments, _ = self.build([local, local_override, same_home, us_alias])
        modes = [s["transportMode"] for s in segments if s["type"] == "travel"]
        self.assertEqual(
            modes, ["drive", "drive", "drive", "drive", "drive", "drive"]
        )
        self.assertEqual(
            sum(s["type"] == "performance" for s in segments), 4
        )
        self.assertFalse(any(
            s["departure"]["city"] == "Irving"
            and s["arrival"]["city"] == "Irving"
            for s in segments if s["type"] == "travel"
        ))

    def test_invalid_coordinates_are_skipped_and_break_tours(self):
        first = performance("one", "Dallas", 32.7767, -96.797, tour_id="tour")
        missing = performance(
            "missing", "Dallas", None, None, tour_id="tour", date="2027-01-02"
        )
        last = performance(
            "three", "Fort Worth", 32.7555, -97.3308,
            tour_id="tour", date="2027-01-03",
        )
        segments, skipped = self.build([first, missing, last])
        travels = [segment for segment in segments if segment["type"] == "travel"]
        self.assertEqual(skipped, ["missing"])
        self.assertEqual(
            [(s["departure"]["city"], s["arrival"]["city"]) for s in travels],
            [("Irving", "Dallas"), ("Dallas", "Irving"),
             ("Irving", "Fort Worth"), ("Fort Worth", "Irving")],
        )

    def test_empty_performance_list_is_empty(self):
        segments, skipped = self.build([])
        self.assertEqual(segments, [])
        self.assertEqual(skipped, [])

    def test_road_failure_requires_explicit_labeled_fallback(self):
        show = performance("one", "Dallas", 32.7767, -96.797)
        with self.assertRaises(build_journeys.RouteError):
            build_journeys.build_segments([show], config(), FailingRouter())
        with patch("sys.stderr") as stderr:
            segments, _ = build_journeys.build_segments(
                [show], config(), FailingRouter(), allow_fallback=True
            )
        drive = next(segment for segment in segments if segment["type"] == "travel")
        self.assertEqual(drive["routeSource"], "illustrative-fallback")
        warning = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("not a road route", warning)

    def test_successful_routes_are_cached_per_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "routes.json"
            def response_for(coords):
                response = unittest.mock.MagicMock()
                route = {
                    "code": "Ok",
                    "routes": [{"geometry": {"coordinates": coords}}],
                }
                response.__enter__.return_value.read.return_value = json.dumps(route).encode()
                return response

            forward_geometry = [[-96.9, 32.8], [-96.8, 32.7]]
            reverse_geometry = [[-96.8, 32.7], [-96.9, 32.8]]
            with patch(
                "scripts.build_journeys.urlopen",
                side_effect=[response_for(forward_geometry),
                             response_for(reverse_geometry)],
            ) as request:
                router = build_journeys.RoadRouter(
                    {"baseUrl": "https://router.example", "profile": "driving"},
                    cache_path,
                )
                forward = router.route([32.8, -96.9], [32.7, -96.8])
                router.save()
                cached_router = build_journeys.RoadRouter(
                    {"baseUrl": "https://router.example", "profile": "driving"},
                    cache_path,
                )
                self.assertEqual(
                    cached_router.route([32.8, -96.9], [32.7, -96.8]), forward
                )
                self.assertEqual(request.call_count, 1)
                reverse = cached_router.route([32.7, -96.8], [32.8, -96.9])
                self.assertEqual(forward, [[32.8, -96.9], [32.7, -96.8]])
                self.assertEqual(reverse, [[32.7, -96.8], [32.8, -96.9]])
                self.assertEqual(request.call_count, 2)
                self.assertTrue(cache_path.exists())


class PerformanceExportTests(unittest.TestCase):
    def test_optional_excel_columns_export_blank_defaults_and_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tracker.xlsx"
            workbook = Workbook()
            performances = workbook.active
            performances.title = "Performances"
            performances.append([
                "Performance ID", "Date", "Artist", "Event", "Venue", "City",
                "State", "Country", "Type", "Role", "Status", "Public",
                "Event URL", "Latitude", "Longitude", "Travel Mode", "Tour ID",
            ])
            performances.append([
                "one", date(2027, 1, 1), "Artist", "Event", "Venue", "Dallas",
                "Texas", "USA", "Touring", "Bassist", "Scheduled", "Yes",
                "", 32.7767, -96.797, "", "",
            ])
            performances.append([
                "two", date(2027, 1, 2), "Artist", "Event", "Venue", "Anaheim",
                "California", "USA", "Touring", "Bassist", "Scheduled", "Yes",
                "", 33.8366, -117.9143, "Fly", "Tour A",
            ])
            locations = workbook.create_sheet("Locations")
            locations.append(["City", "State", "Country", "Latitude", "Longitude"])
            workbook.save(path)
            exported = export(path)
        self.assertEqual(exported[0]["travelMode"], "")
        self.assertEqual(exported[0]["tourId"], "")
        self.assertEqual(exported[1]["travelMode"], "Fly")
        self.assertEqual(exported[1]["tourId"], "Tour A")
        self.assertIn("eventUrl", exported[0])
        self.assertIn("latitude", exported[0])

    def test_missing_optional_excel_columns_export_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tracker.xlsx"
            workbook = Workbook()
            performances = workbook.active
            performances.title = "Performances"
            performances.append([
                "Performance ID", "Date", "Artist", "Event", "Venue", "City",
                "State", "Country", "Type", "Role", "Status", "Public",
                "Event URL", "Latitude", "Longitude",
            ])
            performances.append([
                "one", date(2027, 1, 1), "Artist", "Event", "Venue", "Dallas",
                "Texas", "USA", "Touring", "Bassist", "Scheduled", "Yes",
                "", 32.7767, -96.797,
            ])
            locations = workbook.create_sheet("Locations")
            locations.append(["City", "State", "Country", "Latitude", "Longitude"])
            workbook.save(path)
            exported = export(path)
        self.assertEqual(exported[0]["travelMode"], "")
        self.assertEqual(exported[0]["tourId"], "")


if __name__ == "__main__":
    unittest.main()
