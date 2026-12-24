# blob_storage.py
"""
Storage abstraction layer for the Dual Source Agreement Transposition Engine.
Supports GCS (production) and Azure Blob Storage (legacy).

GCS folder structure in acme-scheme-files bucket:
  raw-files/                    ← manual CSV uploads from the app
  automated-generated-files/    ← generated Excel outputs
  sap-exports/                  ← CPI drops SAP export files here (NEW)
    └── {YYYY}/{MM}/
        ├── main_{YYYYMMDD}_{HHMMSS}.csv   ← single file or split part 1
        ├── main_{YYYYMMDD}_{HHMMSS}.csv   ← split part 2 (same date)
        └── eb_{YYYYMMDD}_{HHMMSS}.csv

SAP file grouping rules:
  - Same date (YYYYMMDD) = split parts of the same day's dump → merge
  - Different dates       = different day's export → take latest date only
"""

import os
from dotenv import load_dotenv

load_dotenv()

STORAGE_TYPE      = os.getenv("STORAGE_TYPE",      "azure").lower()
GCS_RAW_FOLDER    = os.getenv("GCS_RAW_FOLDER",    "raw-files")
GCS_OUTPUT_FOLDER = os.getenv("GCS_OUTPUT_FOLDER", "automated-generated-files")
GCS_SAP_FOLDER    = os.getenv("GCS_SAP_FOLDER",    "sap-exports")


# ── Internal helpers ──────────────────────────────────────────────────

def _get_gcs_bucket():
    """Returns the GCS bucket object using GOOGLE_APPLICATION_CREDENTIALS."""
    from google.cloud import storage
    client = storage.Client()
    return client.bucket(os.getenv("GCS_BUCKET"))


def _get_azure_client(container: str):
    """Returns an Azure container client."""
    from azure.storage.blob import BlobServiceClient
    account_name = os.getenv("AZURE_BLOB_ACCOUNT_NAME")
    account_key  = os.getenv("AZURE_BLOB_ACCOUNT_KEY")
    svc = BlobServiceClient(
        account_url=f"https://{account_name}.blob.core.windows.net",
        credential=account_key,
    )
    return svc


# ── Core functions (used by app and daily_sync) ───────────────────────

def upload_bytes_to_blob(data: bytes, blob_path: str, folder: str) -> str:
    """
    Uploads bytes to storage.
    GCS  : writes to gs://{GCS_BUCKET}/{folder}/{blob_path}
    Azure: writes to blob_path inside the container named 'folder'
    Returns the full stored path.
    """
    if STORAGE_TYPE == "gcs":
        bucket    = _get_gcs_bucket()
        full_path = f"{folder}/{blob_path}"
        blob      = bucket.blob(full_path)
        blob.upload_from_string(data, content_type="application/octet-stream")
        return full_path
    else:
        client = _get_azure_client(folder)
        blob   = client.get_blob_client(container=folder, blob=blob_path)
        blob.upload_blob(data, overwrite=True)
        return blob_path


def download_blob_to_bytes(blob_path: str, folder: str) -> bytes:
    """
    Downloads bytes from storage.
    Handles blob_path that already includes the folder prefix (GCS).

    GCS timeout: 600 seconds (10 min) — the SAP main file is 156 MB and
    can take several minutes on a slow or congested connection.
    Without an explicit timeout the GCS client uses its default (~60 s)
    which is too short for large files, causing ReadTimeoutError.
    The built-in DEFAULT_RETRY handles transient failures (5xx, connection
    resets) with exponential back-off up to 3 retries.
    """
    if STORAGE_TYPE == "gcs":
        from google.cloud.storage.retry import DEFAULT_RETRY
        bucket    = _get_gcs_bucket()
        full_path = (
            blob_path
            if blob_path.startswith(f"{folder}/")
            else f"{folder}/{blob_path}"
        )
        return bucket.blob(full_path).download_as_bytes(
            timeout = 600,          # 10-minute read timeout per attempt
            retry   = DEFAULT_RETRY,  # up to 3 retries on transient errors
        )
    else:
        client = _get_azure_client(folder)
        blob   = client.get_blob_client(container=folder, blob=blob_path)
        return blob.download_blob().readall()


