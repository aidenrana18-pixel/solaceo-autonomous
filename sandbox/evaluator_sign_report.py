#!/usr/bin/env python3
"""UID 503 recomputation and signing handoff. Emits experiment_result only."""
import hashlib, importlib.util, json, os, stat, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path("/Users/Shared/solaceo-exchange")
KEY=Path("/Users/Solaceo-evaluator/.solaceo-evaluator/keys/evaluator_ed25519.pem")
PUB=ROOT/"feed/evaluator_ed25519.pub.pem"
EVAL=ROOT/"bin/immutable_evaluator.py"
EVAL_SHA="df0fabe3b4273fbac9bb5f192fb41452ca502dd19c52362af2d8ba80128d6734"
PUB_SHA="a488e0ad1bf25fbab1cc6cb8f78466afb0b1efabf15d27e233a12ff3630763f0"
PINNED_DATASET_ID="contrastive-dev-v3"
PINNED_DATASET_SHA="64a4057ba529434284b978df4ae80ed374c01625d7d67cc497082a5734a87697"
PINNED_SPLIT_SHA="4e38f796c5f1751f6e47c84289efdd3a684412e2042a2206db296632e68bae53"
FULL_DATASET=ROOT/"inputs/contrastive-dev-v3.jsonl"
SPLIT_ADAPTER=ROOT/"bin/prediction_split_adapter.py"
LABELS=("action_planning","clarify","grounded_explanation","reflective_listening")
OPENSSL="/opt/homebrew/bin/openssl" if Path("/opt/homebrew/bin/openssl").exists() else "/usr/bin/openssl"
def fail(s): raise SystemExit("REJECTED: "+s)
def read(p,limit):
 p=Path(p)
 if p.is_symlink() or not p.is_file(): fail("unsafe file "+p.name)
 fd=os.open(p,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0))
 try:
  st=os.fstat(fd)
  if not stat.S_ISREG(st.st_mode) or st.st_size>limit: fail("invalid/oversized "+p.name)
  b=os.read(fd,limit+1)
  if len(b)>limit: fail("oversized "+p.name)
  return b,st
 finally: os.close(fd)
def digest(b): return hashlib.sha256(b).hexdigest()
def main():
 if os.getuid()!=503: fail("must run as UID 503")
 _,ks=read(KEY,16384)
 if ks.st_uid!=503 or stat.S_IMODE(ks.st_mode)!=0o600: fail("private key must be UID 503 mode 0600")
 eb,_=read(EVAL,1048576)
 if digest(eb)!=EVAL_SHA: fail("evaluator digest mismatch")
 pb,_=read(PUB,16384)
 with tempfile.NamedTemporaryFile() as f:
  f.write(pb); f.flush()
  der=subprocess.run([OPENSSL,"pkey","-pubin","-in",f.name,"-outform","DER"],capture_output=True)
 if der.returncode or digest(der.stdout)!=PUB_SHA: fail("public key fingerprint mismatch")
 if len(sys.argv)!=4: fail("usage: evaluator_sign_report.py REPORT.json DATASET.jsonl PREDICTIONS.json")
 rb,_=read(sys.argv[1],262144); db,_=read(sys.argv[2],4194304); xb,_=read(sys.argv[3],1048576)
 def pairs(items):
  o={}
  for k,v in items:
   if k in o: fail("duplicate JSON key")
   o[k]=v
  return o
 report=json.loads(rb.decode(),object_pairs_hook=pairs)
 required={"experiment_id","dataset_id","dataset_sha256","prediction_sha256","evaluator_sha256"}
 if not isinstance(report,dict) or set(report)!=required: fail("report schema mismatch")
 if any(not isinstance(report[k],str) or not report[k] for k in ("experiment_id","dataset_id")): fail("invalid identifiers")
 if report["dataset_id"]!=PINNED_DATASET_ID: fail("dataset is not the pinned synthetic development dataset")
 if report["dataset_sha256"]!=digest(db) or report["prediction_sha256"]!=digest(xb) or report["evaluator_sha256"]!=EVAL_SHA: fail("provenance digest mismatch")
 full_dataset,_=read(FULL_DATASET,4194304)
 if digest(full_dataset)!=PINNED_DATASET_SHA: fail("pinned full dataset digest mismatch")
 split_bytes,_=read(SPLIT_ADAPTER,262144)
 if digest(split_bytes)!=PINNED_SPLIT_SHA: fail("pinned split adapter digest mismatch")
 split_spec=importlib.util.spec_from_file_location("pinned_split_adapter",SPLIT_ADAPTER); split_mod=importlib.util.module_from_spec(split_spec); split_spec.loader.exec_module(split_mod)
 expected_eval=split_mod.build_group_holdout(full_dataset,LABELS)["evaluator_dataset_bytes"]
 if expected_eval!=db: fail("evaluation rows do not match deterministic pinned group holdout")
 spec=importlib.util.spec_from_file_location("pinned_evaluator",EVAL); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
 scored=mod.evaluate_predictions(db,xb,LABELS)
 scored_bytes=json.dumps(scored,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
 envelope={"record_id":"eval-"+report["experiment_id"],"experiment_id":report["experiment_id"],"dataset_id":report["dataset_id"],"evidence_state":"experiment_result","summary":"UID 503 independently recomputed prediction metrics. Not a promotion or quality-gate decision.","artifact_sha256":digest(xb),"evaluation_sha256":digest(scored_bytes),"verifier_id":"solaceo-immutable-kernel-ed25519-v1","promotion_status":"not_promoted","evaluator_sha256":EVAL_SHA,"dataset_sha256":digest(db),"metrics":scored["metrics"]}
 canonical=json.dumps(envelope,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
 out=ROOT/"feed/pending-evaluations"; out.mkdir(mode=0o750,exist_ok=True); rp=out/(report["experiment_id"]+".evaluator.json"); sp=out/(report["experiment_id"]+".evaluator.sig")
 if rp.exists() or rp.is_symlink() or sp.exists() or sp.is_symlink(): fail("replay/overwrite refused")
 with tempfile.NamedTemporaryFile() as src, tempfile.NamedTemporaryFile() as sig:
  src.write(canonical); src.flush()
  res=subprocess.run([OPENSSL,"pkeyutl","-sign","-inkey",str(KEY),"-rawin","-in",src.name,"-out",sig.name],capture_output=True)
  if res.returncode: fail("signing failed")
  sig.seek(0); signature=sig.read()
 if len(signature)!=64: fail("invalid signature size")
 for p,b in ((rp,canonical),(sp,signature)):
  fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640)
  try: os.write(fd,b); os.fsync(fd)
  finally: os.close(fd)
 print(json.dumps({"status":"SIGNED_EXPERIMENT_RESULT_NOT_PROMOTED","record":str(rp),"signature":str(sp),"metrics":scored["metrics"]},sort_keys=True))
if __name__=="__main__": main()
