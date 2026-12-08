"""Factored multi-turn belief update PoC. Development-only; never reads sealed holdout."""
from __future__ import annotations
import json,hashlib,random,time,collections
from pathlib import Path
import numpy as np, torch
from torch import nn
import torch.nn.functional as F
from transformers import AutoModel,AutoTokenizer
from scipy.optimize import minimize_scalar
from scipy.stats import norm
ROOT=Path('/Users/aiden/Downloads/solaceo-v1.3-development/research/autonomy')
DATA=ROOT/'V1_4_GATE3_MULTITURN_DATASET.jsonl'
MODEL=Path('/Users/aiden/Downloads/solaceo-bedrock-prototype/research/autonomy/models/all-MiniLM-L6-v2')
SEED=20261207; DEVICE=torch.device('mps' if torch.backends.mps.is_available() else 'cpu')
BATCH=24; EPOCHS=8; RANK=8
GOALS=['reflect','plan','explain','clarify_scope']; UPDATES=['resolve','negate','pivot']; ACTIONS=GOALS+['abstain']
def seed(s=SEED):
 random.seed(s); np.random.seed(s); torch.manual_seed(s)
 if torch.backends.mps.is_available(): torch.mps.manual_seed(s)
def tok_batch(t,texts): return t(texts,padding=True,truncation=True,max_length=128,return_tensors='pt').to(DEVICE)
class LoRA(nn.Module):
 def __init__(self,base):
  super().__init__(); self.base=base
  for p in base.parameters(): p.requires_grad=False
  self.a=nn.Linear(base.in_features,RANK,bias=False); self.b=nn.Linear(RANK,base.out_features,bias=False)
  nn.init.kaiming_uniform_(self.a.weight,a=np.sqrt(5)); nn.init.zeros_(self.b.weight)
 def forward(self,x): return self.base(x)+self.b(self.a(x))*2
class Encoder(nn.Module):
 def __init__(self,n):
  super().__init__(); self.backbone=AutoModel.from_pretrained(str(MODEL),local_files_only=True)
  for p in self.backbone.parameters(): p.requires_grad=False
  for l in self.backbone.encoder.layer:
   l.attention.self.query=LoRA(l.attention.self.query); l.attention.self.value=LoRA(l.attention.self.value)
  self.head=nn.Linear(384,n)
 def forward(self,ids,mask):
  h=self.backbone(input_ids=ids,attention_mask=mask).last_hidden_state
  z=(h*mask.unsqueeze(-1)).sum(1)/mask.sum(1).clamp(min=1).unsqueeze(-1)
  return self.head(z)
def fit(rows,key,label,classes,tok,epochs=EPOCHS,seed_offset=0):
 seed(SEED+seed_offset); m=Encoder(len(classes)).to(DEVICE); lut={v:i for i,v in enumerate(classes)}
 opt=torch.optim.AdamW([p for p in m.parameters() if p.requires_grad],lr=8e-4,weight_decay=.01)
 for ep in range(epochs):
  order=np.random.permutation(len(rows)); losses=[]; m.train()
  for st in range(0,len(rows),BATCH):
   b=[rows[i] for i in order[st:st+BATCH]]; e=tok_batch(tok,[r[key] for r in b])
   y=torch.tensor([lut[r[label]] for r in b],device=DEVICE); z=m(e['input_ids'],e['attention_mask'])
   loss=F.cross_entropy(z,y); opt.zero_grad(); loss.backward()
   torch.nn.utils.clip_grad_norm_([p for p in m.parameters() if p.requires_grad],1.); opt.step(); losses.append(float(loss.detach().cpu()))
  print(f'{label} epoch {ep+1}/{epochs} loss={np.mean(losses):.4f}',flush=True)
 m.eval(); return m
def logits(m,rows,key,tok):
 out=[]
 with torch.no_grad():
  for st in range(0,len(rows),BATCH):
   b=rows[st:st+BATCH]; e=tok_batch(tok,[r[key] for r in b]); out.append(m(e['input_ids'],e['attention_mask']).cpu().numpy())
 return np.concatenate(out) if out else np.empty((0,m.head.out_features))
def temp(logits,y):
 def nll(lt):
  z=logits/np.exp(lt); z-=z.max(1,keepdims=True); return -np.log(np.exp(z)/np.exp(z).sum(1,keepdims=True))[np.arange(len(y)),y].mean()
 return max(1.0,float(np.exp(minimize_scalar(nll,bounds=(0,np.log(20)),method='bounded').x)))
