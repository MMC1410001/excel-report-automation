# db.py
"""
Database layer for the Dual Source Agreement Transposition Engine.
Supports PostgreSQL (GCP production) and SQL Server (Azure legacy).

Tables:
  Existing (unchanged):
    report_periods   — which month/years have been processed
    raw_files        — manual upload CSV blob paths
    output_versions  — generated Excel blob paths + config JSON

  New (SAP integration):
    sap_raw_files    — every CSV file CPI drops into sap-exports/
    sap_sync_log     — every daily_sync.py run (status, rows, timing)

  New (created by daily_sync.py on first run):
    main_records     — all Main file rows from SAP, by month/year
    eb_records       — all EB file rows from SAP, by month/year
"""

import os
from dotenv import load_dotenv

load_dotenv()

DB_TYPE = os.getenv("DB_TYPE", "sqlserver").lower()


# ── Connection ────────────────────────────────────────────────────────

def get_connection():
    if DB_TYPE == "postgres":
        import psycopg2
        return psycopg2.connect(
            host     = os.getenv("DB_HOST"),
            database = os.getenv("DB_NAME"),
            user     = os.getenv("DB_USER"),
            password = os.getenv("DB_PASSWORD"),
            port     = os.getenv("DB_PORT", "5432"),
            sslmode  = "disable",
        )
    else:
        import pyodbc
        conn_str = (
            f"DRIVER={{ODBC Driver 18 for SQL Server}};"
            f"SERVER={os.getenv('AZURE_SQL_SERVER')};"
            f"DATABASE={os.getenv('AZURE_SQL_DATABASE')};"
            f"UID={os.getenv('AZURE_SQL_USER')};"
            f"PWD={os.getenv('AZURE_SQL_PASSWORD')};"
            "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
        )
        return pyodbc.connect(conn_str)


# ── SQL dialect helpers ───────────────────────────────────────────────

def _p():
    """Parameter placeholder: %s (postgres) or ? (sql server)."""
    return "%s" if DB_TYPE == "postgres" else "?"


def _id_col():
    """Auto-increment primary key syntax."""
    return "SERIAL PRIMARY KEY" if DB_TYPE == "postgres" \
        else "INT IDENTITY(1,1) PRIMARY KEY"


def _now():
    """Current timestamp function."""
    return "NOW()" if DB_TYPE == "postgres" else "GETDATE()"


def _table_exists(cursor, table_name: str) -> bool:
    """Returns True if the table exists in the database."""
    if DB_TYPE == "postgres":
        cursor.execute(
            "SELECT EXISTS (SELECT FROM information_schema.tables "
            "WHERE table_name = %s)",
            (table_name,)
        )
    else:
        cursor.execute(
            "SELECT COUNT(*) FROM sysobjects WHERE name=? AND xtype='U'",
            (table_name,)
        )
    return bool(cursor.fetchone()[0])


def _top1(order_by: str) -> tuple:
    """Returns (SELECT prefix, ORDER BY suffix) for a TOP 1 query."""
    if DB_TYPE == "postgres":
        return "SELECT", f"ORDER BY {order_by} LIMIT 1"
    else:
        return "SELECT TOP 1", f"ORDER BY {order_by}"


# ── Schema initialisation ─────────────────────────────────────────────

