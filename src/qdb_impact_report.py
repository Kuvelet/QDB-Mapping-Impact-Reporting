"""Run the three impact result sets and save one Excel workbook atomically."""
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

import qdb_status_sql as sql

BASE = Path(__file__).resolve().parent
SQL_FILE = BASE.parent / 'sql' / 'mapping_impact.sql'
SHEET_NAMES = ('Overall Impact', 'Description Details', 'Mapping Items')


def preflight():
    import openpyxl
    if not SQL_FILE.is_file():
        raise RuntimeError(f'Impact SQL file is missing: {SQL_FILE}')


def verify_workbook(path, metadata):
    """Compare every saved cell and row order with the exact SQL result files."""
    from openpyxl import load_workbook
    workbook = load_workbook(path, read_only=True, data_only=False)
    names = []
    try:
        for spec in metadata:
            count = 0
            with Path(spec['path']).open(encoding='utf-8') as source:
                for part in range(max(1, (spec['rows'] + 1048574) // 1048575)):
                    name = spec['name'] + (f' {part + 1}' if part else '')
                    names.append(name)
                    rows = workbook[name].iter_rows()
                    if [c.value for c in next(rows)] != spec['headers']:
                        raise RuntimeError(f'Excel header verification failed: {name}')
                    for cells in rows:
                        line = source.readline()
                        if not line or any(c.data_type == 'f' for c in cells):
                            raise RuntimeError(f'Unexpected Excel row or formula: {name}')
                        if [c.value for c in cells] != json.loads(line):
                            raise RuntimeError(f'Excel values differ from SQL: {name}, data row {count + 1}')
                        count += 1
                if source.readline() or count != spec['rows']:
                    raise RuntimeError(f'Excel row count verification failed: {spec["name"]}')
        if workbook.sheetnames != names:
            raise RuntimeError('Excel contains unexpected sheets or sheet order.')
    finally:
        workbook.close()


def json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, str) and len(value.encode('utf-16-le')) // 2 > 32767:
        raise ValueError('A report value exceeds the Excel cell limit; no workbook was published.')
    return value


def export_impact_report(folder, log=print, previews=False):
    preflight()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data_folder = folder / 'impact_results'
    data_folder.mkdir(exist_ok=True)
    metadata = []
    connection = sql.connect()
    try:
        # VIO has millions of rows. Do not inherit the upload's two-minute timeout.
        connection.timeout = 0
        cursor = connection.cursor()
        log('Running VIO impact report (all original 13 fields); this may take several minutes...')
        cursor.execute(SQL_FILE.read_text(encoding='utf-8-sig'))
        result_index = 0
        while True:
            if cursor.description:
                if result_index >= len(SHEET_NAMES):
                    raise RuntimeError('Impact SQL returned an unexpected extra result table.')
                headers = [column[0] for column in cursor.description]
                path = data_folder / f'result_{result_index + 1}.jsonl'
                count = 0
                with path.open('w', encoding='utf-8', newline='\n') as output:
                    while rows := cursor.fetchmany(1000):
                        for row in rows:
                            output.write(json.dumps([json_value(v) for v in row], ensure_ascii=False) + '\n')
                            count += 1
                metadata.append({'name': SHEET_NAMES[result_index], 'headers': headers,
                                 'path': str(path), 'rows': count})
                log(f'{SHEET_NAMES[result_index]}: {count:,} rows retrieved.')
                result_index += 1
            if not cursor.nextset():
                break
        if result_index != len(SHEET_NAMES):
            raise RuntimeError(f'Expected three result tables, received {result_index}.')
        cursor.close()
    finally:
        connection.close()
    manifest = data_folder / 'manifest.json'
    manifest.write_text(json.dumps({'generated_at': datetime.now().astimezone().isoformat(),
                                   'tables': metadata}, ensure_ascii=False), encoding='utf-8')
    workbook = folder / 'QDB_Mapping_Impact_Report.xlsx'
    partial = folder / 'QDB_Mapping_Impact_Report.partial.xlsx'
    log('Saving all three result tables to Excel...')
    from workbook_export import export_workbook
    export_workbook(metadata, partial)
    if not partial.is_file():
        raise RuntimeError('Excel exporter did not create a workbook.')
    log('Verifying every Excel row against the SQL results...')
    verify_workbook(partial, metadata)
    partial.replace(workbook)
    log(f'Excel report saved: {workbook}')
    return {'file': workbook.name, 'tables': [{'sheet': t['name'], 'rows': t['rows']} for t in metadata]}


if __name__ == '__main__':
    # Report-only retry: read the current SQL snapshot; do not fetch PIM or refresh SQL.
    import argparse
    parser = argparse.ArgumentParser(description='Export the current SQL mapping snapshot and VIO impact to Excel.')
    parser.add_argument('folder', nargs='?', type=Path)
    parser.add_argument('--previews', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.folder or BASE / 'Mapping_Status_Exports' / datetime.now().strftime('%Y%m%d_%H%M%S_impact_only')
    lock = sql.connect()
    try:
        sql.acquire_lock(lock)
        print(json.dumps(export_impact_report(folder, lambda s: print(s, flush=True), args.previews)))
    finally:
        lock.close()
