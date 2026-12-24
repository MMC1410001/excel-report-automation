# daily_sync.py
"""
Daily SAP sync service for the Dual Source Agreement Transposition Engine.

Schedule:  0 2 * * * /usr/bin/python3 /app/daily_sync.py >> /app/logs/sync.log 2>&1
Log file:  /app/logs/sync.log

What this script does every night:
  1. Creates main_records and eb_records tables if they don't exist
  2. Scans sap-exports/{YYYY}/{MM}/ in GCS for new files (both main_ and eb_)
  3. Registers any new files in sap_raw_files
  4. Groups main files by date -- takes the LATEST date group
  5. If that date is already loaded -> skips (nothing new)
  6. If same date has multiple files -> merges them (split parts)
  7. Handles EB in two modes:
       Mode 1 (preferred): separate eb_{date}.csv file found in GCS -> use directly
       Mode 2 (fallback):  no separate eb file -> split combined main file
                           by 'Component description' column
  8. Deletes existing month records from DB
  9. Inserts all rows using PostgreSQL COPY FROM STDIN
  10. On days 1-4 of the month -> also syncs the previous month

File naming convention (confirmed with SAP/CPI team):
  {type}_{YYYYMMDD}_{HHMMSS}.csv

  Same date  = split parts of one day's dump   -> merge all, load once
  Diff dates = each day is a new export         -> latest date replaces all

Examples:
  April 1 dump split into 3 parts (same date):
    main_20260401_143022.csv  +  main_20260401_151045.csv  +  main_20260401_163512.csv
    -> merge -> load as one batch -> date_str = "20260401"

  April 2 new file arrives (different date):
    main_20260402_091033.csv
    -> latest_date = "20260402" (different from last loaded "20260401")
    -> delete all April records -> insert from April 2 file
"""

import io
import os
import sys
import csv
import hashlib
import logging
from datetime import datetime

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