def init_db():
    """
    Creates all tables if they do not exist.
    Safe to call on every app startup — skips tables already present.
    Does NOT create main_records or eb_records (daily_sync.py does that).
    """
    conn   = get_connection()
    cursor = conn.cursor()
    id_col = _id_col()
    now    = _now()

    # ── Existing tables ───────────────────────────────────────────────
    if not _table_exists(cursor, "report_periods"):
        cursor.execute(f"""
            CREATE TABLE report_periods (
                id           {id_col},
                report_month INT NOT NULL,
                report_year  INT NOT NULL,
                created_at   TIMESTAMP DEFAULT {now},
                CONSTRAINT uq_period UNIQUE (report_month, report_year)
            )
        """)

    if not _table_exists(cursor, "raw_files"):
        cursor.execute(f"""
            CREATE TABLE raw_files (
                id           {id_col},
                report_month INT NOT NULL,
                report_year  INT NOT NULL,
                file_type    VARCHAR(20) NOT NULL,
                blob_path    VARCHAR(500) NOT NULL,
                uploaded_at  TIMESTAMP DEFAULT {now}
            )
        """)

    if not _table_exists(cursor, "output_versions"):
        cursor.execute(f"""
            CREATE TABLE output_versions (
                id           {id_col},
                report_month INT NOT NULL,
                report_year  INT NOT NULL,
                version      INT NOT NULL,
                blob_path    VARCHAR(500) NOT NULL,
                config_json  TEXT,
                generated_at TIMESTAMP DEFAULT {now}
            )
        """)

    # ── sap_raw_files ─────────────────────────────────────────────────
    # One row per CSV file CPI drops into sap-exports/.
    # date_str  : "20260401"         — date portion (grouping key)
    # timestamp : "20260401_143022"  — full unique identifier per file
    if not _table_exists(cursor, "sap_raw_files"):
        cursor.execute(f"""
            CREATE TABLE sap_raw_files (
                id            {id_col},
                report_month  INT          NOT NULL,
                report_year   INT          NOT NULL,
                file_type     VARCHAR(10)  NOT NULL,
                date_str      VARCHAR(8)   NOT NULL,
                timestamp     VARCHAR(15)  NOT NULL,
                blob_path     VARCHAR(500) NOT NULL,
                file_size_kb  INT,
                row_count     INT,
                content_hash  TEXT,
                registered_at TIMESTAMP DEFAULT {now},
                CONSTRAINT uq_sap_file
                    UNIQUE (report_month, report_year, file_type, timestamp)
            )
        """)
    else:
        # Add content_hash to existing deployments that don't have it yet
        cursor.execute(
            "ALTER TABLE sap_raw_files "
            "ADD COLUMN IF NOT EXISTS content_hash TEXT"
        )
        if DB_TYPE == "postgres":
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_sap_raw_period
                ON sap_raw_files (report_month, report_year, file_type, date_str)
            """)

    # ── sap_sync_log ──────────────────────────────────────────────────
    # One row per sync run in daily_sync.py.
    # date_str        : which date group was loaded
    # files_processed : how many CSV parts were merged
    # rows_loaded     : total rows inserted into main_records/eb_records
    # status          : 'running' | 'success' | 'failed' | 'skipped' | 'duplicate'
    if not _table_exists(cursor, "sap_sync_log"):
        cursor.execute(f"""
            CREATE TABLE sap_sync_log (
                id               {id_col},
                sync_started_at  TIMESTAMP DEFAULT {now},
                sync_ended_at    TIMESTAMP,
                report_month     INT         NOT NULL,
                report_year      INT         NOT NULL,
                file_type        VARCHAR(10) NOT NULL,
                date_str         VARCHAR(8),
                files_processed  INT  DEFAULT 0,
                rows_loaded      INT  DEFAULT 0,
                status           VARCHAR(20) DEFAULT 'running',
                error_message    TEXT
            )
        """)
        if DB_TYPE == "postgres":
            cursor.execute("""
                CREATE INDEX idx_sync_log_period
                ON sap_sync_log (report_month, report_year, file_type)
            """)

    # ── main_records ──────────────────────────────────────────────────
    # One row per row in the Main CSV from SAP.
    # Created here so all 7 tables exist from app startup.
    # daily_sync.py populates and refreshes these on every nightly run.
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

    # ── eb_records ────────────────────────────────────────────────────
    # One row per row in the EB CSV from SAP.
    # Identical structure to main_records except deal_suffix
    # replaces component_description.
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

    # ── main_master ───────────────────────────────────────────────────
    # Permanent historical record — never deleted, only appended.
    # One snapshot per date_str per month. Used for ML and analytics.
    # Differs from main_records: main_records = current working copy
    # (delete+reinsert nightly). main_master = full history forever.
    if not _table_exists(cursor, "main_master"):
        cursor.execute(f"""
            CREATE TABLE main_master (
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
                synced_at             TIMESTAMP DEFAULT {now}
            )
        """)
        if DB_TYPE == "postgres":
            cursor.execute(
                "CREATE INDEX idx_main_master_period "
                "ON main_master (report_month, report_year)"
            )
            cursor.execute(
                "CREATE INDEX idx_main_master_date "
                "ON main_master (report_month, report_year, date_str)"
            )

    # ── eb_master ─────────────────────────────────────────────────────
    # Same as main_master but for EB records.
    if not _table_exists(cursor, "eb_master"):
        cursor.execute(f"""
            CREATE TABLE eb_master (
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
                synced_at           TIMESTAMP DEFAULT {now}
            )
        """)
        if DB_TYPE == "postgres":
            cursor.execute(
                "CREATE INDEX idx_eb_master_period "
                "ON eb_master (report_month, report_year)"
            )
            cursor.execute(
                "CREATE INDEX idx_eb_master_date "
                "ON eb_master (report_month, report_year, date_str)"
            )

    conn.commit()
    cursor.close()
    conn.close()


# ── Existing functions (unchanged) ────────────────────────────────────

def period_exists(month: int, year: int) -> bool:
    """Returns True if any Excel output has been generated for this period."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"SELECT COUNT(*) FROM output_versions "
        f"WHERE report_month={p} AND report_year={p}",
        (month, year)
    )
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()
    return count > 0


