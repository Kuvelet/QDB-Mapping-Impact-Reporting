"""Read PIM mapping status for all configured categories; never saves PIM mappings.

Run normally and sign in to the Chrome window when prompted.
Outputs one combined CSV for all categories and run_summary.json in a new run folder.
QDB selections, IDs, and saved parameter strings come from GetSavedQDB.
QDB_SelectionsJSON preserves the association between each ID, text, and parameters.
Parameter values remain exactly as PIM serializes them (including pipe delimiters);
they are not guessed into named parameters or UOM fields.
Unrecognized mapping formats retain their full response for review.
Dependencies: requests selenium webdriver-manager
"""
import os
import argparse
import csv
from datetime import datetime
import html
import json
from pathlib import Path
import re
import sys
import time
from uuid import UUID, uuid4

BASE = Path(__file__).resolve().parent
PIM_ORIGIN = os.environ.get("QDB_PIM_ORIGIN", "https://pim.example.invalid").rstrip("/")
PAGE_URL = PIM_ORIGIN + "/ACES/Tags"
API_BASE = PIM_ORIGIN + "/Standards/ACES/ACESTagMapping.aspx/"
DETAIL_COLUMNS = ["Category", "CategoryID", "Text", "Value", "Mapped",
                  "MappingType", "MappingDetail", "MappingNote", "MappingTitleClean",
                  "MappingError", "MappingTitleRaw", "MappingResponseRaw",
                  "DisplayText", "MappingClass", "ID", "VisualEffect", "HtmlAttr",
                  "__type", "TemplateValueRaw",
                  "QDB_Count", "QDB_IDs", "QDB_Selections", "QDB_ParameterValues",
                  "QDB_SelectionsJSON", "QDB_ResponseRaw", "QDB_Error"]

class AuthenticationError(RuntimeError):
    pass

def clean_html_text(value):
    """
    Converts the HTML Title returned by GetMappings into readable text.

    Example:
    <b><i>From 01/12/2018</i></b><br/>QDB: (1 mapped value)

    Becomes:
    From 01/12/2018 | QDB: (1 mapped value)
    """
    if value is None:
        return ""

    value = html.unescape(str(value))
    value = re.sub(r"<br\s*/?>", " | ", value, flags=re.IGNORECASE)
    value = re.sub(r"<.*?>", "", value)
    value = re.sub(r"\s+", " ", value).strip()

    return value


def parse_mapping_result(mapping_response):
    """
    Parses the response from GetMappings.

    QDB example:
    {
        "d": {
            "Title": "<b><i>From 01/12/2018</i></b><br/>QDB: (1 mapped value)",
            "Note": ""
        }
    }

    Note example:
    {
        "d": {
            "Title": "<b><i>Some Text</i></b><br/>Note: Some Text",
            "Note": "Some Text"
        }
    }
    """

    result = mapping_response.get("d", {})

    raw_title = result.get("Title", "")
    note = result.get("Note", "")

    clean_title = clean_html_text(raw_title)
    note = str(note).strip() if note is not None else ""

    mapping_type = ""
    mapping_detail = ""

    if "QDB:" in clean_title:
        mapping_type = "QDB"
        mapping_detail = clean_title.split("QDB:", 1)[1].strip()

    elif "Note:" in clean_title:
        mapping_type = "Note"
        mapping_detail = clean_title.split("Note:", 1)[1].strip()

    elif note:
        mapping_type = "Note"
        mapping_detail = note

    return {
        "MappingTitleRaw": raw_title,
        "MappingTitleClean": clean_title,
        "MappingType": mapping_type,
        "MappingDetail": mapping_detail,
        "MappingNote": note
    }


def read_categories(path):
    categories = json.loads(path.read_text(encoding="utf-8-sig"))["categories"]
    if not isinstance(categories, dict) or not categories:
        raise ValueError("Category file must contain a nonempty categories object.")
    for name, value in categories.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Category names must be nonempty strings.")
        UUID(value)
    if len(set(categories.values())) != len(categories):
        raise ValueError("Duplicate category IDs in configuration.")
    return categories


def mapped_flag(value):
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise ValueError(f"Unexpected Mapped flag: {value!r}")


