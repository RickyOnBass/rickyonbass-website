"""Review, validate, and safely manage workbook performance records."""

import argparse
import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import TableColumn
from openpyxl.utils.cell import get_column_letter, range_boundaries


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORKBOOK = ROOT / "data" / "RickyOnBass_Performance_Tracker.xlsx"
DEFAULT_CONFIG = ROOT / "data" / "travel-config.json"
DEFAULT_PERFORMANCES = ROOT / "data" / "performances.json"
DEFAULT_JOURNEYS = ROOT / "data" / "journeys.json"
DEFAULT_GEOCODE_CACHE = ROOT / "data" / ".geocode-cache.json"
PERFORMANCE_TABLE = "tblPerformances"
LOCATION_TABLE = "tblLocations"
ARTIST_TABLE = "tblArtists"

FIELDS = (
    "Performance ID",
    "Date",
    "Artist",
    "Event",
    "Venue",
    "City",
    "State",
    "Country",
    "Type",
    "Role",
    "Status",
    "Public",
    "Event URL",
    "Latitude",
    "Longitude",
    "Notes",
    "Travel Mode",
    "Tour ID",
)
OPTIONAL_FIELDS = ("Travel Mode", "Tour ID")
REQUIRED_FIELDS = (
    "Date", "Artist", "City", "State", "Country",
    "Type", "Role", "Status", "Public",
)
TEXT_FIELDS = set(FIELDS) - {
    "Performance ID", "Date", "Latitude", "Longitude",
}
OPTIONAL_TEXT_FIELDS = {
    "Event", "Venue", "Event URL", "Notes", "Travel Mode", "Tour ID",
}
FALLBACK_DROPDOWNS = {
    "Type": ("Touring", "Studio", "Worship", "Private Event"),
    "Role": (
        "Bassist", "Playback Engineer", "Production Engineer",
        "Live Audio", "Other",
    ),
    "Status": ("Scheduled", "Completed", "Cancelled"),
    "Public": ("Yes", "No"),
    "Travel Mode": ("Auto", "Drive", "Fly"),
}
EXTENSIBLE_DROPDOWN_VALUES = {
    "Type": ("Festival",),
}


class ManageError(RuntimeError):
    """A user-correctable validation or workbook operation failure."""


def _field_token(value):
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


FIELD_BY_TOKEN = {
    _field_token(field): field
    for field in FIELDS
}
FIELD_BY_TOKEN.update({
    "id": "Performance ID",
    "performanceid": "Performance ID",
    "eventurl": "Event URL",
    "travelmode": "Travel Mode",
    "tourid": "Tour ID",
    "latitude": "Latitude",
    "longitude": "Longitude",
})


def _normalize_state(value):
    normalized = " ".join(str(value or "").split()).casefold()
    return "Texas" if normalized in {"tx", "texas"} else normalized


def _state_display(value):
    normalized = " ".join(str(value or "").split())
    return "Texas" if normalized.casefold() in {"tx", "texas"} else normalized


def _normalize_country(value):
    normalized = " ".join(str(value or "").split()).casefold()
    if normalized in {
        "us", "usa", "united states", "united states of america",
    }:
        return "USA"
    return normalized


def _country_display(value):
    normalized = " ".join(str(value or "").split())
    return (
        "USA"
        if normalized.casefold() in {
            "us", "usa", "united states", "united states of america",
        }
        else normalized
    )


def _normalize_city(value):
    return " ".join(str(value or "").split()).casefold()


def _location_key(record):
    return (
        _normalize_city(record.get("City", record.get("city"))),
        _normalize_state(record.get("State", record.get("state"))),
        _normalize_country(record.get("Country", record.get("country"))),
    )


