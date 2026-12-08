"""Launch the offline portfolio demo by default. Live mode is explicit."""
import argparse
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / 'src'))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Use your configured PIM and SQL connections')
    parser.add_argument('--headless-demo', action='store_true', help='Generate sample outputs without opening a window')
    args = parser.parse_args()
    if args.live and args.headless_demo:
        parser.error('--headless-demo cannot be combined with --live')
    if args.headless_demo:
        from demo_workflow import run_report
        print(run_report())
    else:
        import tkinter as tk
        module = SourceFileLoader('qdb_app', str(BASE/'src/QDB_Mapping_Status_App.pyw')).load_module()
        root = tk.Tk()
        module.App(root, demo=not args.live)
        root.mainloop()