def request_data(session, endpoint, payload, timeout=60):
    # These POST endpoints retrieve data; no Save endpoint is called.
    import requests
    for attempt in range(3):
        try:
            response = session.post(API_BASE + endpoint, json=payload,
                                    timeout=timeout, allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308, 401, 403):
                raise AuthenticationError("PIM session unavailable or expired. Sign in and rerun.")
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    time.sleep(2 ** (attempt + 1))
                    continue
            response.raise_for_status()
            if "text/html" in response.headers.get("Content-Type", "").lower():
                raise AuthenticationError("PIM returned an HTML page instead of data. Check sign-in.")
            body = response.json()
            if not isinstance(body, dict) or "d" not in body:
                raise ValueError("Unexpected response: missing d field.")
            data = body["d"]
            return json.loads(data) if isinstance(data, str) else data
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


def add_qdb_details(session, row):
    """Keep one CSV row per source value, including multiple QDB selections."""
    if row.get("MappingType") != "QDB":
        return
    try:
        data = request_data(session, "GetSavedQDB", {"_value": row["Value"]})
        row["QDB_ResponseRaw"] = json.dumps(data, ensure_ascii=False)
        if not isinstance(data, list) or any(
            not isinstance(item, dict) or not {"ID", "Text", "Value"}.issubset(item)
            for item in data
        ):
            raise ValueError("Unexpected saved QDB format; inspect QDB_ResponseRaw.")
        selections = [{"QDB_ID": item["ID"], "QDB_Text": item["Text"],
                       "ParameterValuesRaw": item["Value"]} for item in data]
        row["QDB_Count"] = len(selections)
        row["QDB_IDs"] = json.dumps([s["QDB_ID"] for s in selections], ensure_ascii=False)
        row["QDB_Selections"] = json.dumps([s["QDB_Text"] for s in selections], ensure_ascii=False)
        row["QDB_ParameterValues"] = json.dumps([s["ParameterValuesRaw"] for s in selections], ensure_ascii=False)
        row["QDB_SelectionsJSON"] = json.dumps(selections, ensure_ascii=False)
        expected = re.search(r"\((\d+) mapped value", row.get("MappingDetail", ""))
        if not selections or (expected and len(selections) != int(expected.group(1))):
            raise ValueError("Saved QDB count differs from the mapping summary; review the raw responses.")
    except AuthenticationError:
        raise
    except Exception as exc:
        row["QDB_Error"] = str(exc)


def build_export_row(session, name, category_id, item):
    row = {key: item.get(key, "") for key in DETAIL_COLUMNS}
    row.update(Category=name, CategoryID=category_id,
               TemplateValueRaw=json.dumps(item, ensure_ascii=False))
    if mapped_flag(item["Mapped"]):
        try:
            data = request_data(session, "GetMappings", {
                "_text": str(item["Text"] or "").strip(), "_value": item["Value"]})
            row["MappingResponseRaw"] = json.dumps(data, ensure_ascii=False)
            if not isinstance(data, dict) or not {"Title", "Note"}.intersection(data):
                raise ValueError("Unrecognized mapping response; inspect MappingResponseRaw.")
            row.update(parse_mapping_result({"d": data}))
            if not row["MappingType"]:
                row["MappingType"] = "Other / Review"
        except AuthenticationError:
            raise
        except Exception as exc:
            row["MappingError"] = str(exc)
    add_qdb_details(session, row)
    for key, value in row.items():
        if isinstance(value, (dict, list)):
            row[key] = json.dumps(value, ensure_ascii=False)
    return row


def fetch_category(session, name, category_id, folder, status, log=print, workers=6):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import requests
    items = request_data(session, "GetTagTempalteValues",
                         {"_tagtemplate": category_id, "_unmappedonly": False}, 120)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("Unexpected category response: expected a list of objects.")
    for item in items:
        if not {"Text", "Value", "Mapped"}.issubset(item):
            raise ValueError("Category item is missing Text, Value, or Mapped.")
        mapped_flag(item["Mapped"])
    status.update(total_rows=len(items), mapped_rows=sum(mapped_flag(i["Mapped"]) for i in items))
    partial = folder / "pim_all_categories_mappings.partial.csv"
    status["file"] = partial.name
    write_header = not partial.exists() or partial.stat().st_size == 0
    log(f"  {len(items):,} values; {status['mapped_rows']:,} marked mapped", flush=True)
    local = threading.local()
    sessions = []
    sessions_lock = threading.Lock()
    def process(item):
        if workers == 1:
            return build_export_row(session, name, category_id, item)
        if not hasattr(local, 'session'):
            local.session = requests.Session()
            local.session.headers.update(session.headers)
            local.session.cookies.update(session.cookies)
            with sessions_lock:
                sessions.append(local.session)
        return build_export_row(local.session, name, category_id, item)
    try:
        with partial.open("a", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=DETAIL_COLUMNS)
            if write_header:
                writer.writeheader()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                # Bound pending work to 100 rows and preserve source order in CSV.
                for start in range(0, len(items), 100):
                    for row in pool.map(process, items[start:start + 100]):
                        writer.writerow(row)
                        status['saved_rows'] += 1
                        status['error_rows'] += bool(row.get('MappingError') or row.get('QDB_Error'))
                        status['review_rows'] += row.get('MappingType') == 'Other / Review'
                    handle.flush()
                    log(f"  Saved {status['saved_rows']:,}/{len(items):,}; errors: {status['error_rows']}", flush=True)
    finally:
        for worker_session in sessions:
            worker_session.close()
    status['status'] = 'complete_with_errors' if status['error_rows'] else 'complete'


