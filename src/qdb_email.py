"""Review a generated report email; sending requires the user's explicit confirmation."""
from datetime import datetime
from email.utils import getaddresses
from html import escape
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText

BASE = Path(__file__).resolve().parent
SETTINGS = BASE / 'email_settings.json'


class EmailNotSubmitted(RuntimeError):
    """The transport failed before calling Outlook.Send; retry is safe."""


def build_draft(folder):
    folder = Path(folder)
    manifest = json.loads((folder / 'impact_results/manifest.json').read_text(encoding='utf-8'))
    values = json.loads((folder / 'impact_results/result_1.jsonl').read_text(encoding='utf-8'))
    if len(values) not in (11, 15):
        raise ValueError('Unexpected impact summary layout.')
    total_vio, total, mapped, completion, cells, rows, share, descriptions, potential_rows, potential_share, potential_descriptions = values[:11]
    if len(values) == 15:
        without_vio, with_vio, mapped_with_vio, vio_completion = values[11:]
    else:
        # Older saved reports retain their original snapshot and mapping rule.
        with_vio = mapped_with_vio = item_count = 0
        with (folder / 'impact_results/result_3.jsonl').open(encoding='utf-8') as source:
            for line in source:
                item = json.loads(line)
                item_count += 1
                if item[5] > 0:
                    with_vio += 1
                    mapped_with_vio += item[2] == 'Mapped'
        if item_count != total:
            raise ValueError('Saved mapping-item count differs from the summary.')
        without_vio = total - with_vio
        vio_completion = 100 * mapped_with_vio / with_vio if with_vio else None
    vio_percent = f'{vio_completion:.2f}%' if vio_completion is not None else 'N/A'
    coverage_percent = f'{100 * rows / potential_rows:.2f}%' if potential_rows else 'N/A'
    stamp = datetime.fromisoformat(manifest['generated_at'])
    settings = json.loads(SETTINGS.read_text(encoding='utf-8'))
    return dict(settings,
        subject=f'QDB Mapping Project - {stamp:%m%d%Y}',
        intro=(f'Hello Team,\n\nPlease see below for the latest QDB mapping update.\n\n'
               f'This report covers all PIM mapping categories and searches {total_vio:,} VIO application rows. '
               'Each text-and-category combination counts as one tag.'),
        overview=[['Total tags', f'{total:,}'],
                  ['Tags with no VIO application match', f'{without_vio:,}'],
                  ['Tags with a VIO application match', f'{with_vio:,}']],
        table=[['Total mapped tags', f'{mapped:,}', f'{total:,}'],
               ['Overall mapping completion', f'{completion:.2f}%', '100%'],
               ['Mapped tags with a VIO application match', f'{mapped_with_vio:,}', f'{with_vio:,}'],
               ['Mapping completion — tags with VIO matches', vio_percent, '100%' if with_vio else 'N/A'],
               ['Unique VIO application rows affected', f'{rows:,}', f'{potential_rows:,}'],
               ['VIO application coverage completion', coverage_percent, '100%' if potential_rows else 'N/A'],
               ['Descriptions affected', f'{descriptions:,}', f'{potential_descriptions:,}']],
        closing=(f'Mapped notes currently appear in {cells:,} matching cells across the catalog.\n\n'
                 'The attached Excel report includes the overall impact, description details, and a summary '
                 'for each text-and-category mapping, including mapped tags and those still needing attention.\n\nThank you!'),
        attachment=str((folder / 'QDB_Mapping_Impact_Report.xlsx').resolve()))


def addresses(text):
    parsed = getaddresses([text.replace(';', ',')])
    result = []
    for _, address in parsed:
        if not address or '@' not in address or any(c.isspace() for c in address) or '\r' in address or '\n' in address:
            raise ValueError('Enter full email addresses separated by semicolons.')
        if address.lower() not in [v.lower() for v in result]:
            result.append(address)
    return result


def render_html(draft):
    def paragraph(text):
        return ''.join('<p>' + escape(part).replace('\n', '<br>') + '</p>' for part in text.split('\n\n'))
    def table(headings, data):
        header = '<tr>' + ''.join(f'<th style="background:#203864;color:white;padding:8px;text-align:left">{escape(v)}</th>' for v in headings) + '</tr>'
        rows = ''.join('<tr>' + ''.join(f'<td style="border:1px solid #d9e2f3;padding:8px">{escape(str(v))}</td>' for v in row) + '</tr>' for row in data)
        return '<table style="border-collapse:collapse">' + header + rows + '</table>'
    overview = table(['Tag overview', 'Count'], draft['overview']) + '<br>' if draft.get('overview') else ''
    return '<html><body style="font-family:Calibri,Arial,sans-serif;font-size:11pt">' + paragraph(draft['intro']) + overview + table(['Metric', 'Current', 'If All Tags Are Mapped'], draft['table']) + paragraph(draft['closing']) + '</body></html>'