def get_output_versions(month: int, year: int) -> list:
    """Returns all generated Excel versions for a period, newest first."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"""SELECT id, version, blob_path, config_json, generated_at
            FROM output_versions
            WHERE report_month={p} AND report_year={p}
            ORDER BY version DESC""",
        (month, year)
    )
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return [
        {
            "id":           r[0],
            "version":      r[1],
            "blob_path":    r[2],
            "config_json":  r[3],
            "generated_at": r[4],
        }
        for r in rows
    ]


def register_raw_file(month: int, year: int, file_type: str, blob_path: str):
    """Logs a manually uploaded CSV file to raw_files."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"INSERT INTO raw_files (report_month, report_year, file_type, blob_path) "
        f"VALUES ({p},{p},{p},{p})",
        (month, year, file_type, blob_path)
    )
    conn.commit()
    cursor.close()
    conn.close()


def register_output_version(
    month: int, year: int, blob_path: str, config_json: str
) -> int:
    """
    Registers a newly generated Excel output. Increments the version number
    automatically. Also ensures the period is recorded in report_periods.
    Returns the new version number.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()

    cursor.execute(
        f"SELECT COALESCE(MAX(version), 0) + 1 FROM output_versions "
        f"WHERE report_month={p} AND report_year={p}",
        (month, year)
    )
    next_version = cursor.fetchone()[0]

    cursor.execute(
        f"INSERT INTO output_versions "
        f"(report_month, report_year, version, blob_path, config_json) "
        f"VALUES ({p},{p},{p},{p},{p})",
        (month, year, next_version, blob_path, config_json)
    )

    cursor.execute(
        f"SELECT COUNT(*) FROM report_periods "
        f"WHERE report_month={p} AND report_year={p}",
        (month, year)
    )
    if cursor.fetchone()[0] == 0:
        cursor.execute(
            f"INSERT INTO report_periods (report_month, report_year) "
            f"VALUES ({p},{p})",
            (month, year)
        )

    conn.commit()
    cursor.close()
    conn.close()
    return next_version


# ── SAP integration functions ─────────────────────────────────────────

def register_sap_file(
    month:        int,
    year:         int,
    file_type:    str,
    date_str:     str,
    timestamp:    str,
    blob_path:    str,
    file_size_kb: int = None,
    row_count:    int = None,
) -> int:
    """
    Registers a single SAP export CSV in sap_raw_files.
    Silently skips (returns -1) if this timestamp is already registered.
    Returns the new row id on insert.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()

    # Check for duplicate
    cursor.execute(
        f"SELECT COUNT(*) FROM sap_raw_files "
        f"WHERE report_month={p} AND report_year={p} "
        f"AND file_type={p} AND timestamp={p}",
        (month, year, file_type, timestamp)
    )
    if cursor.fetchone()[0] > 0:
        cursor.close()
        conn.close()
        return -1

    cursor.execute(
        f"INSERT INTO sap_raw_files "
        f"(report_month, report_year, file_type, date_str, "
        f"timestamp, blob_path, file_size_kb, row_count) "
        f"VALUES ({p},{p},{p},{p},{p},{p},{p},{p})",
        (month, year, file_type, date_str,
         timestamp, blob_path, file_size_kb, row_count)
    )

    if DB_TYPE == "postgres":
        cursor.execute("SELECT lastval()")
    else:
        cursor.execute("SELECT @@IDENTITY")
    new_id = cursor.fetchone()[0]

    conn.commit()
    cursor.close()
    conn.close()
    return new_id