# -- Logging ---------------------------------------------------------------
os.makedirs("/app/logs", exist_ok=True)
logging.basicConfig(
    level    = logging.INFO,
    format   = "%(asctime)s  %(levelname)s  %(message)s",
    handlers = [
        logging.FileHandler("/app/logs/sync.log"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)

# -- Project imports -------------------------------------------------------
from blob_storage import (
    list_sap_export_files,
    download_and_merge_date_group,
    sap_export_exists,
    GCS_SAP_FOLDER,
)
from db import (
    DB_TYPE,
    get_connection,
    _p, _id_col, _now, _table_exists,
    register_sap_file,
    update_sap_file_stats,
    log_sync_start,
    log_sync_end,
    get_latest_synced_date,
    save_content_hash,
    hash_already_synced,
)

# -- Column names from SAP CSV headers -------------------------------------
MAIN_ID_COL = "Component description"   # identifies Main records
EB_ID_COL   = "Deal Suffix"             # identifies EB records

SAP_COLUMNS = [
    "Customer", "Region", "Depot Code",
    "GSR (Q)", "Invoiced Quantity(Q)", "Achievement % (Q)",
    "GSR (B)", "Rebate Rate", "Clear Cut CN",
    "Next Slab", "Short Fall", "Short Fall %",
    "Condonation Amount", "Total Rebate",
]

# DB columns matching SAP_COLUMNS (excluding the id column)
DB_COMMON_COLS = [
    "report_month", "report_year", "date_str",
    "customer", "region", "depot_code",
    # id column (main or eb) inserted by each function
    "gsr_q", "invoiced_quantity_q", "achievement_pct_q",
    "gsr_b", "rebate_rate", "clear_cut_cn",
    "next_slab", "short_fall", "short_fall_pct",
    "condonation_amount", "total_rebate",
]

# Maximum time gap (in hours) between two files for them to be
# considered parts of the SAME export batch.
# CPI splits large exports into multiple files sent within minutes
# of each other. A new/different export is hours or days apart.
#
# Edge case: if CPI sends part 1 at 23:59 and part 2 at 00:01,
# they cross midnight and have different calendar dates. A gap of
# 6 hours catches this safely without merging genuinely different
# exports (which would be many hours or days apart).
SAP_BATCH_GAP_HOURS = 6


def _group_files_by_batch(files: list) -> list:
    """
    Groups SAP export files into batches based on how close their
    timestamps are. Files within SAP_BATCH_GAP_HOURS of each other
    are treated as split parts of the same export batch.

    Solves the midnight edge case: if part 1 arrives at 23:59 on
    the 14th and part 2 arrives at 00:01 on the 15th, date-based
    grouping would split them into two separate groups (20260514
    and 20260515) and only the 'latest date' (20260515) would be
    loaded -- losing part 1 entirely. Time-proximity grouping keeps
    them together as one batch.

    Args:
        files: list of file dicts from list_sap_export_files(),
               each with a "timestamp" key in "YYYYMMDD_HHMMSS" format.

    Returns:
        list of batches, each batch being a list of file dicts.
        Sorted chronologically — last element is the most recent batch.

    Examples:
        Part 1 at 23:59, Part 2 at 00:01 → 1 batch (2 min gap < 6 h)
        Export A at 14:30, Export B next day at 09:00 → 2 batches
    """
    from datetime import datetime

    if not files:
        return []

    sorted_files = sorted(files, key=lambda x: x["timestamp"])
    batches      = [[sorted_files[0]]]

    for f in sorted_files[1:]:
        prev_ts = datetime.strptime(
            batches[-1][-1]["timestamp"], "%Y%m%d_%H%M%S"
        )
        curr_ts = datetime.strptime(f["timestamp"], "%Y%m%d_%H%M%S")
        gap_hrs = (curr_ts - prev_ts).total_seconds() / 3600

        if gap_hrs <= SAP_BATCH_GAP_HOURS:
            batches[-1].append(f)   # same batch — consecutive split part
        else:
            batches.append([f])     # new batch — separate export

    return batches

def _ensure_record_tables():
    """
    Creates main_records and eb_records if they don't exist.
    Called once at the start of every sync run -- safe to call repeatedly.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    id_col = _id_col()
    now    = _now()

    if not _table_exists(cursor, "main_records"):
        cursor.execute(f"""
            CREATE TABLE main_records (
                id                    {id_col},
                report_month          INT          NOT NULL,
                report_year           INT          NOT NULL,
                date_str              VARCHAR(8)   NOT NULL,
                customer              VARCHAR(100),
                region                VARCHAR(100),
                depot_code            VARCHAR(50),
                component_description VARCHAR(200),
                gsr_q                 NUMERIC(18,4),
                invoiced_quantity_q   NUMERIC(18,4),
                achievement_pct_q     NUMERIC(10,4),
                gsr_b                 NUMERIC(18,4),
                rebate_rate           NUMERIC(10,4),
                clear_cut_cn          NUMERIC(18,4),
                next_slab             NUMERIC(18,4),
                short_fall            NUMERIC(18,4),
                short_fall_pct        NUMERIC(10,4),
                condonation_amount    NUMERIC(18,4),
                total_rebate          NUMERIC(18,4),
                fetched_at            TIMESTAMP DEFAULT {now}
            )
        """)
        if DB_TYPE == "postgres":
            cursor.execute(
                "CREATE INDEX idx_main_period "
                "ON main_records (report_month, report_year)"
            )
        log.info("Created table: main_records")

    if not _table_exists(cursor, "eb_records"):
        cursor.execute(f"""
            CREATE TABLE eb_records (
                id                  {id_col},
                report_month        INT          NOT NULL,
                report_year         INT          NOT NULL,
                date_str            VARCHAR(8)   NOT NULL,
                customer            VARCHAR(100),
                region              VARCHAR(100),
                depot_code          VARCHAR(50),
                deal_suffix         VARCHAR(200),
                gsr_q               NUMERIC(18,4),
                invoiced_quantity_q NUMERIC(18,4),
                achievement_pct_q   NUMERIC(10,4),
                gsr_b               NUMERIC(18,4),
                rebate_rate         NUMERIC(10,4),
                clear_cut_cn        NUMERIC(18,4),
                next_slab           NUMERIC(18,4),
                short_fall          NUMERIC(18,4),
                short_fall_pct      NUMERIC(10,4),
                condonation_amount  NUMERIC(18,4),
                total_rebate        NUMERIC(18,4),
                fetched_at          TIMESTAMP DEFAULT {now}
            )
        """)
        if DB_TYPE == "postgres":
            cursor.execute(
                "CREATE INDEX idx_eb_period "
                "ON eb_records (report_month, report_year)"
            )
        log.info("Created table: eb_records")

    conn.commit()
    cursor.close()
    conn.close()


# -- Data helpers ----------------------------------------------------------

def _safe_num(val) -> float | None:
    """Converts a value to float. Returns None for blanks/errors."""
    if val is None:
        return None
    s = str(val).strip()
    if s in ("", "-", "N/A", "nan", "None", "NaN"):
        return None
    try:
        return float(s.replace(",", ""))
    except (ValueError, TypeError):
        return None


def _safe_str(val) -> str | None:
    """Converts a value to stripped string. Returns None for blanks."""
    if val is None:
        return None
    s = str(val).strip()
    return s if s not in ("", "nan", "None") else None


def _compute_hash(csv_bytes: bytes) -> str:
    """Returns MD5 hex digest of file content. Used for duplicate detection."""
    return hashlib.md5(csv_bytes).hexdigest()


def _delete_period(table: str, month: int, year: int) -> int:
    """Deletes all records for a month/year from the given table."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"DELETE FROM {table} "
        f"WHERE report_month={p} AND report_year={p}",
        (month, year)
    )
    deleted = cursor.rowcount
    conn.commit()
    cursor.close()
    conn.close()
    log.info(f"Deleted {deleted:,} rows from {table} ({month:02d}/{year})")
    return deleted


# -- Insert strategies -----------------------------------------------------

def _insert_postgres_copy(
    df: pd.DataFrame,
    table: str,
    file_type: str,
    month: int,
    year: int,
    date_str: str,
) -> int:
    """
    Fastest insert path for PostgreSQL: uses COPY FROM STDIN.
    Streams a TSV buffer directly into the table.
    Benchmark: ~25 seconds for 550K rows.
    """
    id_col_name = MAIN_ID_COL if file_type == "main" else EB_ID_COL
    db_id_col   = "component_description" if file_type == "main" else "deal_suffix"

    columns = (
        "report_month, report_year, date_str, "
        "customer, region, depot_code, "
        f"{db_id_col}, "
        "gsr_q, invoiced_quantity_q, achievement_pct_q, "
        "gsr_b, rebate_rate, clear_cut_cn, next_slab, "
        "short_fall, short_fall_pct, condonation_amount, total_rebate"
    )

    # Build TSV buffer -- \N is PostgreSQL's NULL in COPY format
    buf    = io.StringIO()
    writer = csv.writer(buf, delimiter="\t",
                        quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
    count  = 0

    for _, row in df.iterrows():
        def s(v):
            r = _safe_str(v)
            return r if r is not None else r"\N"

        def n(v):
            r = _safe_num(v)
            return str(r) if r is not None else r"\N"

        writer.writerow([
            month, year, date_str,
            s(row.get("Customer")),
            s(row.get("Region")),
            s(row.get("Depot Code")),
            s(row.get(id_col_name)),
            n(row.get("GSR (Q)")),
            n(row.get("Invoiced Quantity(Q)")),
            n(row.get("Achievement % (Q)")),
            n(row.get("GSR (B)")),
            n(row.get("Rebate Rate")),
            n(row.get("Clear Cut CN")),
            n(row.get("Next Slab")),
            n(row.get("Short Fall")),
            n(row.get("Short Fall %")),
            n(row.get("Condonation Amount")),
            n(row.get("Total Rebate")),
        ])
        count += 1

    buf.seek(0)
    conn   = get_connection()
    cursor = conn.cursor()
    cursor.copy_expert(
        f"COPY {table} ({columns}) "
        f"FROM STDIN WITH (FORMAT TEXT, NULL '\\N', DELIMITER '\t')",
        buf
    )
    conn.commit()
    cursor.close()
    conn.close()
    return count


def _insert_executemany(
    df: pd.DataFrame,
    table: str,
    file_type: str,
    month: int,
    year: int,
    date_str: str,
) -> int:
    """
    Fallback insert for SQL Server: batched executemany.
    Benchmark: ~3-5 minutes for 550K rows.
    """
    id_col_name = MAIN_ID_COL if file_type == "main" else EB_ID_COL
    db_id_col   = "component_description" if file_type == "main" else "deal_suffix"
    p           = _p()

    cols = (
        f"report_month, report_year, date_str, "
        f"customer, region, depot_code, {db_id_col}, "
        f"gsr_q, invoiced_quantity_q, achievement_pct_q, "
        f"gsr_b, rebate_rate, clear_cut_cn, next_slab, "
        f"short_fall, short_fall_pct, condonation_amount, total_rebate"
    )
    sql = (
        f"INSERT INTO {table} ({cols}) "
        f"VALUES ({','.join([p]*18)})"
    )

    conn   = get_connection()
    cursor = conn.cursor()
    batch  = []
    total  = 0

    for _, row in df.iterrows():
        batch.append((
            month, year, date_str,
            _safe_str(row.get("Customer")),
            _safe_str(row.get("Region")),
            _safe_str(row.get("Depot Code")),
            _safe_str(row.get(id_col_name)),
            _safe_num(row.get("GSR (Q)")),
            _safe_num(row.get("Invoiced Quantity(Q)")),
            _safe_num(row.get("Achievement % (Q)")),
            _safe_num(row.get("GSR (B)")),
            _safe_num(row.get("Rebate Rate")),
            _safe_num(row.get("Clear Cut CN")),
            _safe_num(row.get("Next Slab")),
            _safe_num(row.get("Short Fall")),
            _safe_num(row.get("Short Fall %")),
            _safe_num(row.get("Condonation Amount")),
            _safe_num(row.get("Total Rebate")),
        ))
        if len(batch) >= 2000:
            cursor.executemany(sql, batch)
            total += len(batch)
            batch  = []

    if batch:
        cursor.executemany(sql, batch)
        total += len(batch)

    conn.commit()
    cursor.close()
    conn.close()
    return total


def _bulk_insert(
    df: pd.DataFrame,
    table: str,
    file_type: str,
    month: int,
    year: int,
    date_str: str,
) -> int:
    """Routes to the fastest insert strategy for the current DB."""
    if DB_TYPE == "postgres":
        return _insert_postgres_copy(df, table, file_type, month, year, date_str)
    else:
        return _insert_executemany(df, table, file_type, month, year, date_str)


def _insert_master_if_new(
    df: pd.DataFrame,
    file_type: str,
    month: int,
    year: int,
    date_str: str,
) -> int:
    """
    Appends rows to main_master or eb_master ONLY if this
    date_str has not already been loaded for this period.
    Never deletes -- this is the permanent historical record.
    Returns rows inserted, or 0 if already exists (skipped).
    """
    master_table = "main_master" if file_type == "main" else "eb_master"

    # Check if this exact date snapshot already exists in master
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"SELECT COUNT(*) FROM {master_table} "
        f"WHERE report_month={p} AND report_year={p} AND date_str={p}",
        (month, year, date_str)
    )
    already_exists = cursor.fetchone()[0] > 0
    cursor.close()
    conn.close()

    if already_exists:
        log.info(
            f"Master: date_str={date_str} already in {master_table} -- skipping"
        )
        return 0

    # Insert this date's snapshot into master
    rows = _bulk_insert(df, master_table, file_type, month, year, date_str)
    log.info(
        f"Master: inserted {rows:,} rows into {master_table} "
        f"(date_str={date_str}) -- permanent record"
    )
    return rows


# -- Core sync -------------------------------------------------------------

def _split_combined_df(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Fallback: used when CPI sends one combined file containing both
    Main and EB records mixed together.

    Splitting rule (confirmed with SAP team):
      - Component description is FILLED  -> Main record
      - Component description is EMPTY   -> EB record

    Returns (df_main, df_eb) as separate DataFrames.

    NOTE: If CPI sends separate main_ and eb_ files, this function
    is NOT called -- each file is used directly.
    """
    comp_col = "Component description"

    if comp_col not in df.columns:
        log.warning(
            f"Column '{comp_col}' not found in CSV -- "
            f"cannot split main/EB. Treating all rows as main."
        )
        return df, pd.DataFrame(columns=df.columns)

    # Filled = non-null and non-empty string
    is_main = df[comp_col].notna() & (df[comp_col].astype(str).str.strip() != "")
    df_main = df[is_main].reset_index(drop=True)
    df_eb   = df[~is_main].reset_index(drop=True)

    # FIX: changed unicode arrow to ASCII -> to avoid Windows cp1252 error
    log.info(
        f"Split combined file -> "
        f"main: {len(df_main):,} rows | eb: {len(df_eb):,} rows "
        f"(total: {len(df):,})"
    )
    return df_main, df_eb


def sync_combined(
    month: int,
    year:  int,
    force: bool = False,
) -> dict:
    """
    Downloads SAP export files for a month and inserts into DB.

    Handles two CPI delivery modes automatically:
      Mode 1 -- Separate files (preferred):
        main_{date}.csv  -- all main records
        eb_{date}.csv    -- all EB records
        Both files are downloaded and loaded independently.

      Mode 2 -- Combined file (fallback):
        main_{date}.csv  -- main + EB rows mixed together
        Split by 'Component description': filled=main, empty=EB.

    force=True bypasses both the date-skip check and the duplicate
    hash check. Use once after fixing a bad file or failed run,
    then revert to force=False.

    Returns:
    {
      "status"     : "success" | "skipped" | "duplicate" | "failed",
      "date_str"   : "20260501",
      "files_used" : 2,
      "main_rows"  : 511897,
      "eb_rows"    : 45230,
      "error"      : "..." (only on failure)
    }
    """
    log_id_main = log_sync_start(month, year, "main")
    log_id_eb   = log_sync_start(month, year, "eb")

    result = {
        "status":     "skipped",
        "date_str":   None,
        "files_used": 0,
        "main_rows":  0,
        "eb_rows":    0,
    }

    try:
        # 1. Check whether any main files exist in GCS
        if not sap_export_exists("main", year, month):
            msg = f"No SAP main files in GCS for {month:02d}/{year}"
            log.warning(msg)
            log_sync_end(log_id_main, "", 0, 0, "skipped", msg)
            log_sync_end(log_id_eb,   "", 0, 0, "skipped", msg)
            return result

        # 2. List and register main_ files
        all_main_files = list_sap_export_files("main", year, month)
        new_reg = 0
        for f in all_main_files:
            rid = register_sap_file(
                month     = month,
                year      = year,
                file_type = "main",
                date_str  = f["date"],
                timestamp = f["timestamp"],
                blob_path = f["blob_path"],
            )
            if rid != -1:
                new_reg += 1

        # FIX: also list and register eb_ files separately
        # Previously only main_ files were ever listed -- eb_ files were
        # ignored entirely, causing eb_records to always be 0 rows when
        # CPI sends them as a separate file.
        all_eb_files = list_sap_export_files("eb", year, month)
        for f in all_eb_files:
            rid = register_sap_file(
                month     = month,
                year      = year,
                file_type = "eb",
                date_str  = f["date"],
                timestamp = f["timestamp"],
                blob_path = f["blob_path"],
            )
            if rid != -1:
                new_reg += 1

        if new_reg:
            log.info(f"Registered {new_reg} new file(s) for {month:02d}/{year}")

        # 3. Group main files into batches by time proximity.
        #
        # Why not group by date?
        # CPI sometimes sends split parts that cross midnight:
        #   part 1 → main_20260514_235900.csv  (11:59 PM, date=20260514)
        #   part 2 → main_20260515_000100.csv  (12:01 AM, date=20260515)
        # Date-based grouping splits these into two groups and only
        # loads the latest date (20260515) -- losing part 1 entirely.
        # Time-proximity grouping keeps them together (2 min gap < 6 h).
        main_batches      = _group_files_by_batch(all_main_files)
        latest_main_group = main_batches[-1]           # most recent batch
        latest_date       = max(f["date"] for f in latest_main_group)
        result["date_str"] = latest_date

        log.info(
            f"{month:02d}/{year} -- latest batch date: {latest_date}, "
            f"main files in group: {len(latest_main_group)}"
        )
        for f in latest_main_group:
            log.info(f"  {f['filename']}")

        if len(main_batches) > 1:
            skipped = sum(len(b) for b in main_batches[:-1])
            log.info(
                f"  ({skipped} older file(s) in {len(main_batches)-1} "
                f"earlier batch(es) -- superseded by latest batch)"
            )

        # 3b. Group EB files by time proximity and find the batch
        #     closest to the latest main batch.
        eb_batches      = _group_files_by_batch(all_eb_files)
        latest_eb_group = []

        if eb_batches:
            from datetime import datetime
            _main_latest_ts = datetime.strptime(
                max(f["timestamp"] for f in latest_main_group),
                "%Y%m%d_%H%M%S"
            )
            # Pick the EB batch whose latest file is closest in time
            # to the latest main file — handles midnight cross-over
            # for EB split parts too.
            def _batch_gap(batch):
                _eb_ts = datetime.strptime(
                    max(f["timestamp"] for f in batch), "%Y%m%d_%H%M%S"
                )
                return abs((_main_latest_ts - _eb_ts).total_seconds())

            closest_eb_batch  = min(eb_batches, key=_batch_gap)
            _closest_gap_hrs  = _batch_gap(closest_eb_batch) / 3600
            _closest_eb_date  = max(f["date"] for f in closest_eb_batch)

            if _closest_gap_hrs <= SAP_BATCH_GAP_HOURS:
                latest_eb_group = closest_eb_batch
                log.info(
                    f"EB batch matched for date {_closest_eb_date} "
                    f"({len(latest_eb_group)} file(s), "
                    f"{_closest_gap_hrs:.1f}h gap from main batch)"
                )
            else:
                # No EB batch close in time -- use the most recent one
                # as a fallback (e.g. EB file not re-uploaded after main
                # was re-uploaded with a new date).
                latest_eb_group = eb_batches[-1]
                _fallback_date  = max(f["date"] for f in latest_eb_group)
                log.info(
                    f"No EB batch within {SAP_BATCH_GAP_HOURS}h of main "
                    f"batch -- using latest available EB batch "
                    f"(date {_fallback_date}, "
                    f"{len(latest_eb_group)} file(s), "
                    f"{_closest_gap_hrs:.1f}h gap)"
                )
            for f in latest_eb_group:
                log.info(f"  {f['filename']}")
        else:
            log.info(
                f"No separate EB file found -- "
                f"will split from combined main file"
            )

        # 4. Skip if this date is already successfully loaded for both tables
        if not force:
            last_main = get_latest_synced_date(month, year, "main")
            last_eb   = get_latest_synced_date(month, year, "eb")
            if last_main == latest_date and last_eb == latest_date:
                log.info(
                    f"date_str={latest_date} already loaded for "
                    f"both main and eb -- skipping"
                )
                log_sync_end(log_id_main, latest_date, 0, 0, "skipped",
                             f"Already loaded date={latest_date}")
                log_sync_end(log_id_eb,   latest_date, 0, 0, "skipped",
                             f"Already loaded date={latest_date}")
                return result

        # 5. Download main file(s)
        main_csv_bytes = download_and_merge_date_group(latest_main_group)
        df_raw = pd.read_csv(
            io.BytesIO(main_csv_bytes),
            on_bad_lines="skip",
            low_memory=False,
        )
        df_raw.columns = df_raw.columns.str.strip()
        log.info(
            f"Main CSV loaded: {len(df_raw):,} rows "
            f"from {len(latest_main_group)} file(s)"
        )

        # 5a. Save content hash for main file(s)
        main_hash = _compute_hash(main_csv_bytes)
        for f in latest_main_group:
            save_content_hash(f["blob_path"], main_hash)

        # 6. Get df_main and df_eb depending on delivery mode
        if latest_eb_group:
            # ── Mode 1: separate eb_ file exists ──────────────────────
            eb_csv_bytes = download_and_merge_date_group(latest_eb_group)
            df_eb_raw = pd.read_csv(
                io.BytesIO(eb_csv_bytes),
                on_bad_lines="skip",
                low_memory=False,
            )
            df_eb_raw.columns = df_eb_raw.columns.str.strip()
            log.info(
                f"EB CSV loaded: {len(df_eb_raw):,} rows "
                f"from {len(latest_eb_group)} file(s)"
            )

            # Save content hash for eb file(s)
            eb_hash = _compute_hash(eb_csv_bytes)
            for f in latest_eb_group:
                save_content_hash(f["blob_path"], eb_hash)

            # Always split the main file — it may contain EB records
            # mixed in (Component description empty = EB row).
            # CPI sometimes sends the same EB data in both the combined
            # main file AND a separate eb_ file, causing duplicates.
            df_main, df_eb_from_main = _split_combined_df(df_raw)

            if len(df_eb_from_main) > 0:
                # Main file had EB rows mixed in.
                # Combine both EB sources and deduplicate by
                # Customer + Deal Suffix so duplicates are not
                # double-inserted into eb_records.
                log.info(
                    f"Main file contained {len(df_eb_from_main):,} EB "
                    f"row(s) -- checking for duplicates against separate "
                    f"EB file ({len(df_eb_raw):,} rows)"
                )
                combined_eb  = pd.concat(
                    [df_eb_from_main, df_eb_raw], ignore_index=True
                )
                before_dedup = len(combined_eb)
                _dup_keys    = [
                    c for c in ["Customer", "Deal Suffix"]
                    if c in combined_eb.columns
                ]
                if _dup_keys:
                    combined_eb = combined_eb.drop_duplicates(
                        subset=_dup_keys, keep="first"
                    )
                n_dupes = before_dedup - len(combined_eb)
                if n_dupes > 0:
                    log.info(
                        f"Duplicate EB records removed: {n_dupes:,} "
                        f"({before_dedup:,} combined -> "
                        f"{len(combined_eb):,} unique)"
                    )
                else:
                    log.info(
                        f"No duplicate EB records -- all "
                        f"{len(combined_eb):,} unique"
                    )
                df_eb = combined_eb
            else:
                # Main file is purely main records -- use separate EB file
                log.info(
                    f"Main file contains only main records -- "
                    f"using separate EB file directly"
                )
                df_main = df_raw
                df_eb   = df_eb_raw

            log.info(
                f"Final -- main: {len(df_main):,} | eb: {len(df_eb):,} rows"
            )

            # FIX: duplicate check -- only skip if BOTH files are duplicates.
            # Previously a single success log entry for any date could block
            # a new file from a different date.
            if not force:
                main_dup = hash_already_synced(
                    main_hash, "main", month, year, latest_date)
                eb_dup   = hash_already_synced(
                    eb_hash,   "eb",   month, year, latest_date)
                if main_dup and eb_dup:
                    log.warning(
                        f"DUPLICATE DETECTED -- "
                        f"main: {main_dup['blob_path']} | "
                        f"eb: {eb_dup['blob_path']} -- "
                        f"both already synced. Skipping."
                    )
                    log_sync_end(log_id_main, latest_date,
                                 len(latest_main_group), 0, "duplicate",
                                 f"Duplicate of {main_dup['blob_path']}")
                    log_sync_end(log_id_eb,   latest_date,
                                 len(latest_eb_group), 0, "duplicate",
                                 f"Duplicate of {eb_dup['blob_path']}")
                    result.update({
                        "status":     "duplicate",
                        "files_used": len(latest_main_group) + len(latest_eb_group),
                    })
                    return result

        else:
            # ── Mode 2: combined file -- split by Component description ──
            if not force:
                duplicate = hash_already_synced(
                    main_hash, "main", month, year, latest_date)
                if duplicate:
                    log.warning(
                        f"DUPLICATE DETECTED -- same content as "
                        f"{duplicate['blob_path']} (already synced). Skipping."
                    )
                    log_sync_end(log_id_main, latest_date,
                                 len(latest_main_group), 0, "duplicate",
                                 f"Duplicate of {duplicate['blob_path']}")
                    log_sync_end(log_id_eb,   latest_date,
                                 len(latest_main_group), 0, "duplicate",
                                 f"Duplicate of {duplicate['blob_path']}")
                    result.update({
                        "status":       "duplicate",
                        "files_used":   len(latest_main_group),
                        "duplicate_of": duplicate["blob_path"],
                    })
                    return result

            df_main, df_eb = _split_combined_df(df_raw)

        # 7. Delete existing records for this month (both tables)
        _delete_period("main_records", month, year)
        _delete_period("eb_records",   month, year)

        # 8. Insert main records
        main_rows = _bulk_insert(
            df_main, "main_records", "main", month, year, latest_date)
        log.info(f"Inserted {main_rows:,} rows into main_records")

        # 9. Insert EB records
        eb_rows = _bulk_insert(
            df_eb, "eb_records", "eb", month, year, latest_date)
        log.info(f"Inserted {eb_rows:,} rows into eb_records")

        # 10. Write to master tables (append-only -- never deleted)
        _insert_master_if_new(df_main, "main", month, year, latest_date)
        _insert_master_if_new(df_eb,   "eb",   month, year, latest_date)

        # 11. Update file stats in sap_raw_files
        main_kb = len(main_csv_bytes) // 1024
        for f in latest_main_group:
            update_sap_file_stats(
                month, year, "main",
                f["timestamp"],
                max(1, main_rows // len(latest_main_group)),
                max(1, main_kb   // len(latest_main_group)),
            )
        if latest_eb_group:
            eb_kb = len(eb_csv_bytes) // 1024
            for f in latest_eb_group:
                update_sap_file_stats(
                    month, year, "eb",
                    f["timestamp"],
                    max(1, eb_rows // len(latest_eb_group)),
                    max(1, eb_kb   // len(latest_eb_group)),
                )

        # 12. Log success for both
        log_sync_end(log_id_main, latest_date,
                     len(latest_main_group), main_rows, "success")
        log_sync_end(log_id_eb,   latest_date,
                     len(latest_eb_group) if latest_eb_group
                     else len(latest_main_group),
                     eb_rows, "success")

        result.update({
            "status":     "success",
            "files_used": len(latest_main_group) + len(latest_eb_group),
            "main_rows":  main_rows,
            "eb_rows":    eb_rows,
        })

    except Exception as e:
        log.error(f"Sync failed -- {month:02d}/{year}: {e}", exc_info=True)
        log_sync_end(log_id_main, result.get("date_str") or "", 0, 0, "failed", str(e))
        log_sync_end(log_id_eb,   result.get("date_str") or "", 0, 0, "failed", str(e))
        result.update({"status": "failed", "error": str(e)})

    return result


# -- Entrypoint ------------------------------------------------------------

def main():
    now   = datetime.now()
    month = now.month
    year  = now.year
    day   = now.day

    log.info("=" * 60)
    log.info(f"Daily sync started -- {now.strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 60)

    # Create record tables if they don't exist yet
    _ensure_record_tables()

    # Sync current month
    log.info(f"--- COMBINED SYNC -- {month:02d}/{year} ---")
    r = sync_combined(month, year)
    log.info(f"Result: {r}")

    # Days 1-4: also sync previous month to catch any late SAP updates
    if day <= 4:
        prev_month = month - 1 if month > 1 else 12
        prev_year  = year      if month > 1 else year - 1
        log.info(
            f"Day {day} of month -- syncing previous month "
            f"{prev_month:02d}/{prev_year} as well"
        )
        log.info(f"--- COMBINED SYNC -- {prev_month:02d}/{prev_year} ---")
        r = sync_combined(prev_month, prev_year)
        log.info(f"Result: {r}")

    log.info("=" * 60)
    log.info("Sync complete")
    log.info("=" * 60)


if __name__ == "__main__":
    main()