def _clean_text(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ManageError(f"{field} must be text or blank.")
    value = value.strip()
    return value or None


def _parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ManageError("Date is required and must use YYYY-MM-DD.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as error:
        raise ManageError(
            f"Invalid Date {value!r}; use an ISO date such as 2027-01-15."
        ) from error


def _valid_coordinates(latitude, longitude):
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return None
    return latitude, longitude


def _performance_signature(record):
    record_date = record.get("Date", record.get("date"))
    if isinstance(record_date, (date, datetime)):
        record_date = record_date.strftime("%Y-%m-%d")
    elif isinstance(record_date, str):
        try:
            record_date = _parse_date(record_date).isoformat()
        except ManageError:
            record_date = record_date.strip()
    else:
        record_date = ""

    location = _location_key(record)
    fields = [
        str(record_date or ""),
        str(record.get("Artist", record.get("artist")) or "").strip(),
        str(record.get("Event", record.get("event")) or "").strip(),
        str(record.get("Venue", record.get("venue")) or "").strip(),
        *location,
        str(record.get("Role", record.get("role")) or "").strip(),
    ]
    return "|".join(fields).casefold()


def _stable_id(record, used_ids):
    base = "ROB-" + hashlib.sha256(
        _performance_signature(record).encode("utf-8")
    ).hexdigest()[:16]
    candidate = base
    suffix = 2
    while candidate in used_ids:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used_ids.add(candidate)
    return candidate


def _read_json(path, description):
    try:
        with Path(path).open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, json.JSONDecodeError) as error:
        raise ManageError(f"Unable to read {description} at {path}: {error}") from error


def _performance_table(workbook):
    if "Performances" not in workbook.sheetnames:
        raise ManageError("Workbook is missing the Performances worksheet.")
    sheet = workbook["Performances"]
    if PERFORMANCE_TABLE not in sheet.tables:
        raise ManageError(f"Workbook is missing the {PERFORMANCE_TABLE} table.")
    return sheet, sheet.tables[PERFORMANCE_TABLE]


def _table_bounds(table):
    return range_boundaries(table.ref)


def _header_columns(sheet, table):
    min_column, _, max_column, _ = _table_bounds(table)
    columns = {}
    for column in range(min_column, max_column + 1):
        value = sheet.cell(1, column).value
        if value is None:
            continue
        field = FIELD_BY_TOKEN.get(_field_token(value))
        if field:
            if field in columns:
                raise ManageError(f"Duplicate workbook header for {field}.")
            columns[field] = column
    missing = set(FIELDS[:16]) - set(columns)
    if missing:
        raise ManageError(
            "Workbook is missing required performance columns: "
            + ", ".join(sorted(missing))
        )
    return columns


def _set_table_ref(table, min_column, min_row, max_column, max_row):
    reference = (
        f"{get_column_letter(min_column)}{min_row}:"
        f"{get_column_letter(max_column)}{max_row}"
    )
    table.ref = reference
    if table.autoFilter is not None:
        table.autoFilter.ref = reference


def _copy_cell_format(source, destination):
    if source.has_style:
        destination._style = copy.copy(source._style)
    if source.number_format:
        destination.number_format = source.number_format
    if source.hyperlink:
        destination._hyperlink = copy.copy(source.hyperlink)


def _append_table_row(sheet, table):
    min_column, min_row, max_column, max_row = _table_bounds(table)
    source_row = max_row
    target_row = max_row + 1
    for row in range(min_row + 1, max_row + 1):
        if all(
            sheet.cell(row, column).value is None
            for column in range(min_column, max_column + 1)
        ):
            return row, max_row

    for column in range(min_column, max_column + 1):
        source = sheet.cell(source_row, column)
        destination = sheet.cell(target_row, column)
        _copy_cell_format(source, destination)
        if isinstance(source.value, str) and source.value.startswith("="):
            destination.value = Translator(
                source.value, origin=source.coordinate
            ).translate_formula(destination.coordinate)
    if sheet.row_dimensions[source_row].height is not None:
        sheet.row_dimensions[target_row].height = (
            sheet.row_dimensions[source_row].height
        )
    _set_table_ref(table, min_column, min_row, max_column, target_row)
    _extend_validations(sheet, max_row, target_row)
    return target_row, target_row


def _extend_validations(sheet, old_end, new_end):
    if new_end <= old_end:
        return
    for validation in sheet.data_validations.dataValidation:
        ranges = []
        for cell_range in validation.sqref.ranges:
            if cell_range.max_row == old_end and cell_range.min_row >= 2:
                ranges.append(
                    f"{get_column_letter(cell_range.min_col)}{cell_range.min_row}:"
                    f"{get_column_letter(cell_range.max_col)}{new_end}"
                )
            else:
                ranges.append(str(cell_range))
        validation.sqref = " ".join(ranges)


def _ensure_optional_fields(workbook):
    sheet, table = _performance_table(workbook)
    columns = _header_columns(sheet, table)
    min_column, min_row, max_column, max_row = _table_bounds(table)
    missing_count = sum(field not in columns for field in OPTIONAL_FIELDS)
    for column in range(max_column + 1, max_column + missing_count + 1):
        occupied = [
            sheet.cell(row, column).coordinate
            for row in range(min_row, max_row + 1)
            if sheet.cell(row, column).value is not None
        ]
        if occupied:
            raise ManageError(
                "Cannot add optional performance columns without overwriting "
                f"existing worksheet data at {', '.join(occupied[:5])}."
            )
    for field in OPTIONAL_FIELDS:
        if field in columns:
            continue
        max_column += 1
        source_column = max_column - 1
        header = sheet.cell(1, max_column, field)
        _copy_cell_format(sheet.cell(1, source_column), header)
        for row in range(2, max_row + 1):
            _copy_cell_format(
                sheet.cell(row, source_column),
                sheet.cell(row, max_column),
            )
        table.tableColumns.append(
            TableColumn(
                id=max((column.id for column in table.tableColumns), default=0) + 1,
                name=field,
            )
        )
        columns[field] = max_column
        sheet.column_dimensions[get_column_letter(max_column)].width = (
            16 if field == "Travel Mode" else 18
        )
    _set_table_ref(table, min_column, min_row, max_column, max_row)
    _ensure_travel_mode_validation(sheet, columns["Travel Mode"], max_row)
    return sheet, table, columns


def _ensure_travel_mode_validation(sheet, column, table_end):
    letter = get_column_letter(column)
    target = f"{letter}2:{letter}{table_end}"
    for validation in sheet.data_validations.dataValidation:
        if validation.type == "list" and any(
            cell_range.min_col <= column <= cell_range.max_col
            and cell_range.min_row <= 2 <= cell_range.max_row
            for cell_range in validation.sqref.ranges
        ):
            return
    validation = DataValidation(
        type="list",
        formula1='"Auto,Drive,Fly"',
        allow_blank=True,
    )
    sheet.add_data_validation(validation)
    validation.add(target)


def _record_rows(sheet, table, columns):
    min_column, min_row, max_column, max_row = _table_bounds(table)
    rows = []
    for row in range(min_row + 1, max_row + 1):
        if not any(
            sheet.cell(row, column).value is not None
            for column in range(min_column, max_column + 1)
        ):
            continue
        values = {
            field: sheet.cell(row, column).value
            for field, column in columns.items()
        }
        values["_row"] = row
        rows.append(values)
    return rows


def _exported_ids_by_signature(path=DEFAULT_PERFORMANCES):
    if not Path(path).exists():
        return {}
    data = _read_json(path, "generated performance data")
    if not isinstance(data, list):
        raise ManageError(f"{path} must contain a JSON array.")
    result = {}
    for record in data:
        if not isinstance(record, dict) or not record.get("id"):
            continue
        result.setdefault(_performance_signature(record), []).append(record["id"])
    return result


def _assign_missing_ids(sheet, columns, records, exported_ids):
    used = set()
    for record in records:
        value = record.get("Performance ID")
        if value:
            ident = str(value).strip()
            if ident in used:
                raise ManageError(f"Duplicate Performance ID in workbook: {ident}")
            used.add(ident)

    assigned = []
    for record in records:
        if record.get("Performance ID"):
            continue
        signature = _performance_signature(record)
        reusable = next(
            (
                ident for ident in exported_ids.get(signature, [])
                if ident not in used
            ),
            None,
        )
        ident = reusable or _stable_id(record, used)
        used.add(ident)
        sheet.cell(record["_row"], columns["Performance ID"]).value = ident
        record["Performance ID"] = ident
        assigned.append((record["_row"], ident))
    return assigned, used


def _load_city_records(workbook, records, performances_path=DEFAULT_PERFORMANCES):
    known = {}

    def add(record, origin):
        key = _location_key(record)
        if not all(key):
            return
        point = _valid_coordinates(
            record.get("Latitude", record.get("latitude")),
            record.get("Longitude", record.get("longitude")),
        )
        if point is not None:
            known.setdefault(key, {
                "latitude": point[0],
                "longitude": point[1],
                "city": record.get("City", record.get("city")),
                "state": record.get("State", record.get("state")),
                "country": record.get("Country", record.get("country")),
                "source": origin,
            })

    if "Locations" in workbook.sheetnames:
        sheet = workbook["Locations"]
        headers = {
            _field_token(sheet.cell(1, column).value): column
            for column in range(1, sheet.max_column + 1)
            if sheet.cell(1, column).value is not None
        }
        for row in range(2, sheet.max_row + 1):
            add({
                "City": sheet.cell(row, headers.get("city", 1)).value,
                "State": sheet.cell(row, headers.get("state", 2)).value,
                "Country": sheet.cell(row, headers.get("country", 3)).value,
                "Latitude": sheet.cell(row, headers.get("latitude", 4)).value,
                "Longitude": sheet.cell(row, headers.get("longitude", 5)).value,
            }, "Locations worksheet")
    for record in records:
        add(record, "existing performance")
    if Path(performances_path).exists():
        for record in _read_json(performances_path, "generated performance data"):
            if isinstance(record, dict):
                add(record, "existing exported performance")
    return known


def _canonical_dropdown_value(workbook, sheet, columns, field, value):
    if value is None or not str(value).strip():
        return None
    candidate = str(value).strip()
    allowed = _dropdown_values(workbook, sheet, columns[field], field)
    match = next(
        (item for item in allowed if item.casefold() == candidate.casefold()),
        None,
    )
    if match is None:
        extension = next(
            (
                item for item in EXTENSIBLE_DROPDOWN_VALUES.get(field, ())
                if item.casefold() == candidate.casefold()
            ),
            None,
        )
        if extension is not None:
            _extend_inline_dropdown(
                sheet, columns[field], field, extension
            )
            return extension
    if match is None:
        raise ManageError(
            f"{field} must match the workbook dropdown: {', '.join(allowed)}."
        )
    return match


def _extend_inline_dropdown(sheet, column, field, value):
    for validation in sheet.data_validations.dataValidation:
        if not any(
            cell_range.min_col <= column <= cell_range.max_col
            and cell_range.min_row <= 2 <= cell_range.max_row
            for cell_range in validation.sqref.ranges
        ):
            continue
        if validation.type != "list" or not validation.formula1:
            continue
        formula = validation.formula1.strip()
        if not (formula.startswith('"') and formula.endswith('"')):
            raise ManageError(
                f"Cannot safely extend the {field} dropdown because it is "
                "not an inline Excel list."
            )
        values = [item.strip() for item in formula[1:-1].split(",")]
        if any(item.casefold() == value.casefold() for item in values):
            return
        updated = '"' + ",".join([*values, value]) + '"'
        if len(updated) > 255:
            raise ManageError(
                f"Cannot add {value!r}; the {field} dropdown would exceed "
                "Excel's 255-character inline-list limit."
            )
        validation.formula1 = updated
        return
    raise ManageError(
        f"Cannot safely extend the {field} dropdown because no compatible "
        "list validation was found."
    )


def _dropdown_values(workbook, sheet, column, field):
    for validation in sheet.data_validations.dataValidation:
        if not any(
            cell_range.min_col <= column <= cell_range.max_col
            and cell_range.min_row <= 2 <= cell_range.max_row
            for cell_range in validation.sqref.ranges
        ):
            continue
        if validation.type != "list" or not validation.formula1:
            continue
        formula = validation.formula1.strip()
        if formula.startswith('"') and formula.endswith('"'):
            return tuple(value.strip() for value in formula[1:-1].split(","))
        defined = workbook.defined_names.get(formula)
        if defined is None:
            continue
        expression = defined.attr_text
        if "!" not in expression:
            continue
        sheet_name, reference = expression.rsplit("!", 1)
        sheet_name = sheet_name.strip("'").replace("''", "'")
        reference = reference.replace("$", "")
        if sheet_name not in workbook.sheetnames:
            continue
        min_col, min_row, max_col, max_row = range_boundaries(reference)
        values = []
        for row in range(min_row, max_row + 1):
            for col in range(min_col, max_col + 1):
                item = workbook[sheet_name].cell(row, col).value
                if item is not None and str(item).strip():
                    values.append(str(item).strip())
        if values:
            return tuple(values)
    return FALLBACK_DROPDOWNS.get(field, ())


def _report_type_dropdown_additions(before, workbook, sheet, columns, apply):
    previous = {value.casefold() for value in before}
    current = _dropdown_values(workbook, sheet, columns["Type"], "Type")
    additions = [value for value in current if value.casefold() not in previous]
    if additions:
        suffix = "" if apply else " (preview only; workbook unchanged)"
        print("Type dropdown additions: " + ", ".join(additions) + suffix)


def _canonicalize_payload(payload, allow_id=False):
    if not isinstance(payload, dict):
        raise ManageError("Each performance must be a JSON object.")
    result = {}
    for key, value in payload.items():
        field = FIELD_BY_TOKEN.get(_field_token(key))
        if field is None:
            raise ManageError(f"Unknown performance field: {key!r}.")
        if field == "Performance ID" and not allow_id:
            raise ManageError(
                "Performance ID is assigned by the workbook manager and cannot "
                "be supplied or changed."
            )
        if field == "Performance ID":
            continue
        if field == "Date":
            result[field] = _parse_date(value)
        elif field in {"Latitude", "Longitude"}:
            if value is None or value == "":
                result[field] = None
            elif isinstance(value, bool):
                raise ManageError(f"{field} must be a numeric coordinate.")
            else:
                try:
                    result[field] = float(value)
                except (TypeError, ValueError) as error:
                    raise ManageError(
                        f"{field} must be a numeric coordinate."
                    ) from error
        elif field in TEXT_FIELDS:
            result[field] = _clean_text(value, field)
        else:
            raise ManageError(f"Unsupported input field: {key!r}.")
    return result


def _normalize_payload_values(values, workbook, sheet, columns):
    result = dict(values)
    for field in ("State",):
        if field in result and result[field] is not None:
            result[field] = _state_display(result[field])
    if "Country" in result and result["Country"] is not None:
        result["Country"] = _country_display(result["Country"])
    for field in ("Type", "Role", "Status", "Public"):
        if field in result:
            result[field] = _canonical_dropdown_value(
                workbook, sheet, columns, field, result[field]
            )
    if "Travel Mode" in result:
        result["Travel Mode"] = _canonical_dropdown_value(
            workbook, sheet, columns, "Travel Mode", result["Travel Mode"]
        )
    if "Event URL" in result and result["Event URL"]:
        from urllib.parse import urlparse

        parsed = urlparse(result["Event URL"])
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ManageError("Event URL must be a complete HTTP or HTTPS URL.")
    return result


def _same_field_value(field, left, right):
    if field == "Date":
        try:
            return _parse_date(left) == _parse_date(right)
        except ManageError:
            return False
    if field in {"Latitude", "Longitude"} and left is not None and right is not None:
        try:
            return float(left) == float(right)
        except (TypeError, ValueError):
            return False
    return left == right


def _candidate_record(
    raw, existing, workbook, sheet, columns, known_locations,
    geocoder, config,
):
    changes = _normalize_payload_values(
        _canonicalize_payload(raw), workbook, sheet, columns
    )
    candidate = {
        field: existing.get(field)
        for field in FIELDS
        if field != "Performance ID"
    } if existing else {}
    candidate.update(changes)
    if "Date" not in candidate or candidate["Date"] is None:
        raise ManageError("Date is required.")
    candidate["Date"] = _parse_date(candidate["Date"])
    for field in REQUIRED_FIELDS:
        if field == "Date":
            continue
        value = candidate.get(field)
        if value is None or not str(value).strip():
            raise ManageError(f"{field} is required.")
    for field in TEXT_FIELDS:
        if field in candidate and isinstance(candidate[field], str):
            candidate[field] = candidate[field].strip() or None

    latitude = candidate.get("Latitude")
    longitude = candidate.get("Longitude")
    if (latitude is None) != (longitude is None):
        raise ManageError("Latitude and Longitude must be supplied together.")
    supplied = (
        _valid_coordinates(latitude, longitude)
        if latitude is not None and longitude is not None
        else None
    )
    if latitude is not None and supplied is None:
        raise ManageError("Latitude/Longitude are outside valid geographic bounds.")

    old_location = _location_key(existing or {})
    new_location = _location_key(candidate)
    location_changed = existing is not None and old_location != new_location
    coordinates_supplied = (
        "Latitude" in changes or "Longitude" in changes
    ) and supplied is not None
    if coordinates_supplied:
        point = supplied
        coordinate_source = "provided city-center coordinates"
    elif existing is not None and not location_changed:
        point = _valid_coordinates(
            existing.get("Latitude"), existing.get("Longitude")
        )
        if point:
            coordinate_source = "existing performance"
        else:
            point = None
            coordinate_source = ""
    else:
        point = None
        coordinate_source = ""

    key = _location_key(candidate)
    known = known_locations.get(key)
    if point is None and known:
        point = (known["latitude"], known["longitude"])
        coordinate_source = known["source"]
        for field, normalized_field in (
            ("City", "city"), ("State", "state"), ("Country", "country"),
        ):
            if known.get(normalized_field):
                candidate[field] = known[normalized_field]
    if point is None and geocoder is not None:
        point = geocoder.lookup(
            candidate["City"], candidate["State"], candidate["Country"]
        )
        coordinate_source = "validated city-center geocoding result"
    if point is None:
        raise ManageError(
            "City-center coordinates could not be resolved for "
            f"{candidate['City']}, {candidate['State']}, {candidate['Country']}. "
            "Provide validated city-center coordinates or configure a "
            "Nominatim-compatible geocoder."
        )
    candidate["Latitude"], candidate["Longitude"] = point
    candidate["_coordinate_source"] = coordinate_source
    candidate["_location_changed"] = location_changed
    return candidate


def _duplicate_reasons(candidate, existing):
    try:
        if _parse_date(candidate.get("Date")) != _parse_date(existing.get("Date")):
            return []
    except ManageError:
        return []
    if str(candidate.get("Artist") or "").casefold() != str(
        existing.get("Artist") or ""
    ).casefold():
        return []
    if _location_key(candidate) != _location_key(existing):
        return []
    reasons = []
    for field in ("Event", "Venue"):
        left = " ".join(str(candidate.get(field) or "").split()).casefold()
        right = " ".join(str(existing.get(field) or "").split()).casefold()
        if left and right and left == right:
            reasons.append(f"matching {field.lower()}")
    if (
        not candidate.get("Event")
        and not candidate.get("Venue")
        and not existing.get("Event")
        and not existing.get("Venue")
    ):
        reasons.append("matching date, artist, and location")
    return reasons


def _duplicate_matches(candidate, records, exclude_row=None):
    matches = []
    for record in records:
        if exclude_row is not None and record.get("_row") == exclude_row:
            continue
        reasons = _duplicate_reasons(candidate, record)
        if reasons:
            matches.append({
                "row": record.get("_row"),
                "id": record.get("Performance ID") or "(ID pending)",
                "event": record.get("Event"),
                "venue": record.get("Venue"),
                "reasons": reasons,
            })
    return matches


def _write_record(sheet, columns, row, record):
    for field, column in columns.items():
        if field == "Performance ID":
            continue
        value = record.get(field)
        if field == "Date" and isinstance(value, date):
            value = datetime.combine(value, datetime.min.time())
        sheet.cell(row, column).value = value


def _add_artist_if_needed(workbook, artist):
    if "Artists" not in workbook.sheetnames:
        raise ManageError("Workbook is missing the Artists worksheet.")
    sheet = workbook["Artists"]
    if ARTIST_TABLE not in sheet.tables:
        raise ManageError(f"Workbook is missing the {ARTIST_TABLE} table.")
    table = sheet.tables[ARTIST_TABLE]
    min_column, min_row, max_column, max_row = _table_bounds(table)
    artist_column = min_column
    existing = [
        str(sheet.cell(row, artist_column).value).strip()
        for row in range(min_row + 1, max_row + 1)
        if sheet.cell(row, artist_column).value is not None
    ]
    match = next(
        (value for value in existing if value.casefold() == artist.casefold()),
        None,
    )
    if match:
        return match, False

    target = next(
        (
            row for row in range(min_row + 1, max_row + 1)
            if all(
                sheet.cell(row, column).value is None
                for column in range(min_column, max_column + 1)
            )
        ),
        None,
    )
    old_end = max_row
    if target is None:
        target, old_end = _append_table_row(sheet, table)
        min_column, min_row, max_column, max_row = _table_bounds(table)
    sheet.cell(target, artist_column).value = artist

    name = workbook.defined_names.get("ArtistNames")
    if name is not None and old_end != max_row:
        expression = name.attr_text
        if "!" in expression:
            sheet_name, reference = expression.rsplit("!", 1)
            if sheet_name.strip("'").replace("''", "'") == "Artists":
                min_col, min_name_row, max_col, max_name_row = range_boundaries(
                    reference.replace("$", "")
                )
                if max_name_row <= old_end:
                    name.attr_text = (
                        f"{sheet_name}!${get_column_letter(min_col)}"
                        f"${min_name_row}:${get_column_letter(max_col)}"
                        f"${max_row}"
                    )
    return artist, True


def _add_geocoded_location(workbook, record):
    if record.get("_coordinate_source") != "validated city-center geocoding result":
        return False
    sheet = workbook["Locations"]
    if LOCATION_TABLE not in sheet.tables:
        raise ManageError(f"Workbook is missing the {LOCATION_TABLE} table.")
    table = sheet.tables[LOCATION_TABLE]
    min_column, min_row, max_column, max_row = _table_bounds(table)
    header_columns = {
        _field_token(sheet.cell(1, column).value): column
        for column in range(min_column, max_column + 1)
        if sheet.cell(1, column).value is not None
    }
    columns = {
        "City": header_columns.get("city", min_column),
        "State": header_columns.get("state", min_column + 1),
        "Country": header_columns.get("country", min_column + 2),
        "Latitude": header_columns.get("latitude", min_column + 3),
        "Longitude": header_columns.get("longitude", min_column + 4),
    }
    key = _location_key(record)
    for row in range(min_row + 1, max_row + 1):
        current = {
            field: sheet.cell(row, column).value
            for field, column in columns.items()
        }
        if _location_key(current) != key:
            continue
        latitude_cell = sheet.cell(row, columns["Latitude"])
        longitude_cell = sheet.cell(row, columns["Longitude"])
        if latitude_cell.value is None and longitude_cell.value is None:
            latitude_cell.value = record["Latitude"]
            longitude_cell.value = record["Longitude"]
            return True
        if _valid_coordinates(latitude_cell.value, longitude_cell.value) is None:
            raise ManageError(
                f"Location row {row} has incomplete coordinates; refusing to overwrite it."
            )
        return False

    target, old_end = _append_table_row(sheet, table)
    for field, value in (
        ("City", record["City"]), ("State", record["State"]),
        ("Country", record["Country"]), ("Latitude", record["Latitude"]),
        ("Longitude", record["Longitude"]),
    ):
        sheet.cell(target, columns[field]).value = value
    return True


def _save_workbook_atomic(workbook, workbook_path):
    destination = Path(workbook_path)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.stem}-",
            suffix=destination.suffix or ".xlsx",
            dir=destination.parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
        workbook.save(temporary_path)
        check = load_workbook(temporary_path, data_only=False)
        if "Performances" not in check.sheetnames:
            raise ManageError("Saved workbook failed its post-save validation.")
        check.close()
        os.replace(temporary_path, destination)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def _load_context(workbook_path, config_path, performances_path,
                  optional_columns=True):
    try:
        workbook = load_workbook(workbook_path, data_only=False)
    except (OSError, ValueError) as error:
        raise ManageError(f"Unable to open workbook {workbook_path}: {error}") from error
    required_sheets = {"Dashboard", "Performances", "Artists", "Locations", "Instructions"}
    missing = required_sheets - set(workbook.sheetnames)
    if missing:
        raise ManageError(
            "Workbook is missing expected worksheets: " + ", ".join(sorted(missing))
        )
    config = _read_json(config_path, "travel configuration")
    if not isinstance(config, dict) or not isinstance(config.get("homeBase"), dict):
        raise ManageError("Travel configuration must define a homeBase object.")
    if not isinstance(config.get("drivingCities"), list):
        raise ManageError("Travel configuration must define drivingCities as a list.")
    if optional_columns:
        sheet, table, columns = _ensure_optional_fields(workbook)
    else:
        sheet, table = _performance_table(workbook)
        columns = _header_columns(sheet, table)
    records = _record_rows(sheet, table, columns)
    return workbook, config, sheet, table, columns, records, _load_city_records(
        workbook, records, performances_path
    )


