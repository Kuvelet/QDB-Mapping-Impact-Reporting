"""Verified full-snapshot publication to the dedicated mapping-status table."""
from collections import Counter
import os
import csv
import hashlib
import json
from pathlib import Path

from fetch_all_mappings import DETAIL_COLUMNS

SERVER = os.environ.get("QDB_SQL_SERVER", "localhost")
DATABASE = os.environ.get("QDB_SQL_DATABASE", "CatalogReporting")
TARGET = "[dbo].[QDB_Mapping_Statuses]"
STAGE = "#QdbStatusUpload"
COLUMN_SQL = ", ".join(f"[{c}]" for c in DETAIL_COLUMNS)
SCHEMA_SQL = ", ".join(f"[{c}] nvarchar(max) NULL" for c in DETAIL_COLUMNS)


def connect():
    import pyodbc
    connection = pyodbc.connect(
        f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={SERVER};DATABASE={DATABASE};"
        "Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=no;UseFMTONLY=Yes;"
        "APP=QDB Mapping Status Report;", timeout=15, autocommit=True)
    connection.timeout = 120
    return connection


def acquire_lock(connection):
    cursor = connection.cursor()
    try:
        result = cursor.execute("""
            SET NOCOUNT ON;
            DECLARE @result int;
            EXEC @result = sys.sp_getapplock
                @Resource=N'QDB_Mapping_Statuses_Refresh', @LockMode='Exclusive',
                @LockOwner='Session', @LockTimeout=0;
            SELECT @result;
        """).fetchone()[0]
        if result < 0:
            raise RuntimeError("Another mapping-status report is already running.")
    finally:
        cursor.close()


def verify_schema(cursor):
    rows = cursor.execute("""
        SELECT c.name, t.name, c.max_length, c.is_computed, c.is_identity
        FROM sys.columns c JOIN sys.types t ON c.user_type_id=t.user_type_id
        WHERE c.object_id=OBJECT_ID(N'dbo.QDB_Mapping_Statuses', N'U');
    """).fetchall()
    if not rows:
        return False
    actual = {r[0]: (r[1], r[2], bool(r[3]), bool(r[4])) for r in rows}
    if set(actual) != set(DETAIL_COLUMNS) or any(v != ("nvarchar", -1, False, False) for v in actual.values()):
        raise RuntimeError("Existing QDB_Mapping_Statuses schema differs from the report. No replacement performed.")
    return True


def row_fingerprint(row):
    return hashlib.sha256(json.dumps(list(row), ensure_ascii=False, separators=(",", ":")).encode("utf-8")).digest()


def cursor_fingerprints(cursor):
    result = Counter()
    while True:
        batch = cursor.fetchmany(500)
        if not batch:
            return result
        result.update(row_fingerprint(r) for r in batch)


def load_report(path, categories):
    csv.field_size_limit(50_000_000)
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != DETAIL_COLUMNS:
            raise ValueError("CSV headers do not match the complete report schema.")
        records, keys = [], set()
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed CSV row.")
            if row["MappingError"] or row["QDB_Error"]:
                raise ValueError("The report contains fetch errors; SQL was not changed.")
            if categories.get(row["Category"]) != row["CategoryID"]:
                raise ValueError("Unexpected report category or category ID.")
            key = row["CategoryID"], row["Value"]
            if not row["Value"] or key in keys:
                raise ValueError("Missing or duplicate category/value ID.")
            keys.add(key)
            if row["MappingType"] == "QDB":
                selections = json.loads(row["QDB_SelectionsJSON"])
                if not selections or len(selections) != int(row["QDB_Count"]):
                    raise ValueError("Incomplete QDB selections in report.")
            records.append(tuple(row[c] for c in DETAIL_COLUMNS))
    if not records:
        raise ValueError("An empty report cannot clear the SQL table.")
    return records


def stage_records(connection, records, log):
    import pyodbc
    cursor = connection.cursor()
    connection.autocommit = False
    try:
        cursor.execute("SET XACT_ABORT ON; SET LOCK_TIMEOUT 30000;")
        cursor.execute(f"CREATE TABLE {STAGE} ({SCHEMA_SQL});")
        connection.commit()
        cursor.execute(f"SELECT TOP (0) {COLUMN_SQL} FROM {STAGE};").fetchall()
        cursor.fast_executemany = True
        sql = f"INSERT INTO {STAGE} ({COLUMN_SQL}) VALUES ({','.join('?' for _ in DETAIL_COLUMNS)});"
        for start in range(0, len(records), 250):
            batch = records[start:start + 250]
            sizes = [max(1, max(len(r[i].encode('utf-16-le')) // 2 for r in batch))
                     for i in range(len(DETAIL_COLUMNS))]
            cursor.setinputsizes([(pyodbc.SQL_WVARCHAR if n <= 4000 else pyodbc.SQL_WLONGVARCHAR, n, 0)
                                  for n in sizes])
            cursor.executemany(sql, batch)
            connection.commit()
            if (start + len(batch)) % 2500 == 0 or start + len(batch) == len(records):
                log(f"SQL staging: {start + len(batch):,}/{len(records):,} rows")
        expected = Counter(row_fingerprint(r) for r in records)
        cursor.execute(f"SELECT {COLUMN_SQL} FROM {STAGE};")
        if cursor_fingerprints(cursor) != expected:
            raise RuntimeError("SQL staging verification failed; live table not changed.")
        connection.commit()
        connection.autocommit = True
        return expected
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()


def publish(connection, records, backup_path, state, log):
    cursor = connection.cursor()
    try:
        verify_schema(cursor)
    finally:
        cursor.close()
    expected = stage_records(connection, records, log)
    cursor = connection.cursor()
    connection.autocommit = False
    try:
        cursor.execute("SET XACT_ABORT ON; SET LOCK_TIMEOUT 30000;")
        exists = verify_schema(cursor)
        if exists:
            cursor.execute(f"SELECT {COLUMN_SQL} FROM {TARGET} WITH (TABLOCKX, HOLDLOCK);")
            with Path(backup_path).open("x", encoding="utf-8") as backup:
                backup.write(json.dumps({"columns": DETAIL_COLUMNS, "table": TARGET}) + "\n")
                while True:
                    batch = cursor.fetchmany(500)
                    if not batch:
                        break
                    for row in batch:
                        backup.write(json.dumps(list(row), ensure_ascii=False) + "\n")
            state["backup"] = str(backup_path)
        else:
            cursor.execute(f"CREATE TABLE {TARGET} ({SCHEMA_SQL});")
        log("Replacing SQL rows in one transaction...")
        cursor.execute(f"TRUNCATE TABLE {TARGET};")
        cursor.execute(f"INSERT INTO {TARGET} ({COLUMN_SQL}) SELECT {COLUMN_SQL} FROM {STAGE};")
        cursor.execute(f"SELECT {COLUMN_SQL} FROM {TARGET};")
        if cursor_fingerprints(cursor) != expected:
            raise RuntimeError("Published rows differ from report; replacement will roll back.")
        state["database_status"] = "commit_requested"
        connection.commit()
        state["database_status"] = "committed"
        log(f"SQL refresh complete: {len(records):,} rows committed and verified.")
    except BaseException:
        try:
            connection.rollback()
            if state.get("database_status") not in ("commit_requested", "committed"):
                state["database_status"] = "rolled_back"
        except Exception:
            state["database_status"] = "unknown_verify_in_sql"
        raise
    finally:
        cursor.close()
