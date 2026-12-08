from __future__ import annotations
import json, re, hashlib, random, collections
from pathlib import Path
from sklearn.pipeline import make_pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
ROOT=Path(__file__).resolve().parent
SRC=ROOT/'V1_4_GATE3B_MULTITURN_DATASET.jsonl'
OUT=ROOT/'V1_4_GATE3B_CLEAN_MULTITURN_DATASET.jsonl'
REPORT=ROOT/'V1_4_GATE3B_CLEAN_DATASET_AUDIT.json'
rows=[json.loads(x) for x in SRC.read_text().splitlines() if x.strip()]
for r in rows:
    t1=re.sub(r'\s*Please treat this as case [^.]+\.', '', r['turn1']).strip()
    t2=re.sub(r'\s*Record reference [^.]+\.', '', r['turn2']).strip()
    # Remove a raw transition-label token used as an ordinary verb.
    t2=re.sub(r'\bTo resolve the uncertainty\b', 'To settle the uncertainty', t2, flags=re.I)
    t1=re.sub(r'\bplan\b', 'approach', t1, flags=re.I)
    t2=re.sub(r'\bplan\b', 'approach', t2, flags=re.I)
    r['turn1']=t1; r['turn2']=t2; r['concat']=t1+' [TURN 2] '+t2
# Hard fail: no embedded identifier phrases or raw label tokens in model-visible text.
labels={'reflect','plan','explain','clarify_scope','negate','resolve','pivot'}
violations=[]
for r in rows:
  for field in ('turn1','turn2'):
    s=r[field]
    if re.search(r'\bcase\s+',s,re.I) or re.search(r'\brecord\s+reference\b',s,re.I):
      violations.append((r['id'],field,'identifier-pattern'))
    toks=set(re.findall(r'[a-z_]+',s.lower()))
    bad=sorted(toks & labels)
    if bad: violations.append((r['id'],field,'raw-label-token:'+','.join(bad)))
# Mask exact annotated Turn-1 cue spans, then test whether remaining text leaks goal.
def masked_turn1(r):
  cue=r['goal_cue']['turn1']; assert cue and cue in r['turn1'],(r['id'],cue)
  return r['turn1'].replace(cue,'[MASK]',1)
tr=[r for r in rows if r['split']=='train']
t1x=[masked_turn1(r) for r in tr]; t1y=[r['goal_t1'] for r in tr]
res=[r for r in rows if r['update']=='resolve']
t2x=[r['turn2'] for r in res]; t2y=[r['goal_t1'] for r in res]
cv=StratifiedKFold(n_splits=5,shuffle=True,random_state=20261207)
def clf(): return make_pipeline(TfidfVectorizer(ngram_range=(1,2),min_df=2,sublinear_tf=True),LogisticRegression(max_iter=2000,C=1.0))
def audit(X,y):
 obs=float(cross_val_score(clf(),X,y,cv=cv,scoring='accuracy').mean())
 rng=random.Random(20261207); scores=[]
 for _ in range(99):
  yp=list(y); rng.shuffle(yp); scores.append(float(cross_val_score(clf(),X,yp,cv=cv,scoring='accuracy').mean()))
 p=(1+sum(v>=obs for v in scores))/(1+len(scores))
 return {'n':len(y),'classes':sorted(set(y)),'chance':.25,'observed_5fold_cv_accuracy':obs,'permutation_p_value_99':p,'max_accuracy_threshold':.30,'min_permutation_p_value':.05,'pass':bool(obs<=.30 and p>.05)}
turn1_audit=audit(t1x,t1y)
resolve_audit=audit(t2x,t2y)
report={'status':'clean_gate3b_stage1_audit','source_dataset_sha256':hashlib.sha256(SRC.read_bytes()).hexdigest(),'dataset_file':OUT.name,'n_total':len(rows),'train_n':len(tr),'target_n':len(rows)-len(tr),'model_visible_identifier_and_label_violations':violations,'turn1_goal_cue_masked_5fold_leakage_audit':turn1_audit,'turn2_resolve_only_5fold_leakage_audit':resolve_audit,'metadata_ids_retained_only_in_json_fields':True,'turn1_text_unique':len({r['turn1'] for r in rows})==len(rows),'turn2_text_unique':len({r['turn2'] for r in rows})==len(rows),'hard_fail_pass':not violations and turn1_audit['pass'] and resolve_audit['pass']}
if not report['hard_fail_pass']:
 print(json.dumps(report,indent=2)); raise SystemExit('CLEAN STAGE-1 HARD FAIL')
OUT.write_text(''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows))
report['dataset_sha256']=hashlib.sha256(OUT.read_bytes()).hexdigest()
REPORT.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
print(json.dumps(report,indent=2)); print('DATASET_SHA256',report['dataset_sha256']); print('AUDIT_SHA256',hashlib.sha256(REPORT.read_bytes()).hexdigest())