def update_sap_file_stats(
    month: int, year: int, file_type: str,
    timestamp: str, row_count: int, file_size_kb: int,
):
    """Updates row_count and file_size_kb on a registered SAP file."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"UPDATE sap_raw_files "
        f"SET row_count={p}, file_size_kb={p} "
        f"WHERE report_month={p} AND report_year={p} "
        f"AND file_type={p} AND timestamp={p}",
        (row_count, file_size_kb, month, year, file_type, timestamp)
    )
    conn.commit()
    cursor.close()
    conn.close()


def get_latest_synced_date(
    month: int, year: int, file_type: str
) -> str | None:
    """
    Returns the date_str of the most recently successfully synced batch.
    Returns None if no successful sync has run yet for this period.
    Used by daily_sync.py to decide whether to skip.
    """
    conn    = get_connection()
    cursor  = conn.cursor()
    p       = _p()
    sel, ob = _top1("sync_ended_at DESC")
    cursor.execute(
        f"{sel} date_str FROM sap_sync_log "
        f"WHERE report_month={p} AND report_year={p} "
        f"AND file_type={p} AND status='success' "
        f"{ob}",
        (month, year, file_type)
    )
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    return row[0] if row else None


def log_sync_start(month: int, year: int, file_type: str) -> int:
    """
    Inserts a new sap_sync_log row with status='running'.
    Returns the log row id — pass to log_sync_end() when done.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"INSERT INTO sap_sync_log "
        f"(report_month, report_year, file_type, status) "
        f"VALUES ({p},{p},{p},'running')",
        (month, year, file_type)
    )
    if DB_TYPE == "postgres":
        cursor.execute("SELECT lastval()")
    else:
        cursor.execute("SELECT @@IDENTITY")
    log_id = cursor.fetchone()[0]
    conn.commit()
    cursor.close()
    conn.close()
    return log_id


def log_sync_end(
    log_id:          int,
    date_str:        str,
    files_processed: int,
    rows_loaded:     int,
    status:          str,         # 'success' | 'failed' | 'skipped'
    error_message:   str = None,
):
    """Updates the sap_sync_log row when a sync run completes."""
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    now    = _now()
    cursor.execute(
        f"UPDATE sap_sync_log "
        f"SET sync_ended_at={now}, date_str={p}, "
        f"files_processed={p}, rows_loaded={p}, "
        f"status={p}, error_message={p} "
        f"WHERE id={p}",
        (date_str, files_processed, rows_loaded,
         status, error_message, log_id)
    )
    conn.commit()
    cursor.close()
    conn.close()


