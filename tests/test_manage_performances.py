import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

from scripts import manage_performances
from scripts.update_performances import export


ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT / "data" / "RickyOnBass_Performance_Tracker.xlsx"
CONFIG = ROOT / "data" / "travel-config.json"
PERFORMANCES = ROOT / "data" / "performances.json"
JOURNEYS = ROOT / "data" / "journeys.json"
MANAGER = ROOT / "scripts" / "manage_performances.py"


def performance(**overrides):
    record = {
        "date": "2027-02-01",
        "artist": "Test Artist",
        "event": "Test Engagement",
        "venue": "Test Venue",
        "city": "Dallas",
        "state": "TX",
        "country": "US",
        "type": "Touring",
        "role": "Bassist",
        "status": "Scheduled",
        "public": "Yes",
        "latitude": 32.7767,
        "longitude": -96.797,
    }
    record.update(overrides)
    return record


class PerformanceManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.directory = Path(self.temp_dir.name)
        self.workbook = self.directory / "tracker.xlsx"
        shutil.copy2(MASTER, self.workbook)
        self.cache = self.directory / "geocode-cache.json"

    def run_cli(self, *arguments):
        return subprocess.run(
            [
                sys.executable, str(MANAGER), *arguments,
                "--workbook", str(self.workbook),
                "--config", str(CONFIG),
                "--geocode-cache", str(self.cache),
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )

    def add_record(self, record, *flags):
        return self.run_cli(
            "add", "--data", json.dumps(record), *flags
        )

    def workbook_records(self):
        workbook = load_workbook(self.workbook, data_only=False)
        sheet = workbook["Performances"]
        headers = [cell.value for cell in sheet[1]]
        records = [
            dict(zip(headers, row))
            for row in sheet.iter_rows(min_row=2, values_only=True)
            if any(value is not None for value in row)
        ]
        workbook.close()
        return records

    def remove_optional_columns(self):
        workbook = load_workbook(self.workbook)
        sheet = workbook["Performances"]
        table = sheet.tables["tblPerformances"]
        table.ref = "A1:P1001"
        if table.autoFilter is not None:
            table.autoFilter.ref = table.ref
        del table.tableColumns[16:]
        for row in range(1, 1002):
            sheet.cell(row, 17).value = None
            sheet.cell(row, 18).value = None
        sheet.data_validations.dataValidation = [
            validation
            for validation in sheet.data_validations.dataValidation
            if not any(
                cell_range.min_col <= 17 <= cell_range.max_col
                for cell_range in validation.sqref.ranges
            )
        ]
        workbook.save(self.workbook)
        workbook.close()

    def remove_festival_dropdown_option(self):
        workbook = load_workbook(self.workbook)
        sheet = workbook["Performances"]
        type_column = next(
            cell.column for cell in sheet[1] if cell.value == "Type"
        )
        for validation in sheet.data_validations.dataValidation:
            if (
                validation.type == "list"
                and any(
                    cell_range.min_col <= type_column <= cell_range.max_col
                    and cell_range.min_row <= 2 <= cell_range.max_row
                    for cell_range in validation.sqref.ranges
                )
                and validation.formula1
                and "Festival" in validation.formula1
            ):
                validation.formula1 = validation.formula1.replace(
                    ",Festival", ""
                )
        workbook.save(self.workbook)
        workbook.close()

    def test_add_assigns_stable_existing_ids_and_preserves_workbook_structures(self):
        self.remove_optional_columns()
        before = load_workbook(self.workbook, data_only=False)
        expected_sheets = before.sheetnames
        expected_dashboard_formula = before["Dashboard"]["B4"].value
        expected_existing_style = before["Performances"]["C2"].style_id
        expected_artist_table = before["Artists"].tables["tblArtists"].ref
        before.close()

        result = self.add_record(performance(), "--apply")

        self.assertEqual(result.returncode, 0, result.stderr)
        workbook = load_workbook(self.workbook, data_only=False)
        sheet = workbook["Performances"]
        table = sheet.tables["tblPerformances"]
        headers = [sheet.cell(1, column).value for column in range(1, 19)]
        self.assertEqual(workbook.sheetnames, expected_sheets)
        self.assertEqual(sheet["C2"].style_id, expected_existing_style)
        self.assertEqual(workbook["Dashboard"]["B4"].value, expected_dashboard_formula)
        self.assertEqual(workbook["Artists"].tables["tblArtists"].ref, expected_artist_table)
        self.assertEqual(table.ref, "A1:R1001")
        self.assertEqual(len(table.tableColumns), 18)
        self.assertEqual(headers[-2:], ["Travel Mode", "Tour ID"])
        self.assertEqual(len(sheet.data_validations.dataValidation), 8)

        expected_ids = {record["id"] for record in json.loads(PERFORMANCES.read_text())}
        rows = [
            [sheet.cell(row, column).value for column in range(1, 19)]
            for row in range(2, sheet.max_row + 1)
            if sheet.cell(row, 2).value is not None
        ]
        self.assertTrue(expected_ids.issubset({row[0] for row in rows}))
        new_record = next(row for row in rows if row[2] == "Test Artist")
        self.assertTrue(new_record[0].startswith("ROB-"))
        self.assertIsNone(new_record[16])
        self.assertIsNone(new_record[17])
        workbook.close()

    def test_dry_run_leaves_workbook_bytes_unchanged(self):
        original = self.workbook.read_bytes()
        result = self.add_record(performance())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DRY RUN", result.stdout)
        self.assertIn("Drive", result.stdout)
        self.assertEqual(self.workbook.read_bytes(), original)

    def test_optional_columns_never_overwrite_data_outside_the_table(self):
        self.remove_optional_columns()
        workbook = load_workbook(self.workbook)
        workbook["Performances"]["Q1"] = "Existing unrelated data"
        workbook.save(self.workbook)
        workbook.close()
        original = self.workbook.read_bytes()

        result = self.add_record(performance(), "--apply")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Cannot add optional performance columns", result.stderr)
        self.assertEqual(self.workbook.read_bytes(), original)

    def test_approved_festival_type_extends_dropdown_only_when_applied(self):
        self.remove_festival_dropdown_option()
        record = performance(date="2028-07-04", event="Festival Dropdown Test",
                             venue="Test Venue", city="Dallas",
                             state="Texas", country="USA",
                             type="Festival", artist="Test Festival Artist")
        original = self.workbook.read_bytes()

        preview = self.add_record(record)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn(
            "Type dropdown additions: Festival (preview only; workbook unchanged)",
            preview.stdout,
        )
        self.assertEqual(self.workbook.read_bytes(), original)

        applied = self.add_record(record, "--apply")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn("Type dropdown additions: Festival", applied.stdout)
        workbook = load_workbook(self.workbook, data_only=False)
        sheet = workbook["Performances"]
        type_column = next(
            cell.column for cell in sheet[1] if cell.value == "Type"
        )
        new_row = next(
            row for row in range(2, sheet.max_row + 1)
            if sheet.cell(row, 3).value == "Test Festival Artist"
        )
        self.assertEqual(sheet.cell(new_row, type_column).value, "Festival")
        formula = next(
            validation.formula1
            for validation in sheet.data_validations.dataValidation
            if validation.type == "list"
            and any(
                cell_range.min_col <= type_column <= cell_range.max_col
                and cell_range.min_row <= new_row <= cell_range.max_row
                for cell_range in validation.sqref.ranges
            )
        )
        self.assertEqual(
            formula, '"Touring,Studio,Worship,Private Event,Festival"'
        )
        workbook.close()

    def test_update_preserves_id_and_does_not_treat_equal_excel_date_as_changed(self):
        existing_id = "ROB-52b58ce8ce5abb95"
        result = self.run_cli(
            "update", existing_id, "--data",
            json.dumps({"date": "2027-01-15", "event": "Tabu Jazz Anniversary"}),
            "--apply",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.workbook_records()
        updated = next(row for row in rows if row["Performance ID"] == existing_id)
        self.assertEqual(updated["Event"], "Tabu Jazz Anniversary")
        self.assertEqual(updated["Date"].date(), datetime(2027, 1, 15).date())
        self.assertIn("Fields to update: Event", result.stdout)
        self.assertNotIn("Fields to update: Date,", result.stdout)

    def test_duplicate_is_flagged_and_not_written_without_approval(self):
        original = self.workbook.read_bytes()
        record = performance(
            date="2027-01-15",
            artist="Aura Band",
            event="Tabu Jazz",
            venue="Tabu Bacari Noona",
            city="Dallas",
            state="Texas",
            country="USA",
            type="Private Event",
            role="Bassist",
            latitude=32.7767,
            longitude=-96.797,
        )
        result = self.add_record(record, "--apply")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("POTENTIAL DUPLICATE", result.stdout)
        self.assertIn("require review", result.stderr)
        self.assertEqual(self.workbook.read_bytes(), original)

    def test_invalid_date_and_unresolved_coordinates_are_rejected(self):
        original = self.workbook.read_bytes()
        invalid_date = self.add_record(performance(date="February 1st"))
        self.assertNotEqual(invalid_date.returncode, 0)
        self.assertIn("Invalid Date", invalid_date.stderr)

        unknown_city = self.add_record(
            performance(city="Unlisted City", state="Oregon", country="USA",
                        latitude=None, longitude=None)
        )
        self.assertNotEqual(unknown_city.returncode, 0)
        self.assertIn("could not be resolved", unknown_city.stderr)
        self.assertEqual(self.workbook.read_bytes(), original)

    def test_bulk_import_accepts_empty_optional_fields_and_filters_nonpublic_or_cancelled(self):
        payload = {
            "performances": [
                performance(
                    date="2027-02-02",
                    event="Cancelled Engagement",
                    status="Cancelled",
                ),
                performance(
                    date="2027-02-03",
                    event="Private Engagement",
                    city="Anaheim",
                    state="California",
                    public="No",
                    latitude=33.8366,
                    longitude=-117.9143,
                ),
            ]
        }
        input_file = self.directory / "import.json"
        input_file.write_text(json.dumps(payload), encoding="utf-8")
        result = self.run_cli("import", "--file", str(input_file), "--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        imported = [
            row for row in self.workbook_records()
            if row.get("Event") in {"Cancelled Engagement", "Private Engagement"}
        ]
        self.assertEqual(len(imported), 2)
        self.assertTrue(all(row["Travel Mode"] is None for row in imported))
        self.assertTrue(all(row["Tour ID"] is None for row in imported))

        output = self.directory / "performances.json"
        exported = export(self.workbook)
        output.write_text(json.dumps(exported), encoding="utf-8")
        self.assertEqual(len(exported), len(json.loads(PERFORMANCES.read_text())))
        self.assertFalse(any(
            row["event"] in {"Cancelled Engagement", "Private Engagement"}
            for row in exported
        ))

    def test_list_search_and_public_filter_work(self):
        listing = self.run_cli("list", "--public", "Yes")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("Aura Band", listing.stdout)
        search = self.run_cli("search", "Anaheim")
        self.assertEqual(search.returncode, 0, search.stderr)
        self.assertIn("Sally Renee", search.stdout)

    def test_travel_mode_aliases_overrides_and_tour_id_previews(self):
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        local = {"City": "dAlLaS", "State": "tX", "Country": "United States"}
        flight = {"City": "Austin", "State": "Texas", "Country": "USA"}
        forced_drive = {
            **flight,
            "Travel Mode": "Drive",
        }
        self.assertEqual(manage_performances._travel_mode(local, config), "drive")
        self.assertEqual(manage_performances._travel_mode(flight, config), "fly")
        self.assertEqual(manage_performances._travel_mode(forced_drive, config), "drive")

        candidate = {
            "Date": "2027-02-01",
            "City": "Dallas",
            "State": "Texas",
            "Country": "USA",
            "Tour ID": "Tour A",
            "Status": "Scheduled",
            "Public": "Yes",
        }
        same_tour = {**candidate, "Date": "2027-01-31"}
        other_tour = {**same_tour, "Tour ID": "Tour B"}
        self.assertIn(
            "multiple-hop",
            manage_performances._travel_preview(candidate, [same_tour], config),
        )
        self.assertIn(
            "no adjacent matching Tour ID",
            manage_performances._travel_preview(candidate, [other_tour], config),
        )

    def test_failed_publish_conversion_preserves_existing_generated_files(self):
        performances_path = self.directory / "performances.json"
        journeys_path = self.directory / "journeys.json"
        performances_path.write_text('[{"old": true}]', encoding="utf-8")
        journeys_path.write_text('[{"old": true}]', encoding="utf-8")
        old_performances = performances_path.read_bytes()
        old_journeys = journeys_path.read_bytes()

        def fail_first_step(command, **_kwargs):
            return subprocess.CompletedProcess(
                command, 1, stdout="", stderr="simulated exporter failure"
            )

        with self.assertRaises(manage_performances.ManageError) as error:
            manage_performances.publish_workbook(
                self.workbook,
                CONFIG,
                performances_path,
                journeys_path,
                runner=fail_first_step,
            )
        self.assertIn("simulated exporter failure", str(error.exception))
        self.assertEqual(performances_path.read_bytes(), old_performances)
        self.assertEqual(journeys_path.read_bytes(), old_journeys)

    def test_failed_itinerary_build_does_not_publish_staged_performance_export(self):
        performances_path = self.directory / "performances.json"
        journeys_path = self.directory / "journeys.json"
        performances_path.write_text('[{"old": true}]', encoding="utf-8")
        journeys_path.write_text('[{"old": true}]', encoding="utf-8")
        old_files = (performances_path.read_bytes(), journeys_path.read_bytes())

        def fail_itinerary(command, **_kwargs):
            if Path(command[1]).name == "update_performances.py":
                output = Path(command[command.index("--output") + 1])
                output.write_text("[]", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(
                command, 1, stdout="", stderr="simulated itinerary failure"
            )

        with self.assertRaises(manage_performances.ManageError) as error:
            manage_performances.publish_workbook(
                self.workbook,
                CONFIG,
                performances_path,
                journeys_path,
                runner=fail_itinerary,
            )
        self.assertIn("simulated itinerary failure", str(error.exception))
        self.assertEqual(
            (performances_path.read_bytes(), journeys_path.read_bytes()), old_files
        )

    def test_real_export_and_itinerary_include_approved_new_performance(self):
        performances = json.loads(PERFORMANCES.read_text(encoding="utf-8"))
        journeys = json.loads(JOURNEYS.read_text(encoding="utf-8"))
        self.assertEqual(len(performances), 4)
        self.assertIn("Coffey Anderson", {record["artist"] for record in performances})
        self.assertIn("Party Band", {record["artist"] for record in performances})
        self.assertEqual(
            sum(segment["type"] == "performance" for segment in journeys), 4
        )
        self.assertEqual(
            sum(segment.get("transportMode") == "drive" for segment in journeys), 4
        )
        self.assertEqual(
            sum(segment.get("transportMode") == "fly" for segment in journeys), 4
        )


if __name__ == "__main__":
    unittest.main()