def list_blobs_in_folder(prefix: str, folder: str) -> list:
    """
    Returns a list of blob names (full paths) under folder/prefix.
    """
    if STORAGE_TYPE == "gcs":
        from google.cloud import storage
        client      = storage.Client()
        full_prefix = f"{folder}/{prefix}"
        return [
            b.name
            for b in client.list_blobs(os.getenv("GCS_BUCKET"), prefix=full_prefix)
        ]
    else:
        client           = _get_azure_client(folder)
        container_client = client.get_container_client(folder)
        return [
            b.name
            for b in container_client.list_blobs(name_starts_with=prefix)
        ]


# ── SAP export functions ──────────────────────────────────────────────

def list_sap_export_files(file_type: str, year: int, month: int) -> list:
    """
    Lists and parses all SAP export files for a given month/year/file_type
    from the sap-exports/ folder.

    Expected filename format: {type}_{YYYYMMDD}_{HHMMSS}.csv
    Examples:
      main_20260401_143022.csv
      main_20260401_151045.csv  ← same date, later time = split part
      eb_20260401_143022.csv

    Returns a list of dicts sorted by timestamp ASCENDING:
    [
      {
        "blob_path" : "sap-exports/2026/04/main_20260401_143022.csv",
        "filename"  : "main_20260401_143022.csv",
        "file_type" : "main",
        "date"      : "20260401",        ← grouping key
        "timestamp" : "20260401_143022"  ← unique sort key
      },
      ...
    ]
    Skips any files that do not match the expected naming pattern.
    """
    prefix    = f"{year}/{month:02d}/{file_type}_"
    all_blobs = list_blobs_in_folder(prefix, GCS_SAP_FOLDER)
    files     = []

    for blob_name in all_blobs:
        filename = blob_name.split("/")[-1]
        if not filename.endswith(".csv"):
            continue
        try:
            stem   = filename[:-4]              # strip .csv
            pieces = stem.split("_")
            # Must have exactly 3 parts: type, YYYYMMDD, HHMMSS
            if len(pieces) != 3:
                continue
            ftype, date_, time_ = pieces
            if ftype != file_type:
                continue
            if len(date_) != 8 or len(time_) != 6:
                continue
            files.append({
                "blob_path" : blob_name,
                "filename"  : filename,
                "file_type" : ftype,
                "date"      : date_,
                "timestamp" : f"{date_}_{time_}",
            })
        except (IndexError, ValueError):
            continue

    return sorted(files, key=lambda x: x["timestamp"])


def sap_export_exists(file_type: str, year: int, month: int) -> bool:
    """Returns True if any valid SAP export files exist for this period."""
    return len(list_sap_export_files(file_type, year, month)) > 0


def get_latest_sap_date(file_type: str, year: int, month: int) -> str | None:
    """
    Returns the latest date string (YYYYMMDD) for which files exist.
    Returns None if no files exist.
    """
    files = list_sap_export_files(file_type, year, month)
    return files[-1]["date"] if files else None


def download_and_merge_date_group(files: list) -> bytes:
    """
    Downloads all files in a same-date group and merges them into
    one CSV bytes object.

    files must be a list of file dicts from list_sap_export_files(),
    already filtered to a single date and sorted by timestamp ascending.

    Merge rules:
      - 1 file  → downloaded and returned as-is (no processing)
      - N files → header from file 1 only, data rows from all files
    """
    if not files:
        raise ValueError("download_and_merge_date_group called with empty list")

    if len(files) == 1:
        return download_blob_to_bytes(files[0]["blob_path"], GCS_SAP_FOLDER)

    merged_lines = []
    for i, f in enumerate(files):
        raw   = download_blob_to_bytes(f["blob_path"], GCS_SAP_FOLDER)
        lines = raw.decode("utf-8").splitlines()
        if i == 0:
            merged_lines.extend(lines)       # header + data from first file
        else:
            if len(lines) > 1:
                merged_lines.extend(lines[1:])  # data only, skip header

    return "\n".join(merged_lines).encode("utf-8")