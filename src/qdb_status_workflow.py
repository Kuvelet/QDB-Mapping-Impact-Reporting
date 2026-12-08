"""One-click PIM report and SQL refresh. Credentials configured by the owner."""
from datetime import datetime
import os
import json
from pathlib import Path
from uuid import uuid4

from fetch_all_mappings import BASE, PAGE_URL, PIM_ORIGIN, fetch_category, read_categories, save_summary
import qdb_status_sql as sql
import qdb_impact_report as impact

# Live credentials come from the operator environment.
PIM_USERNAME = os.environ.get("QDB_PIM_USERNAME", "")
PIM_PASSWORD = os.environ.get("QDB_PIM_PASSWORD", "")


class PimBrowser:
    """Own Playwright and its browser for the lifetime of one report run."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.browser = None

    def quit(self):
        runtime, browser = self.runtime, self.browser
        self.runtime = self.browser = None
        try:
            if browser is not None:
                browser.close()
        finally:
            if runtime is not None:
                runtime.stop()


def open_authenticated_browser(log):
    import requests
    from playwright.sync_api import sync_playwright

    driver = None
    session = requests.Session()
    try:
        log("Opening Chromium and signing in to PIM...")
        driver = PimBrowser(sync_playwright().start())
        # Match daily PIM automation: bundled Chromium, visible, default context.
        driver.browser = driver.runtime.chromium.launch(headless=False)
        page = driver.browser.new_page()
        page.set_default_timeout(45000)
        page.goto(PAGE_URL)
        page.locator('#TextBoxUserName, #DropDownListACESTagTemplates').first.wait_for(state='visible')
        if '/Login' in page.url:
            username = page.locator('#TextBoxUserName')
            username.click()
            username.fill(PIM_USERNAME)
            password = page.locator('#TextBoxPassword')
            password.click()
            password.fill(PIM_PASSWORD)
            page.locator('#ButtonLogin').click()
            page.wait_for_url(lambda url: '/Login' not in url)
            page.goto(PAGE_URL)
        page.locator('#DropDownListACESTagTemplates').wait_for(state='visible')
        for cookie in page.context.cookies():
            session.cookies.set(cookie['name'], cookie['value'], domain=cookie.get('domain'), path=cookie.get('path', '/'))
        session.headers.update({"Content-Type": "application/json; charset=UTF-8", "Accept": "application/json",
                                "X-Requested-With": "XMLHttpRequest", "Referer": PAGE_URL,
                                "Origin": PIM_ORIGIN,
                                "User-Agent": page.evaluate('navigator.userAgent')})
        log("PIM sign-in complete.")
        return driver, session
    except BaseException:
        session.close()
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        raise RuntimeError("PIM sign-in failed. Check the configured login and PIM access.") from None


def run_report(log=print):
    """No SQL replacement unless all configured categories finish without errors."""
    if not PIM_USERNAME or not PIM_PASSWORD or "example.invalid" in PIM_ORIGIN:
        raise RuntimeError("Configure your authorized PIM connection before using live mode.")
    impact.preflight()
    categories = read_categories(BASE / 'categories.json')
    run_id = str(uuid4())
    folder = BASE / 'Mapping_Status_Exports' / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_sql_' + run_id[:8])
    folder.mkdir(parents=True)
    summary = {"run_id": run_id, "started_at": datetime.now().astimezone().isoformat(),
               "status": "running", "database_status": "not_changed", "server": sql.SERVER,
               "database": sql.DATABASE, "table": sql.TARGET,
               "categories": {name: {"category_id": value, "status": "pending", "saved_rows": 0,
                              "error_rows": 0, "review_rows": 0} for name, value in categories.items()}}
    save_summary(folder, summary)
    log(f"Output folder: {folder}")
    connection = driver = session = None
    current = None
    try:
        log(f"Connecting to {sql.SERVER} / {sql.DATABASE}...")
        connection = sql.connect()
        sql.acquire_lock(connection)  # Hold through fetch and publish; prevents overlapping app runs.
        cursor = connection.cursor()
        try:
            sql.verify_schema(cursor)
        finally:
            cursor.close()
        driver, session = open_authenticated_browser(log)
        for index, (name, category_id) in enumerate(categories.items(), 1):
            current = summary['categories'][name]
            current['status'] = 'running'
            save_summary(folder, summary)
            log(f"Category {index}/{len(categories)}: {name}")
            fetch_category(session, name, category_id, folder, current, log=lambda message, **_: log(message))
            save_summary(folder, summary)
            if current['status'] != 'complete':
                raise RuntimeError(f"{name} has fetch errors. SQL will not be replaced; see the partial CSV.")
        # Authentication is needed only during the fetch.
        session.close()
        session = None
        try:
            driver.quit()
        finally:
            driver = None
        partial = folder / 'pim_all_categories_mappings.partial.csv'
        final = folder / 'pim_all_categories_mappings.csv'
        records = sql.load_report(partial, categories)
        if len(records) != sum(v['saved_rows'] for v in summary['categories'].values()):
            raise RuntimeError("Report row count differs from category totals.")
        final_count = sum(v['total_rows'] for v in summary['categories'].values())
        if final_count != len(records):
            raise RuntimeError("Not all returned category rows were saved.")
        partial.rename(final)
        summary.update(report_status='complete', file=final.name, total_rows=len(records))
        for category_status in summary['categories'].values():
            category_status['file'] = final.name
        save_summary(folder, summary)
        log(f"Report complete: {len(records):,} rows. Preparing SQL refresh...")
        sql.publish(connection, records, folder / 'before_sql_refresh.jsonl', summary, log)
        summary['impact_report_status'] = 'running'
        save_summary(folder, summary)
        try:
            summary['impact_report'] = impact.export_impact_report(folder, log)
            summary['impact_report_status'] = 'complete'
        except BaseException:
            summary['impact_report_status'] = 'failed'
            raise
        summary['status'] = 'complete'
        return folder
    except BaseException as exc:
        summary.update(status='failed', error=str(exc) or type(exc).__name__)
        if current and current['status'] == 'running':
            current.update(status='failed', error=summary['error'])
        db_state = summary['database_status']
        if db_state in ('commit_requested', 'unknown_verify_in_sql'):
            log("SQL commit outcome is uncertain. Check the table before rerunning.")
        elif db_state == 'committed':
            log("SQL refreshed successfully, but the Excel impact report did not finish. "
                "You can retry qdb_impact_report.py without fetching PIM again.")
        else:
            log("SQL replacement did not commit. Existing table contents were preserved.")
        raise
    finally:
        # Resource cleanup must not hide a successful commit or the original failure.
        for resource, method in ((session, 'close'), (driver, 'quit'), (connection, 'close')):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception:
                    pass
        summary['finished_at'] = datetime.now().astimezone().isoformat()
        save_summary(folder, summary)


if __name__ == '__main__':
    import sys
    try:
        result = run_report(lambda message: print(message, flush=True))
        print(f"SUCCESS: {result}")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
