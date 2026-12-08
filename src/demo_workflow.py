"""Offline illustration of the report rules using fictional records only.

Production analysis remains in sql/mapping_impact.sql. This small Python engine
uses the same counting rules; it does not emulate SQL Server locale collations.
"""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
from uuid import uuid4

BASE=Path(__file__).resolve().parent.parent
FIELDS=['BodyStyle','BrakeType','CarbNumber','CarbType','Color','Connection Type',
        'Cylinder Head Type','Emissions','FootNote','Lead Length','Note','OE Number','Split Year']

def pct(a,b):
    return float((Decimal(a)*100/Decimal(b)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if b else None

def analyze(mapping_rows, applications):
    tags={}
    for record in mapping_rows:
        key=(record['Text'].strip(' '),record['Category'].strip(' '))
        if not all(key):raise ValueError('Blank text/category')
        mapped=record.get('MappingType') in ('QDB','Other / Review')
        if key in tags and tags[key]!=mapped:raise ValueError('Conflicting mapping statuses')
        tags[key]=mapped
    if not tags:raise ValueError('Empty mapping input')
    cells={key:{(i,col) for i,row in enumerate(applications) for col in FIELDS
                if row.get(col) is not None and str(row[col]).strip(' ')==key[0]} for key in tags}
    all_cells=set().union(*cells.values())
    mapped_cells=set().union(*(cells[k] for k in tags if tags[k]))
    all_rows={i for i,c in all_cells};mapped_rows={i for i,c in mapped_cells}
    with_vio=sum(bool(c) for c in cells.values())
    mapped_with_vio=sum(tags[k] and bool(cells[k]) for k in tags)
    desc=lambda i: applications[i].get('Description')
    summary=[[len(applications),len(tags),sum(tags.values()),pct(sum(tags.values()),len(tags)),
              len(mapped_cells),len(mapped_rows),pct(len(mapped_rows),len(applications)),
              len({desc(i) for i in mapped_rows}),len(all_rows),pct(len(all_rows),len(applications)),
              len({desc(i) for i in all_rows}),len(tags)-with_vio,with_vio,mapped_with_vio,pct(mapped_with_vio,with_vio)]]
    details=[]
    for description in {row.get('Description') for row in applications}:
        potential=sum(desc(i)==description for i,c in all_cells)
        matched=False
        for (text,category),mapped in tags.items():
            hits={(i,c) for i,c in cells[text,category] if desc(i)==description}
            if not hits:continue
            matched=True
            details.append(['Note Found In Description',description or '(No description)',potential,text,category,
                            'Mapped' if mapped else 'Not Mapped','Found In VIO',len(hits),len({i for i,c in hits}),
                            '; '.join(sorted({c for i,c in hits})),len({desc(i) for i,c in cells[text,category]})])
        if not matched:
            details.append(['Description With No Match To Combined QDB Mapping List Notes',description or '(No description)',0,None,None,None,None,None,None,None,None])
    details.sort(key=lambda r:(-r[2],'' if r[1]=='(No description)' else r[1],0 if r[5]=='Mapped' else 1,-(r[8] or 0),r[3] or '',r[4] or ''))
    items=[]
    for (text,category),mapped in tags.items():
        hits=cells[text,category]
        status='Mapped' if mapped else 'Not Mapped'
        columns='; '.join(sorted({c for i,c in hits})) or 'No VIO Match'
        items.append([text,category,status,'Found In VIO' if hits else 'No VIO Match',len(hits),len({i for i,c in hits}),columns])
    items.sort(key=lambda r:(-r[4],-r[5],r[0],r[1]))
    for r in sorted((r for r in items if not r[4]),key=lambda r:(r[2]!='Mapped',r[0],r[1])):
        details.append(['Note With No VIO Match',None,None,r[0],r[1],r[2],'No VIO Match',0,0,'No VIO Match',0])
    return [summary,details,items]

def run_report(log=print):
    from workbook_export import export_workbook
    from qdb_impact_report import verify_workbook
    from qdb_email import build_draft,render_html
    folder=BASE/'outputs'/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:6])
    data=folder/'impact_results';data.mkdir(parents=True)
    (folder/'DEMO_ONLY').write_text('Fictional data. No live connections or email sending.\n')
    log('Loading fictional sample mappings and applications...')
    mappings=json.loads((BASE/'samples/mappings.json').read_text())
    applications=json.loads((BASE/'samples/applications.json').read_text())
    results=analyze(mappings,applications)
    sql=(BASE/'sql/mapping_impact.sql').read_text(encoding='utf-8')
    sections=re.split(r'-- RESULT [123]:',sql)[1:]
    metadata=[]
    for i,(name,rows,section) in enumerate(zip(['Overall Impact','Description Details','Mapping Items'],results,sections),1):
        headers=re.findall(r'AS \[([^\]]+)\]',section)
        assert len(headers)==len(rows[0]),(name,headers)
        path=data/f'result_{i}.jsonl'
        path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
        metadata.append(dict(name=name,headers=headers,path=str(path),rows=len(rows)))
        log(f'{name}: {len(rows)} rows')
    (data/'manifest.json').write_text(json.dumps(dict(generated_at=datetime.now().astimezone().isoformat(),tables=metadata),indent=2),encoding='utf-8')
    workbook=folder/'QDB_Mapping_Impact_Report.xlsx'
    log('Writing and verifying the three Excel tabs...')
    export_workbook(metadata,workbook)
    verify_workbook(workbook,metadata)
    draft=build_draft(folder)
    (folder/'email_draft.html').write_text(render_html(draft),encoding='utf-8')
    (folder/'email_draft.json').write_text(json.dumps(draft,indent=2),encoding='utf-8')
    log('Complete. Sample Excel report and email preview are ready. No email was sent.')
    return folder
