"""Desktop entry point: double-click or launch with pythonw.exe."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText


class App:
    def __init__(self, root, demo=True):
        self.demo = demo
        self.root = root
        self.events = queue.Queue()
        self.running = False
        self.email_reviews = []
        self.last_folder = Path(__file__).resolve().parent / 'Mapping_Status_Exports'
        root.title('QDB Mapping & Catalog Impact Reporting' + (' — Demo' if demo else ''))
        root.geometry('900x640')
        root.minsize(720, 480)
        outer = ttk.Frame(root, padding=20)
        outer.pack(fill='both', expand=True)
        header = ttk.Frame(outer)
        header.pack(fill='x')
        ttk.Label(header, text='QDB Mapping & Impact Reporting', font=('Segoe UI', 20, 'bold')).pack(side='left')
        logo_path = Path(__file__).resolve().parent / 'assets' / 'smp-logo.png'
        if logo_path.is_file():
            logo = tk.PhotoImage(file=str(logo_path))
            scale = max(1, (logo.width() + 139) // 140, (logo.height() + 49) // 50)
            self.smp_logo = logo.subsample(scale, scale)
            tk.Label(header, image=self.smp_logo, background='#203864', padx=10, pady=6).pack(side='right', padx=(16, 0))
        ttk.Label(outer, text='Fictional sample data • No company-system access • No email sending' if demo else 'Collect mappings, refresh SQL, and report application impact.').pack(anchor='w', pady=(8, 4))
        ttk.Label(outer, text='Offline demo: mapping data → application analysis → Excel → email preview' if demo else 'Live mode: uses your configured PIM and SQL connections').pack(anchor='w')
        ttk.Label(outer, text='Saves an Excel workbook with three report tabs and a reviewable email draft.' if demo else 'Saves the combined CSV and an Excel report with a separate tab for each output.').pack(anchor='w', pady=(4, 16))
        buttons = ttk.Frame(outer)
        buttons.pack(fill='x')
        self.run_button = ttk.Button(buttons, text='Run Report', command=self.start)
        self.run_button.pack(side='left')
        ttk.Button(buttons, text='Open Report Folder', command=self.open_folder).pack(side='left', padx=12)
        ttk.Button(buttons, text='Review Email', command=self.review_email).pack(side='left')
        self.status = tk.StringVar(value='Ready')
        ttk.Label(outer, textvariable=self.status).pack(anchor='w', pady=(18, 8))
        self.progress = ttk.Progressbar(outer, mode='indeterminate')
        self.progress.pack(fill='x')
        self.output = ScrolledText(outer, wrap='word', font=('Consolas', 10), state='disabled')
        self.output.pack(fill='both', expand=True, pady=(12, 0))
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll)

    def start(self):
        if self.running:
            return
        self.running = True
        self.run_button.config(state='disabled')
        self.progress.start()
        self.status.set('Starting report...')
        self.output.config(state='normal')
        self.output.delete('1.0', 'end')
        self.output.config(state='disabled')
        threading.Thread(target=self.worker, daemon=False).start()

    def worker(self):
        try:
            if self.demo:
                from demo_workflow import run_report
            else:
                from qdb_status_workflow import run_report
            folder = run_report(lambda text: self.events.put(('log', text)))
            self.events.put(('success', folder))
        except Exception as exc:
            self.events.put(('error', str(exc)))

    def poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'log':
                self.output.config(state='normal')
                self.output.insert('end', str(value) + '\n')
                self.output.see('end')
                self.output.config(state='disabled')
                self.status.set(str(value))
            else:
                self.running = False
                self.progress.stop()
                self.run_button.config(state='normal')
                if kind == 'success':
                    self.last_folder = Path(value)
                    self.status.set('Complete — three Excel tabs and email preview ready.' if self.demo else 'Complete — SQL refreshed and Excel saved.')
                    self.review_email()
                else:
                    self.status.set('Run failed — see the log and run summary for SQL status.')
                    messagebox.showerror('Report did not finish', str(value))
        self.root.after(100, self.poll)

    def open_folder(self):
        self.last_folder.mkdir(parents=True, exist_ok=True)
        os.startfile(self.last_folder)

    def review_email(self):
        folder = self.last_folder
        if not (folder / 'QDB_Mapping_Impact_Report.xlsx').is_file():
            selected = filedialog.askopenfilename(parent=self.root, title='Select a completed QDB report',
                        initialdir=str(folder), filetypes=[('QDB Excel report', '*.xlsx')])
            if not selected:
                return
            folder = Path(selected).parent
        try:
            from qdb_email import EmailReview
            self.email_reviews.append(EmailReview(self.root, folder))
        except Exception as exc:
            messagebox.showerror('Cannot prepare email draft', str(exc), parent=self.root)

    def close(self):
        if any(review.sending for review in self.email_reviews):
            messagebox.showinfo('Email submission running', 'Please wait for Outlook to respond before closing.')
            return
        if self.running:
            messagebox.showinfo('Report running', 'Please wait for the report and SQL refresh to finish before closing.')
            return
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