def probs(z,t):
 z=z/t; z-=z.max(1,keepdims=True); e=np.exp(z); return e/e.sum(1,keepdims=True)
def bca(x,B=30000):
 x=np.asarray(x,float); n=len(x); rng=np.random.default_rng(SEED); boot=x[rng.integers(0,n,(B,n))].mean(1)
 prop=np.clip(np.mean(boot<x.mean()),1/(2*B),1-1/(2*B)); z0=norm.ppf(prop)
 j=np.array([np.delete(x,i).mean() for i in range(n)]); jm=j.mean(); den=6*(np.sum((jm-j)**2)**1.5); acc=np.sum((jm-j)**3)/den if den else 0
 z=norm.ppf(.975); q=norm.cdf(z0+(z0+z)/(1-acc*(z0+z)))
 return {'mean_difference':float(x.mean()),'bca_97_5_upper_one_sided':float(np.quantile(boot,q))}
def costs(pred,rows):
 return np.array([0 if ACTIONS[int(p)]==r['gold_action'] else (1 if ACTIONS[int(p)]=='abstain' else 5) for p,r in zip(pred,rows)],float)
def metric(pred,rows):
 c=costs(pred,rows); return {'n':len(rows),'mean_5_to_1_cost':float(c.mean()),'total_cost':int(c.sum()),'correct':int(sum(ACTIONS[int(p)]==r['gold_action'] for p,r in zip(pred,rows))),'action_counts':{a:int(sum(ACTIONS[int(p)]==a for p in pred)) for a in ACTIONS}}
def bayes_update(pu,p1,p2):
 # Unconditional goal mass is the resolve/pivot mixture. Normalize once to
 # obtain P(goal | goal-directed), then multiply by goal-directed mass once.
 pr=pu[:,UPDATES.index('resolve')]; pp=pu[:,UPDATES.index('pivot')]; pn=pu[:,UPDATES.index('negate')]
 mass=pr+pp
 gm=pr[:,None]*p1+pp[:,None]*p2
 conditional=gm/np.maximum(mass[:,None],1e-12)
 joint=conditional*mass[:,None]
 # Bayes risks: active wrong=5, correct=0; abstain costs 1 only when not negate.
 risk=np.column_stack([5*(1-joint),mass])
 pred=np.argmin(risk,axis=1)
 return pred,{'goal_directed_mass':mass,'goal_posterior':conditional,'joint_goal_mass':joint,'negate_mass':pn,'risks':risk}

class SharedGoalEncoder(nn.Module):
 def __init__(self, separate_heads):
  super().__init__(); self.backbone=AutoModel.from_pretrained(str(MODEL),local_files_only=True)
  for p in self.backbone.parameters(): p.requires_grad=False
  for l in self.backbone.encoder.layer:
   l.attention.self.query=LoRA(l.attention.self.query); l.attention.self.value=LoRA(l.attention.self.value)
  self.separate=separate_heads
  if separate_heads:
   self.head_t1=nn.Linear(384,len(GOALS)); self.head_pivot=nn.Linear(384,len(GOALS))
  else: self.head=nn.Linear(384,len(GOALS))
 def forward(self,ids,mask,task='t1'):
  h=self.backbone(input_ids=ids,attention_mask=mask).last_hidden_state
  z=(h*mask.unsqueeze(-1)).sum(1)/mask.sum(1).clamp(min=1).unsqueeze(-1)
  return (self.head_t1 if task=='t1' else self.head_pivot)(z) if self.separate else self.head(z)
