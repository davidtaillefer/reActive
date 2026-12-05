#!/usr/bin/env python3
"""Audit activity database start times against their HRM/TCX files.

By default this script is read-only. Pass --fix to replace mismatched database
start times with their HRM/TCX values. Pass --undo-timezone-only-from-csv to
restore TIMEZONE-only records using original values captured in a CSV.
"""

import argparse
import csv
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pymysql
from dotenv import load_dotenv


load_dotenv()

# Ensure imports such as app.utils work whether the script is launched from
# the backend directory or any other working directory.
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def utc_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def same_hour_minute(left, right):
    """Return True when date, hour, and minute match, ignoring seconds/microseconds."""
    left = utc_datetime(left)
    right = utc_datetime(right)
    if left is None or right is None:
        return False
    return (
        left.year == right.year
        and left.month == right.month
        and left.day == right.day
        and left.hour == right.hour
        and left.minute == right.minute
    )


def iso_utc(value):
    value = utc_datetime(value)
    if value is None:
        return "<missing>"
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def db_datetime(value):
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds").replace("+00:00", "")
    return str(value) if value is not None else "<missing>"


def semicircle_to_degrees(value):
    if not isinstance(value, (int, float)):
        return None
    return value * 180.0 / 2147483648.0


def find_hrm_file(hrm_name, base_data_dir, fit_dirs, tcx_dirs):
    hrm_name = os.path.basename(hrm_name)
    suffix = Path(hrm_name).suffix.lower()

    candidates = []
    if suffix == ".fit":
        candidates.extend(fit_dirs)
    elif suffix == ".tcx":
        candidates.extend(tcx_dirs)

    candidates.extend([
        base_data_dir / "gps" / "fit",
        base_data_dir / "gps" / "tcx",
        base_data_dir / "fit",
        base_data_dir / "tcx",
    ])

    for directory in candidates:
        path = directory / hrm_name
        if path.is_file():
            return path

    # Also handle deployments that keep GPS files in the repository data folder.
    repository_fallback = base_data_dir.parent / "data" / "gps"
    candidates = [repository_fallback / "fit", repository_fallback / "tcx"]
    for directory in candidates:
        path = directory / hrm_name
        if path.is_file():
            return path

    return None


def parse_fit_start(path, get_timezone):
    from garmin_fit_sdk import Decoder, Stream

    messages, errors = Decoder(Stream.from_file(str(path))).read()

    start_time = None
    lat = None
    lon = None

    sessions = messages.get("session_mesgs", []) or []
    if sessions:
        session = sessions[0]
        start_time = session.get("start_time")
        lat = semicircle_to_degrees(session.get("start_position_lat"))
        lon = semicircle_to_degrees(session.get("start_position_long"))

    if start_time is None:
        for record in messages.get("record_mesgs", []) or []:
            if record.get("timestamp") is not None:
                start_time = record.get("timestamp")
                lat = lat if lat is not None else semicircle_to_degrees(record.get("position_lat"))
                lon = lon if lon is not None else semicircle_to_degrees(record.get("position_long"))
                break

    if lat is None or lon is None:
        for record in messages.get("record_mesgs", []) or []:
            candidate_lat = semicircle_to_degrees(record.get("position_lat"))
            candidate_lon = semicircle_to_degrees(record.get("position_long"))
            if candidate_lat is not None and candidate_lon is not None:
                lat, lon = candidate_lat, candidate_lon
                break

    hrm_timezone = get_timezone(lat, lon) if lat is not None and lon is not None else None
    return utc_datetime(start_time), hrm_timezone, errors


def parse_tcx_start(path, get_timezone):
    import xmltodict

    with path.open("r", encoding="utf-8") as handle:
        tcx = xmltodict.parse(handle.read())

    activity = tcx["TrainingCenterDatabase"]["Activities"]["Activity"]
    if isinstance(activity, list):
        activity = activity[0]

    start_time = None
    start_time = activity.get("Id")

    laps = activity.get("Lap", [])
    if not isinstance(laps, list):
        laps = [laps]

    lat = None
    lon = None

    for lap in laps:
        if start_time is None:
            start_time = lap.get("@StartTime") or lap.get("StartTime")

        track = lap.get("Track", {})
        points = track.get("Trackpoint", []) if isinstance(track, dict) else []
        if not isinstance(points, list):
            points = [points]

        for point in points:
            position = point.get("Position", {}) if isinstance(point, dict) else {}
            try:
                lat = float(position.get("LatitudeDegrees"))
                lon = float(position.get("LongitudeDegrees"))
                break
            except (TypeError, ValueError):
                continue
        if lat is not None:
            break

    hrm_timezone = get_timezone(lat, lon) if lat is not None and lon is not None else None
    return utc_datetime(start_time), hrm_timezone, []