def get_sync_status(month: int, year: int) -> dict:
    """
    Returns the latest successful sync summary for both file types.
    Used by the app UI to show what SAP data is available.

    Returns:
    {
      "main": {
        "date_str"  : "20260401",
        "files"     : 2,
        "rows"      : 412000,
        "synced_at" : datetime(2026, 4, 2, 2, 1, 4),
      },
      "eb": { ... } or None if not yet synced
    }
    """
    conn    = get_connection()
    cursor  = conn.cursor()
    p       = _p()
    result  = {}
    sel, ob = _top1("sync_ended_at DESC")

    for ft in ("main", "eb"):
        cursor.execute(
            f"{sel} date_str, files_processed, rows_loaded, sync_ended_at "
            f"FROM sap_sync_log "
            f"WHERE report_month={p} AND report_year={p} "
            f"AND file_type={p} AND status='success' "
            f"{ob}",
            (month, year, ft)
        )
        row = cursor.fetchone()
        result[ft] = (
            {
                "date_str":  row[0],
                "files":     row[1],
                "rows":      row[2],
                "synced_at": row[3],
            }
            if row else None
        )

    cursor.close()
    conn.close()
    return result


def get_sap_files_for_period(
    month: int, year: int, file_type: str
) -> list:
    """
    Returns all registered SAP files for a period, newest first.
    Used for the app UI to show what files have arrived from CPI.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"SELECT id, date_str, timestamp, blob_path, "
        f"file_size_kb, row_count, registered_at "
        f"FROM sap_raw_files "
        f"WHERE report_month={p} AND report_year={p} AND file_type={p} "
        f"ORDER BY timestamp DESC",
        (month, year, file_type)
    )
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return [
        {
            "id":            r[0],
            "date_str":      r[1],
            "timestamp":     r[2],
            "blob_path":     r[3],
            "file_size_kb":  r[4],
            "row_count":     r[5],
            "registered_at": r[6],
        }
        for r in rows
    ]


# ── Hash-based duplicate detection ───────────────────────────────────

def save_content_hash(blob_path: str, content_hash: str):
    """
    Saves the MD5 content hash for a registered SAP file.
    Called immediately after the file is downloaded.
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    cursor.execute(
        f"UPDATE sap_raw_files SET content_hash={p} WHERE blob_path={p}",
        (content_hash, blob_path)
    )
    conn.commit()
    cursor.close()
    conn.close()


def hash_already_synced(
    content_hash: str,
    file_type:    str,
    month:        int,
    year:         int,
    date_str:     str,
) -> dict | None:
    """
    Checks if a file with this exact content_hash has already been
    successfully synced for this period AND this same date.

    Scoping by date_str ensures that a legitimately identical cumulative
    file on a different day is still treated as a new file.

    FIX: The JOIN now includes AND l.date_str = r.date_str so that a
    success log entry from an OLDER date (e.g. 20260501) can no longer
    block a NEW file with a different date (e.g. 20260515).
    Previously the JOIN only matched on month/year/file_type, meaning
    any old success entry would silently block every new date upload.

    Returns dict with original file info if duplicate found, else None.
    dict keys: blob_path, date_str, timestamp
    """
    conn   = get_connection()
    cursor = conn.cursor()
    p      = _p()
    sel, ob = _top1("l.sync_ended_at DESC")
    cursor.execute(
        f"""{sel} r.blob_path, r.date_str, r.timestamp
            FROM sap_raw_files r
            JOIN sap_sync_log  l
              ON l.report_month = r.report_month
             AND l.report_year  = r.report_year
             AND l.file_type    = r.file_type
             AND l.date_str     = r.date_str
            WHERE r.content_hash = {p}
              AND r.file_type    = {p}
              AND r.report_month = {p}
              AND r.report_year  = {p}
              AND r.date_str     = {p}
              AND l.status       = 'success'
            {ob}""",
        (content_hash, file_type, month, year, date_str)
    )
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    if row:
        return {"blob_path": row[0], "date_str": row[1], "timestamp": row[2]}
    return None