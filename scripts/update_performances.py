"""Export approved Excel performances; run from repository root."""
import argparse, json, hashlib, math
from pathlib import Path
from datetime import datetime, date
from urllib.parse import urlparse
from openpyxl import load_workbook

# Approximate city centers, not venue coordinates. Extend via Locations sheet.
CENTERS = {('dallas','texas','usa'):(32.7767,-96.7970), ('anaheim','california','usa'):(33.8366,-117.9143)}
def clean(v): return str(v).strip() if v is not None else ''
def key(city,state,country):
    c=clean(country).lower()
    return (clean(city).lower(),clean(state).lower(), 'usa' if c in ('us','usa','united states','united states of america') else c)
def coords(a,b):
    if a is None and b is None: return None
    a,b=float(a),float(b)
    if not (math.isfinite(a) and math.isfinite(b) and -90<=a<=90 and -180<=b<=180): raise ValueError('Invalid coordinates')
    return a,b
def export(source):
    w=load_workbook(source,data_only=True)
    centers=dict(CENTERS)
    for c,s,n,a,b,*_ in w['Locations'].iter_rows(min_row=2,values_only=True):
        if c and s and n and (a is not None or b is not None): centers[key(c,s,n)]=coords(a,b)
    rows=w['Performances'].values
    headers=next(rows); result=[]; ids=set(); errors=[]
    for i,values in enumerate(rows,2):
        r=dict(zip(headers,values))
        if clean(r.get('Public')).lower()!='yes' or clean(r.get('Status')).lower()=='cancelled': continue
        try:
            d=r['Date']; status=clean(r['Status']).lower()
            if not isinstance(d,(date,datetime)): raise ValueError('Date must be an Excel date')
            if status not in ('scheduled','completed'): raise ValueError('Invalid status')
            fields={k.lower():clean(r[k]) for k in ('Artist','Event','Venue','City','State','Country','Type','Role')}
            if not all(fields[k] for k in ('artist','city','state','country','type','role')): raise ValueError('Missing required field')
            loc=key(r['City'],r['State'],r['Country']); point=coords(r['Latitude'],r['Longitude']) or centers.get(loc)
            if point is None: raise ValueError('Missing coordinates; add city to Locations sheet')
            day=d.strftime('%Y-%m-%d'); ident=clean(r['Performance ID']) or 'ROB-'+hashlib.sha256('|'.join([day,fields['artist'],fields['event'],fields['venue'],*loc,fields['role']]).casefold().encode()).hexdigest()[:16]
            if ident in ids: raise ValueError('Duplicate performance ID or record')
            url=clean(r['Event URL'])
            if url and (urlparse(url).scheme not in ('http','https') or not urlparse(url).netloc): raise ValueError('Invalid event URL')
            ids.add(ident); result.append(dict(id=ident,date=day,**fields,status=status,eventUrl=url,latitude=point[0],longitude=point[1],travelMode=clean(r.get('Travel Mode')),tourId=clean(r.get('Tour ID'))))
        except (ValueError,TypeError,KeyError) as e: errors.append(f'Row {i}: {e}')
    if errors: raise ValueError('\n'.join(errors))
    return sorted(result,key=lambda r:(r['date'],r['id']))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('workbook'); p.add_argument('--output',default='data/performances.json'); a=p.parse_args()
    try: records=export(a.workbook)
    except (ValueError,KeyError) as e: p.exit(1,f'Export stopped: {e}\n')
    dest=Path(a.output); dest.parent.mkdir(parents=True,exist_ok=True); tmp=dest.with_suffix('.tmp'); tmp.write_text(json.dumps(records,indent=2,ensure_ascii=False)+'\n',encoding='utf-8'); tmp.replace(dest); print(f'Exported {len(records)} approved records to {dest}')