def parse_hrm_start(path, get_timezone):
    suffix = path.suffix.lower()
    if suffix == ".fit":
        return parse_fit_start(path, get_timezone)
    if suffix == ".tcx":
        return parse_tcx_start(path, get_timezone)
    raise ValueError(f"Unsupported HRM file type: {suffix}")


def main():
    parser = argparse.ArgumentParser(
        description="Find database activities whose start date/time or timezone differs from their HRM file."
    )
    parser.add_argument("--base-data-dir", default=os.getenv("BASE_DATA_DIR", "/mnt/data"))
    parser.add_argument("--fit-dir", action="append", default=[])
    parser.add_argument("--tcx-dir", action="append", default=[])
    parser.add_argument("--include-second", action="store_true", help="also check secondhrmfile")
    parser.add_argument("--fix", action="store_true", help="update mismatched activity start times from HRM files")
    parser.add_argument("--undo-timezone-only-from-csv", metavar="CSV", help="restore TIMEZONE-only rows using original values from this CSV")
    parser.add_argument("--undo-dry-run", action="store_true", help="preview CSV rollback counts without updating the database")
    parser.add_argument("--csv", help="optional CSV output path")
    parser.add_argument("--db-host", default=os.getenv("DB_HOST", "127.0.0.1"))
    parser.add_argument("--db-port", type=int, default=int(os.getenv("DB_PORT", "3306") or "3306"))
    parser.add_argument("--db-name", default=os.getenv("DB_NAME", os.getenv("MYSQL_DATABASE_DB")))
    parser.add_argument("--db-user", default=os.getenv("DB_USER", os.getenv("MYSQL_DATABASE_USER")))
    parser.add_argument("--db-password", default=os.getenv("DB_PASSWORD", os.getenv("MYSQL_DATABASE_PASSWORD", "")))
    args = parser.parse_args()

    if not args.db_name or not args.db_user:
        print("Database name and user are required. Set DB_NAME and DB_USER or pass --db-name and --db-user.", file=sys.stderr)
        return 2

    from app.utils import get_timezone

    base_data_dir = Path(args.base_data_dir)
    fit_dirs = [Path(path) for path in args.fit_dir]
    tcx_dirs = [Path(path) for path in args.tcx_dir]

    conn = pymysql.connect(
        host=args.db_host,
        port=args.db_port,
        user=args.db_user,
        password=args.db_password,
        database=args.db_name,
        cursorclass=pymysql.cursors.DictCursor,
    )

    if args.undo_timezone_only_from_csv:
        mode = "Previewing" if args.undo_dry_run else "Restoring"
        print(f"{mode} TIMEZONE-only values from CSV: {args.undo_timezone_only_from_csv}")
        try:
            restored, skipped, rollback_rows = restore_timezone_only_from_csv(
                conn,
                args.undo_timezone_only_from_csv,
                dry_run=args.undo_dry_run,
            )
            action = "would restore" if args.undo_dry_run else "restored"
            print(f"CSV rollback: {restored} record(s) {action}; {skipped} record(s) skipped.")
            if args.undo_dry_run:
                print("Files that would be rolled back:")
                print("activity_id\thrm_filename\toriginal_database_start\toriginal_database_timezone")
                for rollback_row in rollback_rows:
                    print("\t".join(str(value) for value in (
                        rollback_row["activity_id"],
                        rollback_row["hrm_filename"],
                        rollback_row["database_start"],
                        rollback_row["database_timezone"],
                    )))
            return 0
        except Exception as exc:
            conn.rollback()
            print(f"Error rolling back from CSV: {exc}", file=sys.stderr)
            return 1
        finally:
            conn.close()

    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT id, name, date, timezone, hrmfile, secondhrmfile
                FROM activities
                WHERE (hrmfile IS NOT NULL AND hrmfile != '')
                   OR (secondhrmfile IS NOT NULL AND secondhrmfile != '')
                ORDER BY date ASC, id ASC
            """)
            activities = cursor.fetchall()
    except Exception:
        conn.close()
        raise

    print("Activities checked; mismatches shown below.")
    print("activity_id\tactivity_name\thrm_filename\tdatabase_start\tdatabase_timezone\thrm_start\thrm_timezone\tmismatch")

    mismatches = []
    checked = 0
    missing_files = []

    for activity in activities:
        hrm_names = [activity.get("hrmfile")]
        if args.include_second:
            hrm_names.append(activity.get("secondhrmfile"))

        for hrm_name in hrm_names:
            if not hrm_name:
                continue
            checked += 1
            hrm_path = find_hrm_file(hrm_name, base_data_dir, fit_dirs, tcx_dirs)
            if hrm_path is None:
                missing_files.append((activity["id"], hrm_name))
                continue

            try:
                hrm_start, hrm_timezone, errors = parse_hrm_start(hrm_path, get_timezone)
            except Exception as exc:
                print(f"PARSE_ERROR\t{activity.get('name') or ''}\t{hrm_name}\t{exc}", file=sys.stderr)
                continue

            db_start = utc_datetime(activity.get("date"))
            db_timezone = activity.get("timezone")

            # The audit intentionally reports START mismatches only. Timezone
            # differences are handled separately by --undo-timezone-only.
            start_matches = same_hour_minute(db_start, hrm_start)
            if start_matches:
                continue

            mismatch = "START"

            row = {
                "activity_id": activity["id"],
                "activity_name": activity.get("name") or "",
                "hrm_filename": hrm_name,
                "database_start": db_datetime(activity.get("date")),
                "database_timezone": db_timezone or "<missing>",
                "hrm_start": iso_utc(hrm_start),
                "hrm_timezone": hrm_timezone or "<missing>",
                "mismatch": mismatch,
                "hrm_start_db": hrm_start.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S") if hrm_start else None,
            }
            mismatches.append(row)
            print("\t".join(str(row[column]) for column in (
                "activity_id", "activity_name", "hrm_filename", "database_start",
                "database_timezone", "hrm_start", "hrm_timezone", "mismatch"
            )))

    print(f"\nSummary: {len(activities)} database activities found; {checked} HRM association(s) checked; {len(mismatches)} mismatch(es); {len(missing_files)} missing file(s).")

    if missing_files:
        print("Missing HRM files:")
        for activity_id, hrm_name in missing_files:
            print(f"  activity {activity_id}: {hrm_name}")

    if args.csv:
        fieldnames = [
            "activity_id", "activity_name", "hrm_filename", "database_start",
            "database_timezone", "hrm_start", "hrm_timezone", "mismatch",
        ]
        with open(args.csv, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(mismatches)
        print(f"CSV written to {args.csv}")

    if args.fix and mismatches:
        # An activity may have both a primary and second HRM file; apply its
        # first reported mismatch once so updates are deterministic.
        fix_by_activity = {}
        for mismatch in mismatches:
            fix_by_activity.setdefault(mismatch["activity_id"], mismatch)

        if fix_by_activity:
            print("Updating database start times for mismatches...")
            try:
                with conn.cursor() as cursor:
                    for mismatch in fix_by_activity.values():
                        cursor.execute("""
                            UPDATE activities
                            SET date = %s
                            WHERE id = %s
                        """, (
                            mismatch["hrm_start_db"],
                            mismatch["activity_id"],
                        ))
                conn.commit()
                print(f"Updated {len(fix_by_activity)} activity record(s).")
            except Exception as exc:
                conn.rollback()
                print(f"Error updating database: {exc}", file=sys.stderr)

    conn.close()

    return 0


def database_datetime(value):
    """Convert a CSV database_start value into MySQL DATETIME text or None."""
    if not value or value == "<missing>":
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


def restore_timezone_only_from_csv(conn, csv_path, dry_run=False):
    """Restore TIMEZONE-only rows using the original values stored in a CSV."""
    restored = 0
    skipped = 0
    rollback_rows = []

    with open(csv_path, "r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {"activity_id", "database_start", "database_timezone", "hrm_timezone", "mismatch"}
        missing_columns = required.difference(reader.fieldnames or [])
        if missing_columns:
            raise ValueError(
                "CSV is missing required column(s): " + ", ".join(sorted(missing_columns))
            )

        with conn.cursor() as cursor:
            for row in reader:
                if row.get("mismatch", "").strip() != "TIMEZONE":
                    continue

                try:
                    activity_id = int(row["activity_id"])
                except (TypeError, ValueError):
                    skipped += 1
                    continue

                original_start = database_datetime(row.get("database_start"))
                original_timezone = row.get("database_timezone", "")
                if original_timezone == "<missing>":
                    original_timezone = None

                cursor.execute(
                    "SELECT timezone, date FROM activities WHERE id = %s",
                    (activity_id,),
                )
                current = cursor.fetchone()
                if not current:
                    skipped += 1
                    continue

                # Restore the exact CSV values for this activity, even if the
                # timezone was changed by the erroneous fix.
                if not dry_run:
                    cursor.execute("""
                        UPDATE activities
                        SET date = %s, timezone = %s
                        WHERE id = %s
                    """, (original_start, original_timezone, activity_id))
                else:
                    rollback_rows.append({
                        "activity_id": activity_id,
                        "hrm_filename": row.get("hrm_filename", ""),
                        "database_start": row.get("database_start", ""),
                        "database_timezone": row.get("database_timezone", ""),
                    })
                restored += 1

    if not dry_run:
        conn.commit()
    return restored, skipped, rollback_rows


if __name__ == "__main__":
    raise SystemExit(main())