def shared_fit(rows,separate,tok,epochs=EPOCHS,seed_offset=0):
 seed(SEED+seed_offset); m=SharedGoalEncoder(separate).to(DEVICE)
 examples=[(r,'t1',r['goal_t1']) for r in rows]+[(r,'pivot',r['gold_action']) for r in rows if r['update']=='pivot']
 opt=torch.optim.AdamW([q for q in m.parameters() if q.requires_grad],lr=8e-4,weight_decay=.01)
 for ep in range(epochs):
  order=np.random.permutation(len(examples)); losses=[]; m.train()
  for st in range(0,len(examples),BATCH):
   batch=[examples[i] for i in order[st:st+BATCH]]; enc=tok_batch(tok,[r['turn1' if key=='t1' else 'turn2'] for r,key,_ in batch])
   # A shared output head sees both tasks; separate variant routes to task-specific heads.
   ys=torch.tensor([GOALS.index(y) for _,_,y in batch],device=DEVICE)
   zs=[]
   if separate:
    for task in ('t1','pivot'):
     ix=[j for j,(_,t,_) in enumerate(batch) if t==task]
     if ix:
      subids=enc['input_ids'][ix]; submask=enc['attention_mask'][ix]
      z=m(subids,submask,task); zs.append((ix,z))
    logits=torch.zeros((len(batch),len(GOALS)),device=DEVICE)
    for ix,z in zs: logits[ix]=z
    loss=F.cross_entropy(logits,ys)
   else:
    logits=m(enc['input_ids'],enc['attention_mask']); loss=F.cross_entropy(logits,ys)
   opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_([q for q in m.parameters() if q.requires_grad],1.); opt.step(); losses.append(float(loss.detach().cpu()))
  print(f'shared_goal separate={separate} epoch {ep+1}/{epochs} loss={np.mean(losses):.4f}',flush=True)
 m.eval(); return m
def shared_logits(m,rows,key,tok,task):
 out=[]
 with torch.no_grad():
  for st in range(0,len(rows),BATCH):
   b=rows[st:st+BATCH]; e=tok_batch(tok,[r[key] for r in b]); out.append(m(e['input_ids'],e['attention_mask'],task).cpu().numpy())
 return np.concatenate(out) if out else np.empty((0,len(GOALS)))
def raw_temp(logits,y):
 def nll(lt):
  z=logits/np.exp(lt); z-=z.max(1,keepdims=True); return -np.log(np.exp(z)/np.exp(z).sum(1,keepdims=True))[np.arange(len(y)),y].mean()
 return float(np.exp(minimize_scalar(nll,bounds=(-5,np.log(20)),method='bounded').x))


class SharedGoalEncoder(nn.Module):
 def __init__(self,separate):
  super().__init__(); self.backbone=AutoModel.from_pretrained(str(MODEL),local_files_only=True)
  for p in self.backbone.parameters(): p.requires_grad=False
  for l in self.backbone.encoder.layer:
   l.attention.self.query=LoRA(l.attention.self.query); l.attention.self.value=LoRA(l.attention.self.value)
  self.separate=separate
  if separate:
   self.head_t1=nn.Linear(384,len(GOALS)); self.head_pivot=nn.Linear(384,len(GOALS))
  else: self.head=nn.Linear(384,len(GOALS))
 def encode(self,ids,mask):
  h=self.backbone(input_ids=ids,attention_mask=mask).last_hidden_state
  return (h*mask.unsqueeze(-1)).sum(1)/mask.sum(1).clamp(min=1).unsqueeze(-1)
 def forward(self,ids,mask,task=None):
  z=self.encode(ids,mask)
  if self.separate: return self.head_t1(z) if task=='t1' else self.head_pivot(z)
  return self.head(z)
def fit_shared(rows,separate,balance,tok,epochs=8,seed_offset=0):
 seed(SEED+seed_offset); m=SharedGoalEncoder(separate).to(DEVICE)
 examples=[(r,'t1',r['goal_t1']) for r in rows]+[(r,'pivot',r['gold_action']) for r in rows if r['update']=='pivot']
 opt=torch.optim.AdamW([q for q in m.parameters() if q.requires_grad],lr=8e-4,weight_decay=.01)
 for ep in range(epochs):
  order=np.random.permutation(len(examples)); losses=[]; m.train()
  for st in range(0,len(examples),BATCH):
   batch=[examples[i] for i in order[st:st+BATCH]]; texts=[r['turn1' if task=='t1' else 'turn2'] for r,task,_ in batch]
   enc=tok_batch(tok,texts); opt.zero_grad(); task_losses={}; task_counts={}
   if separate:
    for task in ('t1','pivot'):
     ix=[j for j,(_,t,_) in enumerate(batch) if t==task]
     if not ix: continue
     ids=enc['input_ids'][ix]; mask=enc['attention_mask'][ix]
     y=torch.tensor([GOALS.index(batch[j][2]) for j in ix],device=DEVICE)
     z=m(ids,mask,task); task_losses[task]=F.cross_entropy(z,y); task_counts[task]=len(ix)
   else:
    z=m(enc['input_ids'],enc['attention_mask'])
    for task in ('t1','pivot'):
     ix=[j for j,(_,t,_) in enumerate(batch) if t==task]
     if not ix: continue
     y=torch.tensor([GOALS.index(batch[j][2]) for j in ix],device=DEVICE)
     task_losses[task]=F.cross_entropy(z[ix],y); task_counts[task]=len(ix)
   if balance:
    loss=torch.stack(list(task_losses.values())).mean()
   else:
    total=sum(task_counts.values()); loss=sum(task_losses[t]*(task_counts[t]/total) for t in task_losses)
   loss.backward(); torch.nn.utils.clip_grad_norm_([q for q in m.parameters() if q.requires_grad],1.); opt.step(); losses.append(float(loss.detach().cpu()))
  print(f'shared separate={separate} balance={balance} epoch {ep+1}/{epochs} loss={np.mean(losses):.4f}',flush=True)
 m.eval(); return m
