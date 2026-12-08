import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
"""Integration checks using connection-local fixture tables only. No source writes."""
import unittest
from qdb_impact_report import SQL_FILE
import qdb_status_sql as sql


import os
@unittest.skipUnless(os.environ.get("QDB_RUN_SQL_TESTS") == "1", "Requires an explicitly configured test SQL Server")
class ImpactReportTests(unittest.TestCase):
    def setUp(self):
        self.connection = sql.connect()
        self.cursor = self.connection.cursor()
        fields = ['BodyStyle', 'BrakeType', 'CarbNumber', 'CarbType', 'Color', 'Connection Type',
                  'Cylinder Head Type', 'Emissions', 'FootNote', 'Lead Length', 'Note', 'OE Number', 'Split Year']
        self.cursor.execute('CREATE TABLE #FixtureInput ([Text] nvarchar(100), Category nvarchar(100), MappingType nvarchar(100));'
                            'CREATE TABLE #FixtureVio (Description nvarchar(100), ' +
                            ','.join(f'[{f}] nvarchar(100)' for f in fields) + ');')
        self.cursor.execute("""
            INSERT #FixtureInput VALUES ('Early','Note','QDB'),('Early','Split Year','Note'),
              ('Metallic','Color','QDB'),('Metallic','Note','Note'),('Never','Note','Other / Review');
            INSERT #FixtureVio (Description,Note,[Split Year],Color,BodyStyle) VALUES
              ('A','Early','Early','Metallic',NULL),('A','Early',NULL,NULL,NULL),
              ('B','Metallic',NULL,NULL,NULL),(NULL,NULL,NULL,NULL,'Never'),('Empty',NULL,NULL,NULL,NULL);
        """)
        self.query = SQL_FILE.read_text(encoding='utf-8').replace(
            '[CatalogReporting].[dbo].[QDB_Mapping_Statuses]', '#FixtureInput').replace(
            '[CatalogApplications].[dbo].[v_PIM_ApplicationVIO]', '#FixtureVio')

    def tearDown(self):
        self.connection.close()

    def results(self):
        self.cursor.execute(self.query)
        result = []
        while True:
            if self.cursor.description:
                result.append([tuple(r) for r in self.cursor.fetchall()])
            if not self.cursor.nextset():
                return result

    def test_separate_statuses_and_distinct_coverage(self):
        summary, detail, items = self.results()
        self.assertEqual(tuple(float(v) for v in summary[0]), (5,5,3,60,6,4,80,3,4,80,3,0,5,3,60))
        self.assertEqual(next(r for r in items if r[0] == 'Never')[2], 'Mapped')
        early = {r[1]: r for r in items if r[0] == 'Early'}
        self.assertEqual(early['Note'][2], 'Mapped')
        self.assertEqual(early['Split Year'][2], 'Not Mapped')
        for r in early.values():
            self.assertEqual(r[4:6], (3,2))
            self.assertEqual(r[6], 'Note; Split Year')
        a = [r for r in detail if r[1] == 'A']
        self.assertTrue(all(r[2] == 4 for r in a))
        self.assertEqual([r[5] for r in a], ['Mapped','Mapped','Not Mapped','Not Mapped'])
        self.assertEqual([r[3] for r in a], ['Early','Metallic','Early','Metallic'])
        self.assertEqual(len(items), 5)
        self.assertEqual(len(detail), 8)  # 4 A + 2 B + NULL description + empty description

    def test_conflict_within_same_category_stops(self):
        self.cursor.execute("INSERT #FixtureInput VALUES ('Early','Note','Note');")
        with self.assertRaisesRegex(Exception, 'conflicting mapping statuses'):
            self.results()

    def test_duplicate_same_mapping_counts_once_and_no_match_is_kept(self):
        self.cursor.execute("INSERT #FixtureInput VALUES (' Early ','Note','QDB'),('Missing','Note',NULL);")
        summary, detail, items = self.results()
        self.assertEqual(summary[0][1], 6)
        self.assertEqual(tuple(float(v) for v in summary[0][11:]), (1,5,3,60))
        missing = next(r for r in items if r[0] == 'Missing')
        self.assertEqual(missing[2:6], ('Not Mapped','No VIO Match',0,0))
        self.assertEqual(detail[-1][3], 'Missing')

    def test_no_vio_matches_has_no_percentage(self):
        self.cursor.execute('DELETE FROM #FixtureVio;')
        summary, _, _ = self.results()
        self.assertEqual(summary[0][11:], (5,0,0,None))


if __name__ == '__main__':
    unittest.main()
