import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qdb_status_sql as sql


class Cursor:
    def __init__(self, fail=False):
        self.commands = []
        self.fail = fail
    def execute(self, query, *args):
        self.commands.append(query)
        if self.fail and query.startswith('INSERT INTO [dbo]'):
            raise RuntimeError('simulated insert failure')
        return self
    def close(self):
        pass


class Connection:
    def __init__(self, fail=False):
        self.c = Cursor(fail)
        self.commits = self.rollbacks = 0
        self.autocommit = True
    def cursor(self):
        return self.c
    def commit(self):
        self.commits += 1
    def rollback(self):
        self.rollbacks += 1


class Tests(unittest.TestCase):
    def publish_case(self, fail=False, mismatch=False):
        connection = Connection(fail)
        state = {'database_status': 'not_changed'}
        with patch.object(sql, 'stage_records', return_value={'expected': 1}), \
             patch.object(sql, 'verify_schema', return_value=False), \
             patch.object(sql, 'cursor_fingerprints', return_value={} if mismatch else {'expected': 1}):
            if fail or mismatch:
                with self.assertRaises(RuntimeError):
                    sql.publish(connection, [('value',)], Path('unused'), state, lambda _: None)
            else:
                sql.publish(connection, [('value',)], Path('unused'), state, lambda _: None)
        return connection, state

    def test_success_truncates_inserts_verifies_and_commits(self):
        connection, state = self.publish_case()
        commands = connection.c.commands
        truncate = next(i for i, q in enumerate(commands) if q.startswith('TRUNCATE'))
        insert = next(i for i, q in enumerate(commands) if q.startswith('INSERT'))
        self.assertLess(truncate, insert)
        self.assertEqual(connection.commits, 1)
        self.assertEqual(state['database_status'], 'committed')

    def test_insert_failure_rolls_back(self):
        connection, state = self.publish_case(fail=True)
        self.assertEqual(connection.commits, 0)
        self.assertEqual(connection.rollbacks, 1)
        self.assertEqual(state['database_status'], 'rolled_back')

    def test_verification_failure_rolls_back(self):
        connection, state = self.publish_case(mismatch=True)
        self.assertEqual(connection.commits, 0)
        self.assertEqual(state['database_status'], 'rolled_back')

    def test_existing_table_backed_up_before_truncate(self):
        c = Connection()
        original = [('old note', '00012', None)]
        batches = iter([original, []])
        c.c.fetchmany = lambda size: next(batches)
        state = {'database_status': 'not_changed'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'backup.jsonl'
            with patch.object(sql, 'stage_records', return_value={'x': 1}), \
                 patch.object(sql, 'verify_schema', return_value=True), \
                 patch.object(sql, 'cursor_fingerprints', return_value={'x': 1}):
                sql.publish(c, [('new',)], path, state, lambda _: None)
            lines = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(lines[1], list(original[0]))
        self.assertFalse(any(q.startswith('CREATE TABLE [dbo]') for q in c.c.commands))
        self.assertEqual(state['database_status'], 'committed')

    def test_uncertain_commit_not_reported_as_rollback(self):
        c = Connection()
        c.commit = lambda: (_ for _ in ()).throw(ConnectionError('lost at commit'))
        state = {'database_status': 'not_changed'}
        with patch.object(sql, 'stage_records', return_value={'x': 1}), \
             patch.object(sql, 'verify_schema', return_value=False), \
             patch.object(sql, 'cursor_fingerprints', return_value={'x': 1}):
            with self.assertRaises(ConnectionError):
                sql.publish(c, [('x',)], Path('unused'), state, lambda _: None)
        self.assertEqual(state['database_status'], 'commit_requested')

    def test_bad_report_rejected_before_sql(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.csv'
            def write(rows):
                with path.open('w', encoding='utf-8-sig', newline='') as f:
                    writer = csv.DictWriter(f, fieldnames=sql.DETAIL_COLUMNS)
                    writer.writeheader()
                    writer.writerows(rows)
            write([])
            with self.assertRaisesRegex(ValueError, 'empty'):
                sql.load_report(path, {'Note': 'id'})
            row = dict.fromkeys(sql.DETAIL_COLUMNS, '')
            row.update(Category='Note', CategoryID='id', Value='value', QDB_Error='failure')
            write([row])
            with self.assertRaisesRegex(ValueError, 'fetch errors'):
                sql.load_report(path, {'Note': 'id'})
            row['QDB_Error'] = ''
            write([row, row])
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                sql.load_report(path, {'Note': 'id'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
