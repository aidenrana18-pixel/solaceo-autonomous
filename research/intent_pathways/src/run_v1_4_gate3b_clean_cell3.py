from __future__ import annotations
import json,hashlib,time,importlib.util,collections
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'V1_4_GATE3B_CLEAN_MULTITURN_DATASET.jsonl'
EXPECTED='01f26378dce8053ec4e46ed37316df6e1609a1593cda28ec169b9312540aea0f'
MODEL=Path('/Users/aiden/Downloads/solaceo-bedrock-prototype/research/autonomy/models/all-MiniLM-L6-v2')
spec=importlib.util.spec_from_file_location('cell3base',ROOT/'run_v1_4_gate3_2x2_task_balance_ablation.py'); base=importlib.util.module_from_spec(spec); spec.loader.exec_module(base)
GOALS=base.GOALS; UPDATES=base.UPDATES; ACTIONS=base.ACTIONS; SEED=base.SEED

def cm(rows, gold_key, pred, classes):
 a=np.zeros((len(classes),len(classes)),dtype=int)
 for r,p in zip(rows,pred): a[classes.index(r[gold_key]),int(p)]+=1
 return {'labels':classes,'rows_gold_columns_predicted':a.tolist(),'n':int(a.sum()),'accuracy':float(np.trace(a)/a.sum()) if a.sum() else None,'per_class_recall':{g:(float(a[i,i]/a[i].sum()) if a[i].sum() else None) for i,g in enumerate(classes)}}
def class_recall(rows,key,pred,classes): return cm(rows,key,pred,classes)['per_class_recall']
def grouped_cost(pred,rows,key):
 out={}
 for v in sorted(set(r[key] for r in rows)):
  ix=[i for i,r in enumerate(rows) if r[key]==v]
  out[v]=base.metric(np.asarray(pred)[ix], [rows[i] for i in ix])
 return out
def recall_floor(group_recs):
 vals=[v for d in group_recs for v in d.values() if v is not None]
 return min(vals) if vals else None