def save_summary(folder, summary):
    temporary = folder / "run_summary.tmp"
    temporary.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(folder / "run_summary.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=BASE / "categories.json")
    parser.add_argument("--category", action="append", help="Fetch only this category; repeat for more.")
    parser.add_argument("--list-categories", action="store_true", help="List configured IDs without connecting.")
    parser.add_argument("--output-dir", type=Path, default=BASE / "Mapping_Status_Exports")
    args = parser.parse_args()
    categories = read_categories(args.config)
    if args.list_categories:
        for name, value in categories.items():
            print(f"{name}: {value}")
        return 0
    if args.category:
        unknown = set(args.category) - categories.keys()
        if unknown:
            parser.error("Unknown categories: " + ", ".join(sorted(unknown)))
        categories = {name: value for name, value in categories.items() if name in args.category}

    import requests
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager

    folder = args.output_dir.resolve() / (datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    summary = {"started_at": datetime.now().astimezone().isoformat(), "status": "running",
               "categories": {name: {"category_id": value, "status": "pending",
                              "saved_rows": 0, "error_rows": 0, "review_rows": 0}
                              for name, value in categories.items()}}
    save_summary(folder, summary)
    driver = None
    session = requests.Session()
    current = None
    print(f"Output folder: {folder}", flush=True)
    try:
        driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()))
        driver.get(PAGE_URL)
        input("Sign in to PIM in Chrome, open the Tags page, then press Enter here...")
        for cookie in driver.get_cookies():
            session.cookies.set(cookie["name"], cookie["value"],
                                domain=cookie.get("domain"), path=cookie.get("path", "/"))
        session.headers.update({"Content-Type": "application/json; charset=UTF-8",
                                "Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
                                "Referer": PAGE_URL, "Origin": PIM_ORIGIN,
                                "User-Agent": driver.execute_script("return navigator.userAgent;")})
        for index, (name, value) in enumerate(categories.items(), 1):
            current = summary["categories"][name]
            current["status"] = "running"
            save_summary(folder, summary)
            print(f"[{index}/{len(categories)}] {name}", flush=True)
            try:
                fetch_category(session, name, value, folder, current)
            except AuthenticationError:
                raise
            except Exception as exc:
                current.update(status="failed", error=str(exc))
                print(f"  Failed: {exc}", flush=True)
            save_summary(folder, summary)
        summary["status"] = ("complete" if all(s["status"] == "complete" for s in summary["categories"].values())
                             else "complete_with_errors")
        partial = folder / "pim_all_categories_mappings.partial.csv"
        if partial.exists():
            if summary["status"] == "complete":
                final = folder / "pim_all_categories_mappings.csv"
                partial.rename(final)
                for category_status in summary["categories"].values():
                    category_status["file"] = final.name
                summary["file"] = final.name
            else:
                summary["file"] = partial.name
            print(f"Combined CSV: {folder / summary['file']}", flush=True)
    except BaseException as exc:
        summary.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                       error=str(exc) or type(exc).__name__)
        if current is not None and current["status"] == "running":
            current.update(status=summary["status"], error=summary["error"])
        raise
    finally:
        summary["finished_at"] = datetime.now().astimezone().isoformat()
        save_summary(folder, summary)
        session.close()
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        print(f"Run status: {summary['status']}. See {folder / 'run_summary.json'}", flush=True)
    return 0 if summary["status"] == "complete" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Stopped. Rows already fetched are preserved in the combined partial CSV.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
