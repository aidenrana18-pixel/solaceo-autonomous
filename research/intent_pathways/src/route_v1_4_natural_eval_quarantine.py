#!/usr/bin/env python3
"""Route adjudicated pilot records into primary, ambiguous quarantine, and exclusions."""
import json, sys
from pathlib import Path

def route(source: Path, output_dir: Path):
    primary=[]; ambiguous=[]; excluded=[]
    for line_no,line in enumerate(source.read_text().splitlines(),1):
        if not line.strip(): continue
        record=json.loads(line)
        status=record.get('metadata',{}).get('adjudication_status')
        if status=='quarantined_ambiguous': ambiguous.append(record)
        elif status=='excluded_out_of_scope': excluded.append(record)
        elif status=='adjudicated': primary.append(record)
        elif status=='pending': raise ValueError(f'line {line_no}: pending record cannot enter a frozen scoring set')
        else: raise ValueError(f'line {line_no}: unknown adjudication_status {status!r}')
    output_dir.mkdir(parents=True,exist_ok=True)
    (output_dir/'primary_adjudicated.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in primary))
    (output_dir/'quarantined_ambiguous.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in ambiguous))
    (output_dir/'excluded_out_of_scope.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in excluded))
    return {'primary':len(primary),'quarantined_ambiguous':len(ambiguous),'excluded_out_of_scope':len(excluded)}

if __name__=='__main__':
    if len(sys.argv)!=3: raise SystemExit('usage: route_v1_4_natural_eval_quarantine.py INPUT.jsonl OUTPUT_DIR')
    print(json.dumps(route(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))
