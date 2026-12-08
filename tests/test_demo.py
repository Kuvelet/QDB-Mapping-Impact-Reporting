import sys,json,unittest
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from demo_workflow import analyze,BASE
from qdb_email import submit_to_outlook

class DemoTests(unittest.TestCase):
    def test_shared_rows_categories_and_coverage(self):
        results=analyze(json.loads((BASE/'samples/mappings.json').read_text()),json.loads((BASE/'samples/applications.json').read_text()))
        self.assertEqual(results[0][0],[6,8,5,62.5,8,4,66.67,2,5,83.33,3,1,7,5,71.43])
        early={r[1]:r for r in results[2] if r[0]=='Early'}
        self.assertEqual(early['Note'][2],'Mapped')
        self.assertEqual(early['Split Year'][2],'Not Mapped')
        self.assertEqual(early['Note'][4:6],[3,2])
        self.assertEqual(early['Split Year'][4:6],[3,2])
    def test_empty_vio_and_conflicting_duplicates(self):
        self.assertEqual(analyze([{'Text':'a','Category':'Note','MappingType':'QDB'}],[])[0][0][-1],None)
        with self.assertRaises(ValueError):
            analyze([{'Text':'a','Category':'Note','MappingType':s} for s in ['QDB','Note']],[])
    def test_demo_send_is_blocked_even_with_confirmation(self):
        with TemporaryDirectory() as folder:
            (Path(folder)/'DEMO_ONLY').touch()
            with patch('qdb_email.subprocess.run') as transport:
                with self.assertRaisesRegex(ValueError,'Demo mode cannot send'):
                    submit_to_outlook(folder,{},confirmed=True)
                transport.assert_not_called()

if __name__=='__main__':unittest.main()