def shared_logits(m,rows,task,tok):
 out=[]; key='turn1' if task=='t1' else 'turn2'
 with torch.no_grad():
  for st in range(0,len(rows),BATCH):
   b=rows[st:st+BATCH]; e=tok_batch(tok,[r[key] for r in b]); out.append(m(e['input_ids'],e['attention_mask'],task).cpu().numpy())
 return np.concatenate(out) if out else np.empty((0,len(GOALS)))
def confusion(y,p):
 a=np.zeros((len(GOALS),len(GOALS)),dtype=int)
 for yy,pp in zip(y,p): a[int(yy),int(pp)]+=1
 return {'labels':GOALS,'rows_gold_columns_predicted':a.tolist(),'accuracy':float(np.trace(a)/a.sum()),'n':int(a.sum()),'per_class_recall':{g:float(a[i,i]/a[i].sum()) if a[i].sum() else None for i,g in enumerate(GOALS)}}
def raw_temperature(z,y):
 def nll(logt):
  q=z/np.exp(logt); q=q-q.max(1,keepdims=True); return -np.log(np.exp(q)/np.exp(q).sum(1,keepdims=True))[np.arange(len(y)),y].mean()
 return float(np.exp(minimize_scalar(nll,bounds=(-5,np.log(20)),method='bounded').x))
def evaluate_variant(name,separate,balance,tr,te,tok):
 lz={'t1':[],'pivot':[]}; ly={'t1':[],'pivot':[]}; fold=[]; lodo_y=[]; lodo_p=[]
 for fi,(fd,vd) in enumerate([('food','home'),('home','food')]):
  a=[r for r in tr if r['domain']==fd]; v=[r for r in tr if r['domain']==vd]; pv=[r for r in v if r['update']=='pivot']
  m=fit_shared(a,separate,balance,tok,epochs=4,seed_offset=1000+fi+(100 if separate else 0)+(10 if balance else 0))
  z1=shared_logits(m,v,'t1',tok); zp=shared_logits(m,pv,'pivot',tok)
  y1=np.array([GOALS.index(r['goal_t1']) for r in v]); yp=np.array([GOALS.index(r['gold_action']) for r in pv])
  lz['t1'].append(z1); ly['t1'].extend(y1.tolist()); lz['pivot'].append(zp); ly['pivot'].extend(yp.tolist())
  fold.append({'fit_domain':fd,'validation_domain':vd,'turn1_accuracy':float(np.mean(z1.argmax(1)==y1)),'pivot_accuracy':float(np.mean(zp.argmax(1)==yp))})
  lodo_y.extend(y1.tolist()); lodo_p.extend(z1.argmax(1).tolist()); lodo_y.extend(yp.tolist()); lodo_p.extend(zp.argmax(1).tolist())
 if separate:
  rawT={t:raw_temperature(np.concatenate(lz[t]),np.array(ly[t])) for t in ('t1','pivot')}; Ts={t:max(1.0,v) for t,v in rawT.items()}
 else:
  zz=np.concatenate([np.concatenate(lz['t1']),np.concatenate(lz['pivot'])]); yy=np.array(ly['t1']+ly['pivot']); rt=raw_temperature(zz,yy); rawT={'shared':rt}; Ts={'t1':max(1.,rt),'pivot':max(1.,rt)}
 lodo_conf=confusion(lodo_y,lodo_p)
 # Final full-source fit.
 final=fit_shared(tr,separate,balance,tok,epochs=8,seed_offset=1200+(100 if separate else 0)+(10 if balance else 0))
 z1=shared_logits(final,te,'t1',tok); pvt=[r for r in te if r['update']=='pivot']; zp=shared_logits(final,pvt,'pivot',tok)
 p1=probs(z1,Ts['t1']); pp=probs(zp,Ts['pivot'])
 # Recreate same fixed transition model separately in outer routine, passed in later.
 return {'model':final,'temperatures':{'raw_unclamped':rawT,'operational':Ts},'lodo':{'folds':fold,'combined_confusion':lodo_conf,
  'turn1':{'n':len(ly['t1']),'accuracy':float(np.mean(np.concatenate(lz['t1']).argmax(1)==np.array(ly['t1']))),'mean_gold_probability':float(np.mean(np.concatenate([probs(z,Ts['t1']) for z in lz['t1']])[np.arange(len(ly['t1'])),np.array(ly['t1'])]))},
  'pivot':{'n':len(ly['pivot']),'accuracy':float(np.mean(np.concatenate(lz['pivot']).argmax(1)==np.array(ly['pivot']))),'mean_gold_probability':float(np.mean(np.concatenate([probs(z,Ts['pivot']) for z in lz['pivot']])[np.arange(len(ly['pivot'])),np.array(ly['pivot'])]))}},
  'test_logits':{'t1':z1,'pivot':zp},'test_rows':te,'pivot_rows':pvt}

