import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
"""All send operations are mocked. These tests never send email."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

import qdb_email as mail


class EmailTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.folder = Path(self.temp.name)
        attachment = self.folder / 'report.xlsx'
        attachment.write_bytes(b'fixture')
        self.draft = {'from':'sender@example.com','to':'recipient@example.com','cc':'',
                      'subject':'QDB report','intro':'Hello <Team> & everyone',
                      'table':[['Mapped','10','20']],'closing':'Thank you!',
                      'attachment':str(attachment)}

    def tearDown(self):
        self.temp.cleanup()

    def test_no_confirmation_never_calls_outlook(self):
        with patch.object(mail.subprocess,'run') as run:
            with self.assertRaisesRegex(ValueError,'confirmation'):
                mail.submit_to_outlook(self.folder,self.draft)
            run.assert_not_called()

    def test_email_uses_vio_only_denominator(self):
        results = self.folder/'impact_results'
        results.mkdir()
        (results/'manifest.json').write_text(json.dumps({'generated_at':'2026-12-08T10:00:00-05:00'}))
        (results/'result_1.jsonl').write_text(json.dumps([1000,100,80,80,400,200,20,10,300,30,12,20,80,60,75]))
        draft = mail.build_draft(self.folder)
        table = {row[0]:row[1] for row in draft['table']}
        overview = dict(draft['overview'])
        self.assertEqual(overview['Total tags'],'100')
        self.assertEqual(overview['Tags with no VIO application match'],'20')
        self.assertEqual(table['VIO application coverage completion'],'66.67%')
        self.assertNotIn('Share of total application rows affected',table)
        self.assertEqual(mail.render_html(draft).count('<table '),2)
        self.assertEqual(table['Overall mapping completion'],'80.00%')
        self.assertEqual(table['Mapping completion — tags with VIO matches'],'75.00%')
        self.assertIn('75.00%',mail.render_html(draft))

    def test_old_saved_report_derives_metrics_from_its_own_items(self):
        results = self.folder/'impact_results'
        results.mkdir()
        (results/'manifest.json').write_text(json.dumps({'generated_at':'2026-12-07T10:00:00-05:00'}))
        (results/'result_1.jsonl').write_text(json.dumps([1000,3,2,66.67,400,200,20,10,300,30,12]))
        items = [['a','Note','Mapped','Found In VIO',4,3,'Note'],
                 ['b','Note','Not Mapped','Found In VIO',3,2,'Note'],
                 ['c','Note','Mapped','No VIO Match',0,0,'No VIO Match']]
        (results/'result_3.jsonl').write_text('\n'.join(json.dumps(i) for i in items))
        draft = mail.build_draft(self.folder)
        table = {row[0]:row[1] for row in draft['table']}
        self.assertEqual(dict(draft['overview'])['Tags with no VIO application match'],'1')
        self.assertEqual(table['Mapped tags with a VIO application match'],'1')
        self.assertEqual(table['Mapping completion — tags with VIO matches'],'50.00%')

    def test_confirmed_submission_payload_and_duplicate_prevention(self):
        with patch.object(mail.subprocess,'run',return_value=Mock(returncode=0)) as run:
            mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            payload=json.loads((self.folder/'email_send_request.json').read_text())
            self.assertEqual(payload['to'],['recipient@example.com'])
            self.assertEqual(payload['attachment'],self.draft['attachment'])
            self.assertIn('Hello &lt;Team&gt; &amp; everyone',payload['html'])
            self.assertTrue(payload['confirmed_by_user'])
            self.assertEqual(json.loads((self.folder/'email_send_status.json').read_text())['status'],'submitted_to_outlook')
            with self.assertRaisesRegex(ValueError,'already has a send attempt'):
                mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            self.assertEqual(run.call_count,1)

    def test_error_is_not_retried_or_reported_as_sent(self):
        with patch.object(mail.subprocess,'run',side_effect=RuntimeError('simulated timeout')) as run:
            with self.assertRaises(RuntimeError):
                mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            self.assertEqual(json.loads((self.folder/'email_send_status.json').read_text())['status'],'unknown_check_outlook')
            with self.assertRaises(ValueError):
                mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            self.assertEqual(run.call_count,1)

    def test_missing_attachment_and_invalid_recipients_block_send(self):
        with patch.object(mail.subprocess,'run') as run:
            self.draft['to']='Gio'
            with self.assertRaises(ValueError): mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            self.draft['to']='recipient@example.com'
            Path(self.draft['attachment']).unlink()
            with self.assertRaises(ValueError): mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
            run.assert_not_called()

    def test_failure_before_send_is_archived_and_can_be_retried(self):
        result = Mock(returncode=1, stdout=json.dumps({'status':'failed_before_send','error':'Account unavailable'}), stderr='')
        with patch.object(mail.subprocess,'run',return_value=result):
            with self.assertRaises(mail.EmailNotSubmitted):
                mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
        self.assertFalse((self.folder/'email_send_status.json').exists())
        self.assertEqual(len(list(self.folder.glob('email_send_failed_*.json'))),1)
        with patch.object(mail.subprocess,'run',return_value=Mock(returncode=0)):
            mail.submit_to_outlook(self.folder,self.draft,confirmed=True)
        self.assertEqual(json.loads((self.folder/'email_send_status.json').read_text())['status'],'submitted_to_outlook')


if __name__ == '__main__': unittest.main()