def save_draft(folder, draft):
    folder = Path(folder)
    (folder / 'email_draft.json').write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8')
    (folder / 'email_draft.html').write_text(render_html(draft), encoding='utf-8')
    SETTINGS.write_text(json.dumps({k: draft[k] for k in ('from','to','cc')}, indent=2), encoding='utf-8')


def submit_to_outlook(folder, draft, *, confirmed=False):
    if not confirmed:
        raise ValueError('Email sending requires confirmation.')
    if (Path(folder) / 'DEMO_ONLY').exists():
        raise ValueError('Demo mode cannot send email.')
    to, cc = addresses(draft['to']), addresses(draft['cc']) if draft['cc'].strip() else []
    if not to or len(addresses(draft['from'])) != 1 or not draft['subject'].strip():
        raise ValueError('From, To, and Subject are required.')
    if '\n' in draft['subject'] or '\r' in draft['subject']:
        raise ValueError('Subject must be a single line.')
    if not Path(draft['attachment']).is_file():
        raise ValueError('The Excel attachment is missing.')
    folder = Path(folder)
    status_path = folder / 'email_send_status.json'
    if status_path.exists():
        previous = json.loads(status_path.read_text(encoding='utf-8'))
        if previous.get('status') in ('submitting','submitted_to_outlook','unknown_check_outlook'):
            raise ValueError('This report already has a send attempt. Check Outlook Sent Items and Outbox before sending another copy.')
    request = dict(draft, to=to, cc=cc, html=render_html(draft), confirmed_by_user=True)
    request_path = folder / 'email_send_request.json'
    status = {'status':'submitting','from':draft['from'],'to':to,'cc':cc,
              'subject':draft['subject'],'attempted_at':datetime.now().astimezone().isoformat()}
    # Exclusive creation prevents two review windows from submitting the same run.
    try:
        with status_path.open('x', encoding='utf-8') as output:
            json.dump(status, output, indent=2)
    except FileExistsError:
        raise ValueError('A send attempt already exists for this report. Check Outlook before sending another copy.') from None
    try:
        request_path.write_text(json.dumps(request, ensure_ascii=False), encoding='utf-8')
        result = subprocess.run([sys.executable,
                                 str(BASE / 'outlook_send_report.py'),str(request_path)],
                                capture_output=True, text=True, timeout=120,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            try:
                outcome = json.loads(result.stdout)
            except (ValueError, TypeError):
                outcome = {}
            if outcome.get('status') == 'failed_before_send':
                raise EmailNotSubmitted(outcome.get('error', 'Outlook preparation failed. Nothing was sent.'))
            raise RuntimeError((result.stderr or result.stdout).strip()[-2000:])
        status['status'] = 'submitted_to_outlook'
    except EmailNotSubmitted as exc:
        status.update(status='failed_before_send', error=str(exc))
        raise
    except BaseException:
        status['status'] = 'unknown_check_outlook'
        raise
    finally:
        status_path.write_text(json.dumps(status, indent=2), encoding='utf-8')
        if status['status'] == 'failed_before_send':
            status_path.rename(folder / ('email_send_failed_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.json'))


class EmailReview:
    def __init__(self, parent, folder):
        self.folder = Path(folder)
        self.draft = build_draft(folder)
        saved = self.folder / 'email_draft.json'
        if saved.is_file():
            previous = json.loads(saved.read_text(encoding='utf-8'))
            for key in ('from','to','cc','subject','intro','closing'):
                if key in previous:
                    self.draft[key] = previous[key]
        self.events = queue.Queue()
        self.sending = False
        self.window = tk.Toplevel(parent)
        self.window.title('Review QDB report email')
        self.window.geometry('1060x850')
        self.window.minsize(850,700)
        frame = ttk.Frame(self.window, padding=16)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Review the email before sending', font=('Segoe UI',16,'bold')).pack(anchor='w', pady=(0,10))
        self.fields = {}
        for key, label in [('from','From'),('to','To'),('cc','Cc'),('subject','Subject')]:
            line = ttk.Frame(frame); line.pack(fill='x', pady=3)
            ttk.Label(line,text=label,width=9).pack(side='left')
            value = tk.StringVar(value=self.draft[key]); self.fields[key] = value
            ttk.Entry(line,textvariable=value).pack(side='left',fill='x',expand=True)
        self.intro = ScrolledText(frame,height=7,wrap='word',font=('Segoe UI',10))
        self.intro.pack(fill='both',expand=True,pady=(12,8)); self.intro.insert('1.0',self.draft['intro'])
        overview = ttk.Treeview(frame,columns=('metric','count'),show='headings',height=3)
        overview.heading('metric',text='Tag overview'); overview.column('metric',width=720,anchor='w')
        overview.heading('count',text='Count'); overview.column('count',width=180,anchor='w')
        for row in self.draft['overview']: overview.insert('', 'end',values=row)
        overview.pack(fill='x',pady=(0,8))
        grid = ttk.Treeview(frame,columns=('metric','current','potential'),show='headings',height=len(self.draft['table']))
        for col, title, width in [('metric','Metric',440),('current','Current',180),('potential','If All Tags Are Mapped',280)]:
            grid.heading(col,text=title); grid.column(col,width=width,anchor='w')
        for row in self.draft['table']: grid.insert('', 'end',values=row)
        grid.pack(fill='x')
        self.closing = ScrolledText(frame,height=6,wrap='word',font=('Segoe UI',10))
        self.closing.pack(fill='both',expand=True,pady=8); self.closing.insert('1.0',self.draft['closing'])
        ttk.Label(frame,text='Attachment: '+Path(self.draft['attachment']).name).pack(anchor='w')
        self.status = tk.StringVar(value='No email has been sent. Review the recipients and draft, then choose Send Email.')
        ttk.Label(frame,textvariable=self.status,wraplength=990).pack(anchor='w',pady=8)
        buttons = ttk.Frame(frame); buttons.pack(fill='x')
        self.send_button = ttk.Button(buttons,text='Send Email',command=self.send)
        self.send_button.pack(side='left')
        if (self.folder / 'DEMO_ONLY').exists():
            self.send_button.config(state='disabled')
            self.status.set('Fictional sample data. Email sending is disabled in demo mode.')
        elif (self.folder / 'email_send_status.json').exists():
            self.send_button.config(state='disabled')
            self.status.set('This report already has a send attempt. Check Outlook Sent Items and Outbox before sending another copy.')
        ttk.Button(buttons,text='Save Draft',command=self.save).pack(side='left',padx=8)
        ttk.Button(buttons,text='Close Without Sending',command=self.close).pack(side='right')
        self.window.protocol('WM_DELETE_WINDOW',self.close)
        self.window.after(150,self.poll)

    def collect(self):
        return dict(self.draft, **{k:v.get().strip() for k,v in self.fields.items()},
                    intro=self.intro.get('1.0','end-1c'),closing=self.closing.get('1.0','end-1c'))

    def save(self):
        save_draft(self.folder,self.collect())
        self.status.set('Draft saved in the report folder. No email was sent.')

    def send(self):
        if self.sending: return
        draft = self.collect()
        try:
            if not addresses(draft['to']): raise ValueError('Enter at least one recipient.')
            if len(addresses(draft['from'])) != 1: raise ValueError('Enter one sender email address.')
            if draft['cc']: addresses(draft['cc'])
        except ValueError as exc:
            messagebox.showerror('Check recipients',str(exc),parent=self.window); return
        if not messagebox.askyesno('Send this email?',
                f"From: {draft['from']}\nTo: {draft['to']}\nCc: {draft['cc'] or '(none)'}\n\n"
                f"Subject: {draft['subject']}\nAttachment: {Path(draft['attachment']).name}\n\nSend now?",parent=self.window): return
        save_draft(self.folder,draft)
        self.sending = True; self.send_button.config(state='disabled')
        self.status.set('Submitting to Outlook...')
        def worker():
            try:
                submit_to_outlook(self.folder,draft,confirmed=True)
                self.events.put(('success','Submitted to Outlook for sending. Check Sent Items or Outbox for delivery status.'))
            except Exception as exc:
                self.events.put(('error',str(exc)))
        threading.Thread(target=worker,daemon=False).start()

    def poll(self):
        try: kind, text = self.events.get_nowait()
        except queue.Empty: pass
        else:
            self.sending = False
            self.status.set(text)
            if kind == 'error':
                if not (self.folder / 'email_send_status.json').exists():
                    self.send_button.config(state='normal')
                messagebox.showerror('Email submission needs attention',text,parent=self.window)
        if self.window.winfo_exists(): self.window.after(150,self.poll)

    def close(self):
        if self.sending:
            messagebox.showinfo('Email submission running','Please wait for Outlook to respond.',parent=self.window); return
        self.window.destroy()


if __name__ == '__main__':
    import sys
    root = tk.Tk(); root.withdraw()
    review = EmailReview(root,Path(sys.argv[1]))
    review.window.bind('<Destroy>',lambda event: root.quit() if event.widget == review.window else None)
    root.mainloop()