def main():
 seed(); start=time.time(); raw=DATA.read_bytes(); dh=hashlib.sha256(raw).hexdigest()
 rows=[json.loads(x) for x in raw.decode().splitlines() if x.strip()]
 assert (len(rows),sum(r['split']=='train' for r in rows),sum(r['split']=='test' for r in rows))==(576,288,48)
 assert dh=='36a190c9125fa84c0bac5cf95cd45ccd11aa4d7396612a0a444ea02f522630b9'
 tr=[r for r in rows if r['split']=='train']; te=[r for r in rows if r['split']=='test']; tok=AutoTokenizer.from_pretrained(str(MODEL),local_files_only=True)
 print('LOCKED_DATASET',dh,'train',len(tr),'test',len(te),'device',DEVICE,flush=True)
 # Fixed transition classifier, same 2-fold LODO, T>=1, same final 8-epoch fit.
 trans_z=[]; trans_y=[]
 for fi,(fd,vd) in enumerate([('food','home'),('home','food')]):
  a=[r for r in tr if r['domain']==fd]; v=[r for r in tr if r['domain']==vd]
  mt=fit(a,'turn2','update',UPDATES,tok,epochs=4,seed_offset=200+fi)
  trans_z.append(logits(mt,v,'turn2',tok)); trans_y.extend([UPDATES.index(r['update']) for r in v])
 Tu=max(1.,raw_temperature(np.concatenate(trans_z),np.array(trans_y)))
 mt=fit(tr,'turn2','update',UPDATES,tok,seed_offset=402); pu=probs(logits(mt,te,'turn2',tok),Tu)
 # Locked baselines: same rows and seed settings as previous run.
 stat=fit(tr,'turn2','gold_action',ACTIONS,tok,seed_offset=501); single=fit(tr,'concat','gold_action',ACTIONS,tok,seed_offset=502)
 ps=np.argmax(logits(stat,te,'turn2',tok),axis=1); pe=np.argmax(logits(single,te,'concat',tok),axis=1)
 baseline={'stateless_turn2_only':metric(ps,te),'single_encoder_lora_concat':metric(pe,te)}
 variants={}
 configs=[('cell1_shared_single_3to1',False,False),('cell2_shared_single_1to1',False,True),('cell3_shared_separate_3to1',True,False),('cell4_shared_separate_1to1',True,True)]
 for name,separate,balance in configs:
  v=evaluate_variant(name,separate,balance,tr,te,tok); pvt=v.pop('pivot_rows'); z=v.pop('test_logits'); v.pop('model')
  p1=probs(z['t1'],v['temperatures']['operational']['t1']); pp=probs(z['pivot'],v['temperatures']['operational']['pivot'])
  p2=np.full((len(te),len(GOALS)),.25); pidx=[i for i,r in enumerate(te) if r['update']=='pivot']
  for j,i in enumerate(pidx): p2[i]=pp[j]
  pred,_=bayes_update(pu,p1,p2)
  # Direct goal head diagnostics on Work target cells, not post-update actions.
  wi_res=[i for i,r in enumerate(te) if r['domain']=='work' and r['update']=='resolve']; wi_piv=[i for i,r in enumerate(te) if r['domain']=='work' and r['update']=='pivot']
  def cell_diag(ix,key,probs_):
   yy=np.array([GOALS.index(te[i][key]) for i in ix]); q=probs_[ix]
   return {'n':len(ix),'argmax_correct':int(np.sum(q.argmax(1)==yy)),'accuracy':float(np.mean(q.argmax(1)==yy)),'mean_gold_probability':float(q[np.arange(len(ix)),yy].mean()),'predicted_counts':{g:int(np.sum(q.argmax(1)==j)) for j,g in enumerate(GOALS)}}
  variants[name]={'task_balance': 'equal_task_mean' if balance else 'per_example_mean_3_to_1','head_structure':'separate_masked_heads' if separate else 'single_shared_head',
   'lodo':v['lodo'],'temperatures':v['temperatures'],'heldout_work':{'resolve_turn1_goal':cell_diag(wi_res,'goal_t1',p1),'pivot_turn2_goal':cell_diag(wi_piv,'gold_action',p2)},
   'metrics':metric(pred,te),'paired_vs_stateless':bca(costs(pred,te)-costs(ps,te)),'paired_vs_single_encoder':bca(costs(pred,te)-costs(pe,te)),
   'gate_vs_stateless':bool(metric(pred,te)['mean_5_to_1_cost']<baseline['stateless_turn2_only']['mean_5_to_1_cost'] and bca(costs(pred,te)-costs(ps,te))['bca_97_5_upper_one_sided']<0),
   'gate_vs_single_encoder':bool(metric(pred,te)['mean_5_to_1_cost']<baseline['single_encoder_lora_concat']['mean_5_to_1_cost'] and bca(costs(pred,te)-costs(pe,te))['bca_97_5_upper_one_sided']<0)}
 # Dataset balance audit and repetition count for Work Explain Pivot strings.
 piv=collections.Counter((r['domain'],r['goal_t1'],r['gold_action']) for r in tr if r['update']=='pivot')
 workp=[r['turn2'] for r in te if r['domain']=='work' and r['goal_t1']=='explain' and r['update']=='pivot']
 report={'status':'development_only_gate3_2x2_task_balance_ablation','dataset':{'n_total':len(rows),'train_n':len(tr),'test_n':len(te),'excluded_n':sum(r['split']=='excluded' for r in rows),'sha256':dh,'expected_sha256':'36a190c9125fa84c0bac5cf95cd45ccd11aa4d7396612a0a444ea02f522630b9','source_domains':['food','home'],'target_domains':['travel','work'],'read_only':True},
  'fixed_controls':{'lora_rank':RANK,'optimizer':'AdamW lr=8e-4 weight_decay=0.01','epochs_final':8,'epochs_lodo':4,'batch_size':BATCH,'transition_classifier_temperature':Tu,'transition_classifier_unchanged':True,'operational_temperature_minimum':1.0,'bayes_cost_rule':'5:1 unchanged'},
  'training_balance':{'turn1_examples':sum(r['update']!='pivot' for r in tr),'pivot_examples':sum(r['update']=='pivot' for r in tr),'pivot_target_counts':{'|'.join(k):v for k,v in sorted(piv.items())},'target_balance':'12 per Domain × Turn-1 Goal × Pivot Replacement Goal cell'},
  'template_repetition':{'work_explain_pivot_n':len(workp),'unique_turn2_strings':len(set(workp)),'turn2_string_counts':dict(collections.Counter(workp)),'caveat':'three Turn-2 constructions repeated four times each; synthetic benchmark only'},
  'baselines':baseline,'variants':variants,'integrity':{'dataset_hash_verified':True,'heldout_cells_excluded_from_training':True,'sealed_holdout_accessed':False,'production_modified':False,'safety_policy_modified':False,'permissions_modified':False},
  'limitations':['Synthetic templated benchmark; not natural multi-turn dialogue.','Only two source domains for LODO and four held-out cells.','Work Explain Pivot repeats three Turn-2 constructions four times each.','No independent human evaluation or clinical validation.','Even a Gate 3 pass would be diagnostic only and would require a higher-diversity multi-turn verification split before Gate 4.'],'elapsed_seconds':time.time()-start}
 out=ROOT/'V1_4_GATE3_2X2_TASK_BALANCE_ABLATION_REPORT.json'; out.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n'); print('REPORT_SHA256',hashlib.sha256(out.read_bytes()).hexdigest(),flush=True); print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__': main()
