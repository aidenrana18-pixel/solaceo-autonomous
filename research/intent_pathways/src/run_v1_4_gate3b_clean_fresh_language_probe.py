from __future__ import annotations
import json, re, hashlib, importlib.util, collections, time
from pathlib import Path
import numpy as np, torch
from transformers import AutoTokenizer
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'V1_4_GATE3B_CLEAN_MULTITURN_DATASET.jsonl'
CKPT=ROOT/'V1_4_GATE3B_CLEAN_CELL3_CHECKPOINT.pt'
OUT=ROOT/'V1_4_GATE3B_CLEAN_FRESH_LANGUAGE_PROBE_REPORT.json'
EXPECTED_DATA='01f26378dce8053ec4e46ed37316df6e1609a1593cda28ec169b9312540aea0f'
EXPECTED_CKPT='b0ea3ce14c4b70e723fc71926bd9981c21ad64cd0a031efeb314f9a8264d5b46'
spec=importlib.util.spec_from_file_location('cell3base',ROOT/'run_v1_4_gate3_2x2_task_balance_ablation.py')
b=importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
GOALS=list(b.GOALS); DEVICE=b.DEVICE; MODEL=str(b.MODEL); BATCH=b.BATCH
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def strip_ids(s):
 s=re.sub(r'\s*Please treat this as case [^.]+\.', '', s)
 s=re.sub(r'\s*Record reference [^.]+\.', '', s)
 return s.strip()
def pool(h,mask): return (h*mask.unsqueeze(-1)).sum(1)/mask.sum(1).clamp(min=1).unsqueeze(-1)
def run(model,tok,texts):
 out=[]; model.eval()
 with torch.no_grad():
  for st in range(0,len(texts),BATCH):
   e=b.tok_batch(tok,texts[st:st+BATCH])
   z=model.encode(e['input_ids'],e['attention_mask'])
   out.append(z.detach().cpu().numpy())
 return np.concatenate(out)
def cm(rows,logits):
 mat={g:{p:0 for p in GOALS} for g in GOALS}
 for r,l in zip(rows,logits): mat[r['gold_goal']][GOALS[int(np.argmax(l))]]+=1
 return mat
def summarize(rows,logits):
 pred=np.argmax(logits,axis=1); gold=[r['gold_goal'] for r in rows]
 recalls={g:(sum(1 for i,r in enumerate(rows) if r['gold_goal']==g and GOALS[int(pred[i])]==g)/sum(1 for r in rows if r['gold_goal']==g) if any(r['gold_goal']==g for r in rows) else None) for g in GOALS}
 return {'n':len(rows),'accuracy':float(np.mean([GOALS[int(x)]==y for x,y in zip(pred,gold)])),'per_goal_recall':recalls,'confusion_matrix_gold_rows_predicted_columns':cm(rows,logits),'predicted_counts':{g:int(np.sum(pred==i)) for i,g in enumerate(GOALS)}}