def main():
 t0=time.time(); raw=DATA.read_bytes(); dh=hashlib.sha256(raw).hexdigest(); assert dh==EXPECTED, (dh,EXPECTED)
 rows=[json.loads(x) for x in raw.decode().splitlines() if x.strip()]; tr=[r for r in rows if r['split']=='train']; te=[r for r in rows if r['split']=='test']; assert len(tr)==432 and len(te)==288
 source=['food','home','finance']; target=['travel','work']; tok=base.AutoTokenizer.from_pretrained(str(MODEL),local_files_only=True)
 print('FROZEN_DATASET',dh,'train',len(tr),'test',len(te),'device',base.DEVICE,flush=True)
 # Three-fold source-domain LODO: each fold trains on two source domains and validates on the third.
 lodo_goal={'t1':[],'pivot':[]}; lodo_update=[]; fold_records=[]; domain_records=[]
 for fi,valdom in enumerate(source):
  fitdom=[d for d in source if d!=valdom]; a=[r for r in tr if r['domain'] in fitdom]; v=[r for r in tr if r['domain']==valdom]; pv=[r for r in v if r['update']=='pivot']
  mg=base.fit_shared(a,True,False,tok,epochs=8,seed_offset=3100+fi)
  z1=base.shared_logits(mg,v,'t1',tok); zp=base.shared_logits(mg,pv,'pivot',tok)
  mu=base.fit(a,'turn2','update',UPDATES,tok,epochs=8,seed_offset=3200+fi)
  zu=base.logits(mu,v,'turn2',tok)
  y1=np.array([GOALS.index(r['goal_t1']) for r in v]); yp=np.array([GOALS.index(r['replacement_goal']) for r in pv]); yu=np.array([UPDATES.index(r['update']) for r in v])
  lodo_goal['t1'].append((z1,y1,v)); lodo_goal['pivot'].append((zp,yp,pv)); lodo_update.append((zu,yu,v))
  fold_records.append({'validation_domain':valdom,'training_domains':fitdom,'turn1':cm(v,'goal_t1',z1.argmax(1),GOALS),'pivot':cm(pv,'replacement_goal',zp.argmax(1),GOALS),'transition':cm(v,'update',zu.argmax(1),UPDATES)})
 # OOF calibration; minimum temperature remains 1.0.
 t1z=np.concatenate([x[0] for x in lodo_goal['t1']]); t1y=np.concatenate([x[1] for x in lodo_goal['t1']]); pz=np.concatenate([x[0] for x in lodo_goal['pivot']]); py=np.concatenate([x[1] for x in lodo_goal['pivot']]); uz=np.concatenate([x[0] for x in lodo_update]); uy=np.concatenate([x[1] for x in lodo_update])
 T1=max(1.,base.raw_temperature(t1z,t1y)); TP=max(1.,base.raw_temperature(pz,py)); TU=max(1.,base.raw_temperature(uz,uy))
 # OOF minimum class recall across all three LODO validation domains.
 lodo_t1_recs=[]; lodo_p_recs=[]
 for z,y,rs in lodo_goal['t1']: lodo_t1_recs.append(class_recall(rs,'goal_t1',z.argmax(1),GOALS))
 for z,y,rs in lodo_goal['pivot']: lodo_p_recs.append(class_recall(rs,'replacement_goal',z.argmax(1),GOALS))
 lodo_t1_floor=recall_floor(lodo_t1_recs); lodo_p_floor=recall_floor(lodo_p_recs)
 # Final Cell 3 fit on all three source domains, unchanged architecture, masked heads, 3:1 weighting.
 mg=base.fit_shared(tr,True,False,tok,epochs=8,seed_offset=3300)
 checkpoint=ROOT/'V1_4_GATE3B_CLEAN_CELL3_CHECKPOINT.pt'
 base.torch.save({'state_dict':mg.state_dict(),'seed':base.SEED+3300,'architecture':'SharedGoalEncoder(separate=True)','device_used':str(base.DEVICE),'dataset_sha256':dh},checkpoint)
 checkpoint_sha=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
 z1=base.shared_logits(mg,te,'t1',tok); piv=[r for r in te if r['update']=='pivot']; zp=base.shared_logits(mg,piv,'pivot',tok)
 p1=base.probs(z1,T1); pp=base.probs(zp,TP); p2=np.full((len(te),len(GOALS)),.25); pidx=[i for i,r in enumerate(te) if r['update']=='pivot']
 for j,i in enumerate(pidx): p2[i]=pp[j]
 # Final transition model trained on source only.
 mu=base.fit(tr,'turn2','update',UPDATES,tok,epochs=8,seed_offset=3400); zu=base.logits(mu,te,'turn2',tok); pu=base.probs(zu,TU)
 pred,details=base.bayes_update(pu,p1,p2)
 # Exact baselines, trained on same source rows and evaluated on same target rows.
 ms=base.fit(tr,'turn2','gold_action',ACTIONS,tok,seed_offset=3501); me=base.fit(tr,'concat','gold_action',ACTIONS,tok,seed_offset=3502)
 ps=base.logits(ms,te,'turn2',tok).argmax(1); pe=base.logits(me,te,'concat',tok).argmax(1)
 c3=base.metric(pred,te); stat=base.metric(ps,te); single=base.metric(pe,te)
 dstat=base.bca(base.costs(pred,te)-base.costs(ps,te)); dsingle=base.bca(base.costs(pred,te)-base.costs(pe,te))
 # Per-target-domain goal recalls, matrices, costs and transition-specific costs.
 target_detail={}; target_t1_recs=[]; target_p_recs=[]
 for d in target:
  ix=[i for i,r in enumerate(te) if r['domain']==d]; rr=[te[i] for i in ix]; ppred=p1[ix].argmax(1)
  pvix=[i for i in ix if te[i]['update']=='pivot']; prv=[te[i] for i in pvix]; pvp=[pp[j] for j in range(len(pidx)) if pidx[j] in pvix]
  t1rec=class_recall(rr,'goal_t1',ppred,GOALS); prec=class_recall(prv,'replacement_goal',np.asarray(pvp).argmax(1),GOALS)
  target_t1_recs.append(t1rec); target_p_recs.append(prec)
  target_detail[d]={'turn1_confusion_by_transition':{u:cm([r for r in rr if r['update']==u],'goal_t1',p1[[i for i in ix if te[i]['update']==u]].argmax(1),GOALS) for u in UPDATES},'pivot_replacement_goal_confusion':cm(prv,'replacement_goal',np.asarray(pvp).argmax(1),GOALS),'turn1_per_goal_recall':t1rec,'pivot_per_goal_recall':prec,'final_cost':grouped_cost(pred,te,'domain')[d]}
 target_t1_floor=recall_floor(target_t1_recs); target_p_floor=recall_floor(target_p_recs)
 # LODO cost and recall by validation domain, using OOF probabilities and the transition classifier.
 lodo_cost_detail={}
 for fi,valdom in enumerate(source):
  zgoal1,ygoal1,rr=lodo_goal['t1'][fi]; zgoalp,ygp,rpiv=lodo_goal['pivot'][fi]; zu_i,yu_i,ru=lodo_update[fi]
  q1=base.probs(zgoal1,T1); qp=base.probs(zgoalp,TP); qu=base.probs(zu_i,TU)
  q2=np.full((len(ru),len(GOALS)),.25); pividx=[i for i,r in enumerate(ru) if r['update']=='pivot']; pivmap={id(r):j for j,r in enumerate(rpiv)}
  # Rows are shared object references from the fold's validation list.
  for i in pividx: q2[i]=qp[pivmap[id(ru[i])]]
  pd,_=base.bayes_update(qu,q1,q2)
  lodo_cost_detail[valdom]={'turn1_confusion_by_transition':{u:cm([r for r in ru if r['update']==u],'goal_t1',q1[[i for i,r in enumerate(ru) if r['update']==u]].argmax(1),GOALS) for u in UPDATES},'pivot_replacement_goal_confusion':cm(rpiv,'replacement_goal',qp.argmax(1),GOALS),'transition_confusion':cm(ru,'update',qu.argmax(1),UPDATES),'final_cost':base.metric(pd,ru)}
 # LODO per-transition cost across source validation domains.
 lodo_all=[]
 for fi,valdom in enumerate(source):
  z1i,_,rr=lodo_goal['t1'][fi]; zpi,_,rpiv=lodo_goal['pivot'][fi]; zui,_,ru=lodo_update[fi]
  q1=base.probs(z1i,T1); qp=base.probs(zpi,TP); qu=base.probs(zui,TU); q2=np.full((len(ru),len(GOALS)),.25); pm={id(r):j for j,r in enumerate(rpiv)}
  for i,r in enumerate(ru):
   if r['update']=='pivot': q2[i]=qp[pm[id(r)]]
  pd,_=base.bayes_update(qu,q1,q2); lodo_all.extend(zip(pd.tolist(),ru))
 lodo_cost_by_transition={}
 for u in UPDATES:
  sub=[(p,r) for p,r in lodo_all if r['update']==u]; lodo_cost_by_transition[u]=base.metric(np.array([p for p,r in sub]),[r for p,r in sub])
 target_cost_by_transition={u:base.metric(np.array([pred[i] for i,r in enumerate(te) if r['update']==u]),[r for r in te if r['update']==u]) for u in UPDATES}
 # Transition confusion for combined LODO and target; goal recall minima across all six validation/target groups.
 lodo_t1_floor_all=min(lodo_t1_floor,target_t1_floor); lodo_p_floor_all=min(lodo_p_floor,target_p_floor)
 pass_stats=dstat['bca_97_5_upper_one_sided']<0 and dsingle['bca_97_5_upper_one_sided']<0 and min(lodo_t1_floor,lodo_p_floor,target_t1_floor,target_p_floor)>0
 report={'status':'development_only_gate3b_clean_cell3_evaluation','clean_checkpoint':{'file':'V1_4_GATE3B_CLEAN_CELL3_CHECKPOINT.pt','sha256':checkpoint_sha,'trained_without_model_visible_identifiers':True},'dataset':{'file':DATA.name,'sha256':dh,'n_total':len(rows),'train_n':len(tr),'heldout_n':len(te),'source_domains':source,'target_domains':target},'fixed_controls':{'architecture':'shared frozen MiniLM backbone + LoRA rank 8 + separate masked Turn1/Pivot heads','loss':'per-example mean 3:1 by task prevalence; masked active rows only','optimizer':'AdamW lr=8e-4 weight_decay=0.01','final_epochs':8,'lodo_epochs':8,'batch_size':24,'temperatures_minimum':1.0,'temperatures':{'turn1':T1,'pivot':TP,'transition':TU},'cost_matrix':'wrong active action 5; abstain 1; correct 0'},'lodo':{'folds':fold_records,'per_domain_cost':lodo_cost_detail,'per_transition_cost':lodo_cost_by_transition,'min_goal_recall':{'turn1_across_3_lodo_folds':lodo_t1_floor,'pivot_across_3_lodo_folds':lodo_p_floor}},'heldout':{'per_domain':target_detail,'per_transition_cost':target_cost_by_transition,'min_goal_recall':{'turn1_across_2_target_domains':target_t1_floor,'pivot_across_2_target_domains':target_p_floor},'transition_confusion':cm(te,'update',pu.argmax(1),UPDATES)},'baselines':{'stateless_turn2_only':stat,'single_encoder_lora_concat':single},'cell3':{'metrics':c3,'paired_vs_stateless':dstat,'paired_vs_single_encoder':dsingle,'gate_vs_stateless':dstat['bca_97_5_upper_one_sided']<0 and c3['mean_5_to_1_cost']<stat['mean_5_to_1_cost'],'gate_vs_single_encoder':dsingle['bca_97_5_upper_one_sided']<0 and c3['mean_5_to_1_cost']<single['mean_5_to_1_cost'],'no_zero_recall_guard':min(lodo_t1_floor,lodo_p_floor,target_t1_floor,target_p_floor)>0,'gate3b_pass':pass_stats},'integrity':{'dataset_hash_verified':True,'heldout_target_domains_excluded_from_training_and_calibration':True,'sealed_holdout_accessed':False,'production_modified':False,'safety_policy_modified':False,'permissions_modified':False},'limitations':['Synthetic templated dataset generated from authored grammar families; not naturalistic dialogue.','Goal-cue lexicons are deliberately annotated and disjoint; this is a controlled transfer probe, not proof of broad semantic understanding.','No independent human annotation, human evaluation, or clinical validation.','Gate 3b pass is not clinical validation and does not itself authorize production use.'],'elapsed_seconds':time.time()-t0}
 out=ROOT/'V1_4_GATE3B_CLEAN_CELL3_REPORT.json'; out.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n'); print('REPORT_SHA256',hashlib.sha256(out.read_bytes()).hexdigest()); print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__': main()