def _resolve_record_id(record, records):
    if record.get("Performance ID"):
        return str(record["Performance ID"])
    used = {
        str(item["Performance ID"])
        for item in records
        if item.get("Performance ID")
    }
    return _stable_id(record, used)


def _travel_mode(record, config):
    override = str(record.get("Travel Mode") or "").strip().casefold()
    if override in {"drive", "fly"}:
        return override
    if override not in {"", "auto"}:
        raise ManageError("Travel Mode must be Auto, Drive, or Fly.")
    local_cities = {
        _normalize_city(city) for city in config.get("drivingCities", [])
    }
    local = (
        _normalize_city(record.get("City")) in local_cities
        and _normalize_state(record.get("State"))
        == _normalize_state(config.get("drivingState", "Texas"))
        and _normalize_country(record.get("Country"))
        == _normalize_country(config.get("drivingCountry", "USA"))
    )
    return "drive" if local else "fly"


def _travel_preview(record, records, config):
    if (
        str(record.get("Status") or "").casefold() == "cancelled"
        or str(record.get("Public") or "").casefold() != "yes"
    ):
        return "Not publicly listed or cancelled; omitted from the exported itinerary."
    mode = _travel_mode(record, config)
    home = config["homeBase"]
    destination = ", ".join(
        str(record.get(field) or "").strip()
        for field in ("City", "State", "Country")
        if record.get(field)
    )
    tour_id = str(record.get("Tour ID") or "").strip()
    if not tour_id:
        return (
            f"{mode.title()} · {home['city']} → {destination} → "
            f"{home['city']} (independent engagement)"
        )
    eligible = [
        item for item in records + [record]
        if (
            str(item.get("Status") or "").casefold() != "cancelled"
            and str(item.get("Public") or "").casefold() == "yes"
        )
    ]
    ordered = sorted(
        eligible,
        key=lambda item: (
            _parse_date(item["Date"]),
            str(item.get("Performance ID") or ""),
        ),
    )
    index = next(
        (i for i, item in enumerate(ordered) if item is record),
        len(ordered) - 1,
    )
    previous = index > 0 and str(
        ordered[index - 1].get("Tour ID") or ""
    ).strip() == tour_id
    following = index + 1 < len(ordered) and str(
        ordered[index + 1].get("Tour ID") or ""
    ).strip() == tour_id
    if previous or following:
        return (
            f"{mode.title()} · Tour {tour_id!r}; consecutive matching Tour IDs "
            "allow a multiple-hop itinerary, returning home at the end."
        )
    return (
        f"{mode.title()} · Tour {tour_id!r} has no adjacent matching Tour ID; "
        f"{home['city']} → {destination} → {home['city']}."
    )


