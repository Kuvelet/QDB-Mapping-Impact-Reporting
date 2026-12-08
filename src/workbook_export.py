"""Portable Excel exporter for the public app; no desktop-tool runtime required."""
import json
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.utils import get_column_letter


def export_workbook(metadata, destination):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for number, spec in enumerate(metadata, 1):
        sheet = workbook.create_sheet(spec['name'])
        sheet.append(spec['headers'])
        with Path(spec['path']).open(encoding='utf-8') as source:
            for line in source:
                values = json.loads(line)
                if len(values) != len(spec['headers']):
                    raise ValueError('Result width does not match its header.')
                if sheet.max_row >= 1048576:
                    raise ValueError('Result exceeds Excel sheet capacity; exact JSON results remain available.')
                if any(isinstance(v,str) and len(v.encode('utf-16-le'))//2 > 32767 for v in values):
                    raise ValueError('Result exceeds Excel cell capacity.')
                sheet.append(values)
                for cell,value in zip(sheet[sheet.max_row],values):
                    if isinstance(value,str):
                        cell.data_type='s'  # Preserve literal text, including leading '='.
        if sheet.max_row - 1 != spec['rows']:
            raise ValueError('Result row count mismatch.')
        sheet.sheet_view.showGridLines=False
        sheet.freeze_panes='A2'
        sheet.row_dimensions[1].height=105
        for col, heading in enumerate(spec['headers'],1):
            sheet.column_dimensions[get_column_letter(col)].width=50 if heading in ('Searched Note','VIO Description') else 32
            for cell in sheet.iter_cols(min_col=col,max_col=col):
                for c in cell:
                    c.font=Font(name='Calibri',size=11)
                    c.alignment=Alignment(vertical='top',wrap_text=True)
                    if isinstance(c.value,(int,float)):
                        c.number_format='0.00"%"' if 'Percent' in heading else '#,##0'
            header=sheet.cell(1,col)
            header.font=Font(name='Calibri',size=11,bold=True,color='FFFFFF')
            header.fill=PatternFill('solid',fgColor='203864')
        if spec['rows']:
            table=Table(displayName=f'ImpactTable{number}',ref=sheet.dimensions)
            table.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True)
            sheet.add_table(table)
    workbook.save(destination)