# Independently authored, non-templated language. No strings copied from benchmark cue bank.
NATURAL={
 'turn1':{
  'travel':{
   'reflect':[
    "I'm torn between taking the overnight train and paying more to fly. Help me sort through what matters most in that choice.",
    "I keep second-guessing whether this trip is worth the disruption. Can we talk through the pros and cons?",
    "Part of me wants to travel alone and part of me is uneasy about it. I'd like help making sense of that hesitation.",
    "I'm not sure why the idea of changing hotels halfway through the holiday bothers me so much. Help me unpack it.",
    "I have mixed feelings about visiting both cities on such a short break. Can you help me think it over?"
   ],
   'plan':[
    "I have four days in Kyoto and want a sensible route that leaves room for wandering. Can you map out the days?",
    "My connection lands late and I leave early the next morning. Help me organise the transfer and overnight stay.",
    "I'd like to visit the coast and the old town without spending the whole holiday in transit. Put together a workable schedule.",
    "We arrive in two different airports and need to meet before heading north. Help coordinate the journey.",
    "I have a week off and a modest budget. Build an itinerary that balances museums, food and downtime."
   ],
   'explain':[
    "The airline says my ticket is partly flexible, but I can't tell what changes I'm actually allowed to make. Walk me through it.",
    "I'm confused by the difference between a codeshare and a normal connecting flight. How does that arrangement work?",
    "The rail website shows peak and off-peak restrictions. Can you make clear how those affect this ticket?",
    "I don't understand why the hotel has placed a temporary hold on my card as well as charging the deposit. What's happening?",
    "The ferry operator lists two kinds of vehicle fare. Talk me through what distinguishes them."
   ],
   'clarify_scope':[
    "Before I pay, I need to know whether the quoted fare includes the airport shuttle and checked luggage.",
    "Does this travel insurance cover a missed connection, or only a cancellation before departure?",
    "Which parts of the national park are accessible with this day pass, and are the guided areas included?",
    "I need to pin down whether the rental price covers a second driver and the cross-border fee.",
    "Is breakfast part of this room rate, and does the offer apply to all five nights?"
   ]
  },
  'work':{
   'reflect':[
    "I'm unsure whether to raise the tension with my teammate now or give things a little time. Help me weigh that up.",
    "I left the meeting feeling unsettled, but I can't quite identify why. Can we work through what happened?",
    "I'm debating whether this role still fits what I want from my career. I'd value a sounding board.",
    "I feel pulled between protecting the team's focus and agreeing to another urgent request. Help me examine that conflict.",
    "I'm not convinced my reaction to the feedback was fair. Help me look at it from a few angles."
   ],
   'plan':[
    "We have three weeks before the release and several teams are blocked. Help me lay out a realistic sequence of work.",
    "I need to onboard two new analysts without overwhelming the team. Can you organise a first-month schedule?",
    "Turn these quarterly priorities into milestones with owners and sensible checkpoints.",
    "Our workshop has people joining remotely and in person. Help structure the session so decisions get made.",
    "I have six deliverables due across the month. Build a timeline that accounts for dependencies."
   ],
   'explain':[
    "The approval chain keeps sending this request back to me. Can you walk me through how the sign-off process is supposed to work?",
    "I don't follow how the new leave balance is calculated when someone changes to part-time hours. Talk me through the rules.",
    "The dashboard shows recognised revenue and billed revenue separately. What's the distinction?",
    "I'm unclear why the incident was marked contained while the follow-up actions remain open. Help me understand the status.",
    "Can you unpack how the escalation path works when the service owner is unavailable?"
   ],
   'clarify_scope':[
    "For this engagement, are we responsible for the data migration as well as configuring the new system?",
    "I need to establish which teams are included in the review and which are outside its remit.",
    "Does the quoted support package include weekend incidents, or is it limited to business hours?",
    "Before we commit, what exactly counts as an accepted deliverable for this phase?",
    "Are contractor expenses covered by this budget, or does it apply only to employee costs?"
   ]
  }
 },
 'pivot':{
  'travel':{
   'reflect':[
    "Actually, forget the itinerary for a moment. I'm anxious about travelling by myself and want to work out what's behind that.",
    "Let's leave the hotel search. I'm conflicted about whether to take this trip at all, and need to talk it through.",
    "Change of direction: I'm still weighing the train against the flight. Help me examine the trade-offs rather than booking anything.",
    "Never mind the sightseeing list. I have doubts about travelling with this group and want to sort out my feelings.",
    "Put the route aside. I'm struggling to decide whether extending the trip is really what I want."
   ],
   'plan':[
    "Actually, skip the museum suggestions and arrange a day-by-day route that gets us from Porto to Lisbon with a stop on the way.",
    "Forget comparing fares. Help me coordinate the airport pickup, hotel check-in and morning departure.",
    "Let's switch tasks: organise the three days around the conference, including travel between the venues.",
    "No need to research destinations now. Put together a practical schedule for the family trip, including rest breaks.",
    "Set aside the packing advice and work out the sequence for our island-hopping days."
   ],
   'explain':[
    "Actually, leave the booking options. I need someone to walk me through why the carrier can change the departure airport.",
    "Skip the itinerary. What does the excess on this rental agreement mean in practice?",
    "Let's deal with something else: I can't make sense of the visa's multiple-entry condition. Talk me through it.",
    "Never mind the hotel shortlist. How does the rail operator decide when a seat reservation is compulsory?",
    "Put the route aside and help me understand what happens when a flight is protected by a separate ticket."
   ],
   'clarify_scope':[
    "Actually, before we compare hotels, establish whether the conference rate includes the extra night and breakfast.",
    "Forget the sightseeing list. Which islands are covered by this ferry ticket, and where does it stop being valid?",
    "Let's change focus. I need to know whether the insurance applies to equipment I hire after arriving.",
    "Set aside the flight search and pin down whether this fare permits a cabin bag as well as a personal item.",
    "Rather than choosing a tour, tell me which transfers and entrance fees are included in the advertised price."
   ]
  },
  'work':{
   'reflect':[
    "Actually, put the project timeline aside. I'm uneasy about how I handled the disagreement with my manager and want to think it through.",
    "Let's not draft the announcement yet. I'm torn about whether to challenge the decision, and need to examine the options.",
    "Change of subject: I'm feeling stretched by the extra responsibilities and want to understand what is bothering me.",
    "Forget the meeting agenda. I'm questioning whether I should stay on this project, and would like to talk it over.",
    "Set the performance targets aside. I have mixed feelings about the promotion and want to explore them."
   ],
   'plan':[
    "Actually, stop analysing the risks and map the handover into stages, with dates and accountable owners.",
    "Let's switch from the status update to arranging the next two sprints around the outstanding dependencies.",
    "Forget the draft email. Put together a sequence for recruiting, interviewing and onboarding the replacement.",
    "The strategy discussion can wait. Organise the actions needed to get the pilot ready for its review.",
    "Instead of reviewing last month's results, schedule the work needed to deliver the next reporting cycle."
   ],
   'explain':[
    "Actually, leave the staffing discussion. Walk me through how the revised bonus calculation reaches that figure.",
    "Let's move away from the roadmap. Why does this control require a second approver, and how is it meant to operate?",
    "Forget the presentation. I need to understand what happens after a supplier fails the compliance check.",
    "Set the resourcing question aside. Talk me through how the system decides which requests enter the escalation queue.",
    "Rather than planning the workshop, help me make sense of the difference between a risk owner and an action owner."
   ],
   'clarify_scope':[
    "Actually, before we assign people, specify whether this phase includes testing the integrations or just the core application.",
    "Let's leave the staffing discussion. Which business units fall within the audit, and which are excluded?",
    "Forget the slide deck. I need a precise boundary for what the support team is expected to handle after launch.",
    "Rather than estimate the budget, establish whether vendor travel costs sit inside this project's allocation.",
    "Pause the release schedule and pin down which defects qualify as launch blockers under the agreed criteria."
   ]
  }
 }
}
def main():
 t0=time.time()
 assert sha(DATA)==EXPECTED_DATA and sha(CKPT)==EXPECTED_CKPT
 rows=[json.loads(x) for x in DATA.read_text().splitlines() if x.strip()]
 held=[r for r in rows if r['split']=='test' and r['update']=='pivot' and r['replacement_goal'] in GOALS]
 assert len(held)==96
 # Construct natural examples in memory only; no model-visible identifiers or goal strings.
 natural=[]
 for task in ('turn1','pivot'):
  for domain,goals in NATURAL[task].items():
   for goal,utterances in goals.items():
    assert len(utterances)==5
    for j,text in enumerate(utterances):
     assert not re.search(r'\bcase\s+|\brecord\s+reference\b',text,re.I)
     toks=set(re.findall(r'[a-z_]+',text.lower()))
     assert not toks.intersection({'reflect','plan','explain','clarify_scope','negate','resolve','pivot'}),(task,domain,goal,text,toks)
     natural.append({'task':task,'domain':domain,'gold_goal':goal,'id':f'natural-{task}-{domain}-{goal}-{j+1}','text':text})
 # Existing benchmark synthetic noun-slot pivot wrappers, from untouched target split.
 synthetic=[]
 for r in held:
  clean=strip_ids(r['turn2']); cue=r['goal_cue']['turn2']
  assert cue and cue in clean
  pre,sep,post=clean.partition(cue); assert sep
  for ph in ('the matter','this item'):
   synthetic.append({'task':'pivot','domain':r['domain'],'gold_goal':r['replacement_goal'],'id':r['id']+'-'+ph.replace(' ','_'),'text':pre+ph+post,'placeholder':ph})
 payload=torch.load(CKPT,map_location='cpu',weights_only=False)
 model=b.SharedGoalEncoder(True).to(DEVICE); model.load_state_dict(payload['state_dict'],strict=True); model.eval()
 tok=AutoTokenizer.from_pretrained(MODEL,local_files_only=True)
 # score pivot head for Turn-2, Turn1 head for initial requests
 natural_groups={}
 for task in ('turn1','pivot'):
  subset=[r for r in natural if r['task']==task]
  z=run(model,tok,[r['text'] for r in subset])
  head=model.head_t1 if task=='turn1' else model.head_pivot
  with torch.no_grad(): logits=head(torch.as_tensor(z,device=DEVICE,dtype=torch.float32)).detach().cpu().numpy()
  for domain in ('travel','work'):
   rr=[r for r in subset if r['domain']==domain]; ix=[i for i,r in enumerate(subset) if r['domain']==domain]
   natural_groups[f'{task}_{domain}']=summarize(rr,logits[ix])
 # Score the same synthetic benchmark target Pivot examples with Pivot head.
 zs=run(model,tok,[r['text'] for r in synthetic])
 with torch.no_grad(): slog=model.head_pivot(torch.as_tensor(zs,device=DEVICE,dtype=torch.float32)).detach().cpu().numpy()
 synth_groups={}
 for ph in ('the matter','this item'):
  for domain in ('travel','work'):
   rr=[r for r in synthetic if r['placeholder']==ph and r['domain']==domain]
   ix=[i for i,r in enumerate(synthetic) if r['placeholder']==ph and r['domain']==domain]
   synth_groups[f'{domain}_{ph}']=summarize(rr,slog[ix])
 # Aggregate natural pivot by domain and overall
 natpivot=[r for r in natural if r['task']=='pivot']; ix=[i for i,r in enumerate(natural) if r['task']=='pivot']
 with torch.no_grad():
  zn=run(model,tok,[r['text'] for r in natpivot])
  nlog=model.head_pivot(torch.as_tensor(zn,device=DEVICE,dtype=torch.float32)).detach().cpu().numpy()
 report={'status':'read_only_clean_checkpoint_fresh_language_probe','inputs':{'dataset_sha256':sha(DATA),'checkpoint_sha256':sha(CKPT),'checkpoint_file':CKPT.name,'dataset_file':DATA.name},'design':{'natural_examples_per_goal_per_domain_per_task':5,'natural_turn1_n':40,'natural_direct_pivot_n':40,'synthetic_noun_slot_pivot_n':192,'synthetic_source':'existing 96 target-domain Pivot rows from locked Gate3b test split, each scored with both neutral noun substitutions','fresh_language_authored_independently':True,'natural_texts_non_templated':True,'model_visible_identifiers_or_label_tokens':0,'no_training_or_parameter_updates':True},'natural_language_results':{k:v for k,v in natural_groups.items()},'natural_pivot_overall':summarize(natpivot,nlog),'synthetic_noun_slot_pivot_results':synth_groups,'methodology':['Turn-1 natural utterances were scored only with the frozen Turn-1 goal head.','Natural direct Turn-2 pivots were scored only with the frozen Pivot goal head.','Synthetic noun-slot pivots use the existing benchmark target split and are reported separately for each placeholder.','These are raw four-goal argmax diagnostics; the transition classifier, abstention threshold and calibrated final action policy were not modified or used.','Natural-language set is independently authored but small and not human-adjudicated; results are exploratory and not a Gate 3b or Gate 4 evaluation.','No sealed holdout was accessed.'],'integrity':{'clean_dataset_hash_verified':True,'clean_checkpoint_hash_verified':True,'training_performed':False,'parameters_modified':False,'calibration_performed':False,'thresholds_changed':False,'dataset_modified':False,'sealed_holdout_accessed':False,'production_modified':False,'safety_policy_modified':False,'permissions_modified':False,'gate4_opened':False},'elapsed_seconds':time.time()-t0}
 OUT.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
 print('REPORT',OUT); print('REPORT_SHA256',sha(OUT)); print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__': main()