def _render_record(record):
    printable = {
        field: (
            record[field].isoformat()
            if isinstance(record.get(field), (date, datetime))
            else record.get(field)
        )
        for field in FIELDS
        if field in record and not field.startswith("_")
    }
    return json.dumps(printable, ensure_ascii=False, indent=2)


class Geocoder:
    """Nominatim-compatible city-place lookup with local success caching."""

    CITY_ADDRESS_KEYS = (
        "city", "town", "village", "municipality", "locality",
        "suburb", "hamlet",
    )
    CITY_TYPES = {
        "city", "town", "village", "municipality",
        "locality", "administrative", "suburb", "hamlet",
    }

    def __init__(self, url, user_agent, cache_path, timeout=10, interval=1):
        self.url = str(url or "").strip()
        self.user_agent = str(user_agent or "").strip()
        self.cache_path = Path(cache_path)
        self.timeout = float(timeout)
        self.interval = max(0.0, float(interval))
        self.last_request = None
        self.changed = False
        self.cache = (
            _read_json(self.cache_path, "geocoding cache")
            if self.cache_path.exists()
            else {}
        )
        if not isinstance(self.cache, dict):
            raise ManageError("Geocoding cache must contain a JSON object.")
        if self.url and (not self.user_agent or self.timeout <= 0):
            raise ManageError(
                "A geocoder URL requires a descriptive User-Agent and positive timeout."
            )

    def lookup(self, city, state, country):
        if not self.url:
            return None
        key = "|".join((
            _normalize_city(city),
            _normalize_state(state),
            _normalize_country(country),
        ))
        if key in self.cache:
            coordinates = _valid_coordinates(
                self.cache[key].get("latitude"),
                self.cache[key].get("longitude"),
            )
            if coordinates:
                return coordinates
            raise ManageError(f"Invalid cached geocoding result for {city}.")

        parts = urlsplit(self.url)
        path = parts.path.rstrip("/")
        if not path.endswith("/search"):
            path += "/search"
        query = urlencode({
            "q": f"{city}, {state}, {country}",
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": 5,
        })
        request_url = urlunsplit((
            parts.scheme, parts.netloc, path, query, ""
        ))
        if self.last_request is not None:
            wait = self.interval - (time.monotonic() - self.last_request)
            if wait > 0:
                time.sleep(wait)
        request = Request(request_url, headers={"User-Agent": self.user_agent})
        self.last_request = time.monotonic()
        try:
            with urlopen(request, timeout=self.timeout) as response:
                results = json.loads(response.read().decode("utf-8"))
        except (
            HTTPError, URLError, TimeoutError, OSError,
            UnicodeDecodeError, json.JSONDecodeError,
        ) as error:
            raise ManageError(
                f"Geocoding request failed for {city}, {state}, {country}: {error}"
            ) from error

        if not isinstance(results, list):
            raise ManageError("Geocoder response must be a JSON result array.")
        matches = []
        for result in results:
            if not isinstance(result, dict):
                continue
            place_type = str(result.get("type") or "").casefold()
            place_class = str(
                result.get("class", result.get("category", ""))
            ).casefold()
            if (
                place_type not in self.CITY_TYPES
                or place_class not in {"place", "boundary"}
            ):
                continue
            address = result.get("address")
            if not isinstance(address, dict):
                continue
            names = {
                _normalize_city(address.get(name))
                for name in self.CITY_ADDRESS_KEYS
                if address.get(name)
            }
            state_name = address.get("state") or address.get("state_code")
            country_name = address.get("country")
            if (
                _normalize_city(city) not in names
                or _normalize_state(state_name) != _normalize_state(state)
                or _normalize_country(country_name) != _normalize_country(country)
            ):
                continue
            coordinates = _valid_coordinates(result.get("lat"), result.get("lon"))
            if coordinates:
                matches.append(coordinates)
        distinct = list(dict.fromkeys(matches))
        if len(distinct) != 1:
            detail = "no validated city-center match" if not distinct else "ambiguous city-center matches"
            raise ManageError(
                f"Geocoder returned {detail} for {city}, {state}, {country}; "
                "no coordinates were saved."
            )
        latitude, longitude = distinct[0]
        self.cache[key] = {
            "latitude": latitude,
            "longitude": longitude,
            "query": f"{city}, {state}, {country}",
        }
        self.changed = True
        return latitude, longitude

    def save(self):
        if not self.changed:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.cache_path.with_suffix(
            self.cache_path.suffix + ".tmp"
        )
        temporary.write_text(
            json.dumps(self.cache, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.cache_path)


def _load_geocoder(args):
    url = getattr(args, "geocoder_url", None) or os.environ.get(
        "ROB_GEOCODER_URL", ""
    )
    user_agent = getattr(args, "geocoder_user_agent", None) or os.environ.get(
        "ROB_GEOCODER_USER_AGENT", ""
    )
    return Geocoder(
        url,
        user_agent,
        getattr(args, "geocode_cache", None) or DEFAULT_GEOCODE_CACHE,
        timeout=getattr(args, "geocoder_timeout", 10),
        interval=getattr(args, "geocoder_interval", 1),
    )


def _save_if_approved(workbook, geocoder, workbook_path, apply):
    if not apply:
        print("DRY RUN: workbook unchanged. Use --apply after reviewing the preview.")
        return False
    geocoder.save()
    _save_workbook_atomic(workbook, workbook_path)
    return True


def _prepare_existing_ids(sheet, table, columns, records, performances_path):
    exported = _exported_ids_by_signature(performances_path)
    assigned, used = _assign_missing_ids(sheet, columns, records, exported)
    return assigned, used, exported


def _load_json_payload(args):
    if getattr(args, "data", None) is not None:
        raw = sys.stdin.read() if args.data == "-" else args.data
    elif getattr(args, "file", None):
        try:
            raw = Path(args.file).read_text(encoding="utf-8")
        except OSError as error:
            raise ManageError(f"Unable to read input JSON {args.file}: {error}") from error
    else:
        raise ManageError("Supply structured JSON using --data or --file.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise ManageError(
            f"Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error


def _candidate_records(payload, bulk):
    if bulk:
        if isinstance(payload, dict):
            payload = payload.get("performances")
        if not isinstance(payload, list):
            raise ManageError(
                "Bulk import JSON must be an array or an object with a performances array."
            )
        if not payload:
            raise ManageError("Bulk import contains no performances.")
        return payload
    if not isinstance(payload, dict):
        raise ManageError("Expected one performance JSON object.")
    return [payload]


def _format_duplicate_warning(candidate, matches):
    for match in matches:
        print(
            "POTENTIAL DUPLICATE: "
            f"row {match['row']} ID {match['id']} "
            f"({match.get('event') or match.get('venue') or 'unnamed event'}); "
            f"{', '.join(match['reasons'])}. Review before applying."
        )


def _format_preview(candidate, records, config, ident=None):
    display = dict(candidate)
    if ident:
        display["Performance ID"] = ident
    print("Proposed performance:")
    print(_render_record(display))
    print("Expected travel: " + _travel_preview(candidate, records, config))


def _mutate_add_or_import(args, bulk):
    payload = _load_json_payload(args)
    candidates_raw = _candidate_records(payload, bulk)
    workbook, config, sheet, table, columns, records, known = _load_context(
        args.workbook, args.config, DEFAULT_PERFORMANCES
    )
    existing_type_values = _dropdown_values(
        workbook, sheet, columns["Type"], "Type"
    )
    geocoder = _load_geocoder(args)
    assigned, used_ids, exported = _prepare_existing_ids(
        sheet, table, columns, records, DEFAULT_PERFORMANCES
    )
    if assigned:
        print(
            "Existing blank IDs will retain their exported IDs where available: "
            + ", ".join(f"row {row} {ident}" for row, ident in assigned)
        )

    candidates = []
    duplicate_count = 0
    for raw in candidates_raw:
        candidate = _candidate_record(
            raw, None, workbook, sheet, columns, known, geocoder, config
        )
        duplicates = _duplicate_matches(candidate, records)
        if duplicates:
            duplicate_count += len(duplicates)
            _format_duplicate_warning(candidate, duplicates)
        ident = _stable_id(candidate, used_ids)
        candidate["Performance ID"] = ident
        candidates.append((candidate, duplicates))
        _format_preview(candidate, records, config, ident)
        records.append(candidate)

    _report_type_dropdown_additions(
        existing_type_values, workbook, sheet, columns, args.apply
    )
    if args.apply and duplicate_count and not args.allow_duplicates:
        raise ManageError(
            "Potential duplicates require review. Re-run with --allow-duplicates "
            "only after approving the listed records."
        )
    new_artists = []
    new_locations = []
    for candidate, _ in candidates:
        canonical_artist, artist_added = _add_artist_if_needed(
            workbook, candidate["Artist"]
        )
        candidate["Artist"] = canonical_artist
        if artist_added:
            new_artists.append(canonical_artist)
        if _add_geocoded_location(workbook, candidate):
            new_locations.append(
                f"{candidate['City']}, {candidate['State']}, {candidate['Country']}"
            )
        row, old_end = _append_table_row(sheet, table)
        _write_record(sheet, columns, row, candidate)
        sheet.cell(row, columns["Performance ID"]).value = candidate["Performance ID"]
        _ensure_travel_mode_validation(
            sheet, columns["Travel Mode"], _table_bounds(table)[3]
        )
    if new_artists:
        print("Artist dropdown additions: " + ", ".join(new_artists))
    if new_locations:
        print("Locations worksheet additions: " + "; ".join(new_locations))
    if _save_if_approved(workbook, geocoder, args.workbook, args.apply):
        print(f"Saved {len(candidates)} performance(s) to {args.workbook}.")
    return 0


def _find_row_by_id(records, target):
    return next(
        (
            record for record in records
            if str(record.get("Performance ID") or "") == str(target)
        ),
        None,
    )


def _mutate_update(args):
    payload = _load_json_payload(args)
    workbook, config, sheet, table, columns, records, known = _load_context(
        args.workbook, args.config, DEFAULT_PERFORMANCES
    )
    existing_type_values = _dropdown_values(
        workbook, sheet, columns["Type"], "Type"
    )
    geocoder = _load_geocoder(args)
    assigned, _, _ = _prepare_existing_ids(
        sheet, table, columns, records, DEFAULT_PERFORMANCES
    )
    target = _find_row_by_id(records, args.performance_id)
    if target is None:
        raise ManageError(f"No performance found with ID {args.performance_id!r}.")
    if not isinstance(payload, dict):
        raise ManageError("Update JSON must be one object of changed fields.")
    candidate = _candidate_record(
        payload, target, workbook, sheet, columns, known, geocoder, config
    )
    _report_type_dropdown_additions(
        existing_type_values, workbook, sheet, columns, args.apply
    )
    duplicates = _duplicate_matches(
        candidate, records, exclude_row=target["_row"]
    )
    if duplicates:
        _format_duplicate_warning(candidate, duplicates)
        if args.apply and not args.allow_duplicates:
            raise ManageError(
                "The update resembles another performance. Review it and pass "
                "--allow-duplicates only if the records are distinct."
            )
    ident = target["Performance ID"]
    candidate["Performance ID"] = ident
    if any(
        FIELD_BY_TOKEN.get(_field_token(key)) == "Artist"
        for key in payload
    ):
        candidate["Artist"], artist_added = _add_artist_if_needed(
            workbook, candidate["Artist"]
        )
        if artist_added:
            print(f"Artist dropdown addition: {candidate['Artist']}")
    else:
        artist_added = False
    _format_preview(
        candidate,
        [record for record in records if record["_row"] != target["_row"]],
        config,
        ident,
    )
    changed_fields = [
        field for field in FIELDS
        if field != "Performance ID"
        and not _same_field_value(field, candidate.get(field), target.get(field))
    ]
    print("Fields to update: " + (", ".join(changed_fields) or "none"))
    if assigned:
        print(
            "Other blank workbook IDs resolved: "
            + ", ".join(f"row {row} {value}" for row, value in assigned)
        )
    if not changed_fields and not assigned and not artist_added:
        print("No workbook changes required.")
        return 0
    _add_geocoded_location(workbook, candidate)
    if args.apply:
        geocoder.save()
        _write_record(sheet, columns, target["_row"], candidate)
        _save_workbook_atomic(workbook, args.workbook)
        print(f"Updated performance {ident} in {args.workbook}.")
    else:
        print("DRY RUN: workbook unchanged. Use --apply after reviewing the preview.")
    return 0


def _read_records(workbook_path, performances_path):
    workbook, _, sheet, table, columns, records, _ = _load_context(
        workbook_path, DEFAULT_CONFIG, performances_path, optional_columns=False
    )
    exported = _exported_ids_by_signature(performances_path)
    used = {
        str(record["Performance ID"])
        for record in records if record.get("Performance ID")
    }
    for record in records:
        if record.get("Performance ID"):
            continue
        possible = next(
            (
                ident for ident in exported.get(_performance_signature(record), [])
                if ident not in used
            ),
            None,
        )
        record["Performance ID"] = possible or _stable_id(record, used)
        used.add(record["Performance ID"])
    workbook.close()
    return records


def _cmd_list(args):
    records = _read_records(args.workbook, DEFAULT_PERFORMANCES)
    if args.status:
        records = [
            row for row in records
            if str(row.get("Status") or "").casefold() == args.status.casefold()
        ]
    if args.public:
        records = [
            row for row in records
            if str(row.get("Public") or "").casefold() == args.public.casefold()
        ]
    if not records:
        print("No matching performances.")
        return 0
    print("ID | Date | Artist | Event / Venue | Location | Status | Public")
    for record in records:
        record_date = _parse_date(record["Date"]).isoformat()
        location = ", ".join(
            str(record.get(field) or "")
            for field in ("City", "State", "Country")
            if record.get(field)
        )
        print(
            f"{record['Performance ID']} | {record_date} | "
            f"{record.get('Artist') or ''} | "
            f"{record.get('Event') or record.get('Venue') or ''} | "
            f"{location} | {record.get('Status') or ''} | "
            f"{record.get('Public') or ''}"
        )
    return 0


def _cmd_search(args):
    query = " ".join(args.query.split()).casefold()
    records = _read_records(args.workbook, DEFAULT_PERFORMANCES)
    matching = [
        record for record in records
        if query in " ".join(
            str(record.get(field) or "")
            for field in FIELDS
        ).casefold()
    ]
    if not matching:
        print("No matching performances.")
        return 0
    for record in matching:
        print(_render_record(record))
    return 0


def _validate_record(record, workbook, sheet, columns, known_locations):
    errors = []
    try:
        if record.get("Date") is None:
            raise ManageError("Date is required.")
        _parse_date(record["Date"])
    except ManageError as error:
        errors.append(str(error))
    for field in REQUIRED_FIELDS:
        if field == "Date":
            continue
        if record.get(field) is None or not str(record.get(field)).strip():
            errors.append(f"{field} is required.")
    for field in ("Type", "Role", "Status", "Public"):
        try:
            _canonical_dropdown_value(
                workbook, sheet, columns, field, record.get(field)
            )
        except ManageError as error:
            errors.append(str(error))
    travel_mode = record.get("Travel Mode")
    if travel_mode and str(travel_mode).casefold() not in {"auto", "drive", "fly"}:
        errors.append("Travel Mode must be Auto, Drive, or Fly.")
    latitude = record.get("Latitude")
    longitude = record.get("Longitude")
    if (latitude is None) != (longitude is None):
        errors.append("Latitude and Longitude must be supplied together.")
    elif latitude is not None and _valid_coordinates(latitude, longitude) is None:
        errors.append("Latitude/Longitude are outside valid geographic bounds.")
    elif latitude is None and _location_key(record) not in known_locations:
        errors.append("No city-center coordinates are known for this location.")
    return errors


def _cmd_validate(args):
    workbook, config, sheet, table, columns, records, known = _load_context(
        args.workbook, args.config, DEFAULT_PERFORMANCES
    )
    existing_type_values = _dropdown_values(
        workbook, sheet, columns["Type"], "Type"
    )
    assigned, _used_ids, _exported = _prepare_existing_ids(
        sheet, table, columns, records, DEFAULT_PERFORMANCES
    )
    if assigned:
        print(
            "Existing blank IDs resolved for validation only: "
            + ", ".join(f"row {row} {ident}" for row, ident in assigned)
        )
    if args.file or args.data is not None:
        payload = _load_json_payload(args)
        candidates = _candidate_records(payload, bulk=True)
        geocoder = _load_geocoder(args)
        seen = list(records)
        errors = 0
        for index, raw in enumerate(candidates, 1):
            try:
                candidate = _candidate_record(
                    raw, None, workbook, sheet, columns, known, geocoder, config
                )
            except ManageError as error:
                print(f"Import record {index}: INVALID — {error}")
                errors += 1
                continue
            duplicates = _duplicate_matches(candidate, seen)
            if duplicates:
                print(f"Import record {index}: POTENTIAL DUPLICATE")
                _format_duplicate_warning(candidate, duplicates)
            else:
                print(f"Import record {index}: valid; {_travel_preview(candidate, seen, config)}")
            seen.append(candidate)
        _report_type_dropdown_additions(
            existing_type_values, workbook, sheet, columns, apply=False
        )
        if errors:
            raise ManageError(f"{errors} import record(s) failed validation.")
        print(
            f"Validated {len(candidates)} import record(s); workbook unchanged."
        )
        return 0

    errors = 0
    for record in records:
        row_errors = _validate_record(
            record, workbook, sheet, columns, known
        )
        if row_errors:
            errors += len(row_errors)
            print(
                f"Row {record['_row']} "
                f"({record.get('Performance ID') or 'ID pending'}): "
                + "; ".join(row_errors)
            )
    duplicate_total = 0
    for index, record in enumerate(records):
        matches = _duplicate_matches(
            record, records[index + 1:], exclude_row=record["_row"]
        )
        for match in matches:
            duplicate_total += 1
            _format_duplicate_warning(record, [match])
    if errors:
        raise ManageError(f"Workbook validation found {errors} error(s).")
    print(
        f"Workbook validation passed for {len(records)} record(s); "
        f"{duplicate_total} potential duplicate pair(s) flagged."
    )
    return 0


def _validate_exported_files(performances_path, journeys_path):
    performances = _read_json(performances_path, "staged performance export")
    journeys = _read_json(journeys_path, "staged itinerary")
    if not isinstance(performances, list) or not isinstance(journeys, list):
        raise ManageError("Generated performances and journeys must be JSON arrays.")
    ids = set()
    for index, record in enumerate(performances, 1):
        if not isinstance(record, dict):
            raise ManageError(f"Exported performance {index} is not an object.")
        ident = record.get("id")
        if not ident or ident in ids:
            raise ManageError(f"Exported performance {index} has a missing or duplicate ID.")
        ids.add(ident)
        if not record.get("date") or not record.get("artist"):
            raise ManageError(f"Exported performance {ident} is missing required data.")
        if _valid_coordinates(record.get("latitude"), record.get("longitude")) is None:
            raise ManageError(f"Exported performance {ident} has invalid coordinates.")
    seen_performances = set()
    for segment in journeys:
        if not isinstance(segment, dict):
            raise ManageError("An itinerary segment is not a JSON object.")
        if segment.get("type") == "performance":
            ident = segment.get("performanceId")
            if ident not in ids:
                raise ManageError(
                    f"Itinerary references unknown performance {ident!r}."
                )
            seen_performances.add(ident)
        elif segment.get("type") == "travel":
            if segment.get("performanceId") not in ids:
                raise ManageError(
                    "Itinerary travel segment references an unknown performance."
                )
            if not isinstance(segment.get("routeCoordinates"), list):
                raise ManageError("Itinerary travel segment is missing route geometry.")
        else:
            raise ManageError(
                f"Unknown itinerary segment type: {segment.get('type')!r}."
            )
    if seen_performances != ids:
        missing = ", ".join(sorted(ids - seen_performances))
        raise ManageError(
            "Itinerary does not include every exported performance: " + missing
        )
    return performances, journeys


def _git_changes(paths):
    result = subprocess.run(
        ["git", "status", "--short", "--", *[str(path) for path in paths]],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        print("Unable to show Git status: " + result.stderr.strip())
        return
    print("Git changes:")
    print(result.stdout.rstrip() or "(none)")


def publish_workbook(workbook_path, config_path, performances_path=DEFAULT_PERFORMANCES,
                     journeys_path=DEFAULT_JOURNEYS, runner=subprocess.run):
    """Generate and validate both site datasets before replacing either."""
    for script in (
        ROOT / "scripts" / "update_performances.py",
        ROOT / "scripts" / "build_journeys.py",
    ):
        if not script.is_file():
            raise ManageError(f"Required publishing script is missing: {script}")
    data_dir = Path(performances_path).parent
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rob-publish-", dir=data_dir) as temp:
        staged_performances = Path(temp) / "performances.json"
        staged_journeys = Path(temp) / "journeys.json"
        commands = [
            [
                sys.executable,
                str(ROOT / "scripts" / "update_performances.py"),
                str(workbook_path),
                "--output",
                str(staged_performances),
            ],
            [
                sys.executable,
                str(ROOT / "scripts" / "build_journeys.py"),
                "--performances",
                str(staged_performances),
                "--config",
                str(config_path),
                "--output",
                str(staged_journeys),
            ],
        ]
        for command in commands:
            result = runner(
                command,
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            if result.stdout:
                print(result.stdout.rstrip())
            if result.returncode != 0:
                detail = result.stderr.strip() or result.stdout.strip()
                raise ManageError(
                    f"Publishing step failed ({Path(command[1]).name}); "
                    f"generated site data was not replaced. {detail}"
                )
        _validate_exported_files(staged_performances, staged_journeys)
        os.replace(staged_performances, performances_path)
        os.replace(staged_journeys, journeys_path)
    _git_changes([performances_path, journeys_path])
    print(
        f"Publish succeeded: validated {performances_path} and {journeys_path}."
    )


def _cmd_publish(args):
    if not args.apply:
        print("Publish preview:")
        print(
            f"1. Export {args.workbook} to data/performances.json.\n"
            "2. Build data/journeys.json using cached road routes.\n"
            "3. Validate both files before replacing generated data."
        )
        print("DRY RUN: add --apply after approving the workbook changes.")
        return 0
    publish_workbook(args.workbook, args.config)
    return 0


def _add_json_input(parser):
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--data", help="JSON object/array, or '-' to read stdin.")
    group.add_argument("--file", help="Path to a structured JSON file.")


def _add_common_arguments(parser):
    parser.add_argument(
        "--workbook", type=Path, default=DEFAULT_WORKBOOK,
        help="Master Excel workbook (default: data/RickyOnBass_Performance_Tracker.xlsx).",
    )
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG,
        help="Travel rules JSON (default: data/travel-config.json).",
    )
    parser.add_argument(
        "--geocoder-url",
        default=os.environ.get("ROB_GEOCODER_URL", ""),
        help="Optional Nominatim-compatible provider URL; no provider is called by default.",
    )
    parser.add_argument(
        "--geocoder-user-agent",
        default=os.environ.get("ROB_GEOCODER_USER_AGENT", ""),
        help="Descriptive provider User-Agent (or ROB_GEOCODER_USER_AGENT).",
    )
    parser.add_argument("--geocoder-timeout", type=float, default=10)
    parser.add_argument("--geocoder-interval", type=float, default=1)
    parser.add_argument(
        "--geocode-cache", type=Path, default=DEFAULT_GEOCODE_CACHE,
        help="Local successful city lookup cache.",
    )


def _build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "AI-assisted, preview-first management for the RickyOnBass "
            "performance workbook."
        )
    )
    subparsers = parser.add_subparsers(dest="command")

    add = subparsers.add_parser("add", help="Preview or add one performance.")
    _add_common_arguments(add)
    _add_json_input(add)
    add.add_argument("--apply", action="store_true", help="Write after approving the preview.")
    add.add_argument("--allow-duplicates", action="store_true")
    add.set_defaults(handler=lambda args: _mutate_add_or_import(args, bulk=False))

    update = subparsers.add_parser("update", help="Preview or update one performance.")
    _add_common_arguments(update)
    update.add_argument("performance_id")
    _add_json_input(update)
    update.add_argument("--apply", action="store_true")
    update.add_argument("--allow-duplicates", action="store_true")
    update.set_defaults(handler=_mutate_update)

    listing = subparsers.add_parser("list", help="List workbook performances.")
    _add_common_arguments(listing)
    listing.add_argument("--status", choices=FALLBACK_DROPDOWNS["Status"])
    listing.add_argument("--public", choices=FALLBACK_DROPDOWNS["Public"])
    listing.set_defaults(handler=_cmd_list)

    search = subparsers.add_parser("search", help="Search workbook performance fields.")
    _add_common_arguments(search)
    search.add_argument("query")
    search.set_defaults(handler=_cmd_search)

    importing = subparsers.add_parser("import", help="Preview or import structured JSON.")
    _add_common_arguments(importing)
    _add_json_input(importing)
    importing.add_argument("--apply", action="store_true")
    importing.add_argument("--allow-duplicates", action="store_true")
    importing.set_defaults(handler=lambda args: _mutate_add_or_import(args, bulk=True))

    validate = subparsers.add_parser("validate", help="Validate the workbook or a JSON import.")
    _add_common_arguments(validate)
    input_group = validate.add_mutually_exclusive_group()
    input_group.add_argument("--data", help="JSON object/array, or '-' to read stdin.")
    input_group.add_argument("--file", help="Path to structured JSON.")
    validate.set_defaults(handler=_cmd_validate)

    publish = subparsers.add_parser(
        "publish", help="Stage, generate, and validate website JSON files."
    )
    _add_common_arguments(publish)
    publish.add_argument("--apply", action="store_true")
    publish.set_defaults(handler=_cmd_publish)

    help_parser = subparsers.add_parser("help", help="Show CLI help.")
    help_parser.add_argument("topic", nargs="?")
    help_parser.set_defaults(handler=lambda args: _cmd_help(parser, subparsers, args.topic))
    return parser


def _cmd_help(parser, subparsers, topic):
    if topic and topic in subparsers.choices:
        subparsers.choices[topic].print_help()
    else:
        parser.print_help()
    return 0


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.handler(args)
    except (ManageError, OSError, ValueError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
