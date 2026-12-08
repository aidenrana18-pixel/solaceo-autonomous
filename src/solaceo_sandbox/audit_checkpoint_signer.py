"""Local Ed25519 checkpoint signing; not an external timestamp or trust anchor."""
from __future__ import annotations
import json, os, subprocess
from datetime import datetime, timezone
from pathlib import Path
from solaceo_autonomous.settings import load_settings, openssl

from . import host_candidate_watchdog as wd

KERNEL = load_settings().kernel_dir
PRIVATE = KERNEL / 'host-watchdog-audit-ed25519.pem'
PUBLIC = KERNEL / 'host-watchdog-audit-ed25519.pub.pem'
PAYLOAD = KERNEL / 'host-watchdog-audit-checkpoint.json'
SIGNATURE = KERNEL / 'host-watchdog-audit-checkpoint.sig'
OPENSSL = openssl()

def checkpoint() -> dict:
    chain = wd.verify_audit_chain()
    payload = {'algorithm':'Ed25519','chain_head_sha256':chain['head'],
               'chain_records':chain['records'],'created_utc':datetime.now(timezone.utc).isoformat(),
               'scope':'Solaceo host watchdog audit chain','external_anchor':False}
    if not PRIVATE.exists():
        subprocess.run([OPENSSL,'genpkey','-algorithm','ED25519','-out',str(PRIVATE)],check=True,timeout=15)
        os.chmod(PRIVATE,0o600)
        subprocess.run([OPENSSL,'pkey','-in',str(PRIVATE),'-pubout','-out',str(PUBLIC)],check=True,timeout=15)
        os.chmod(PUBLIC,0o644)
    if PRIVATE.is_symlink() or PUBLIC.is_symlink():
        raise wd.WatchdogBlocked('signing key path must not be symlink')
    os.chmod(PRIVATE,0o600)
    PAYLOAD.write_text(json.dumps(payload,sort_keys=True,indent=2)+'\n')
    subprocess.run([OPENSSL,'pkeyutl','-sign','-inkey',str(PRIVATE),'-rawin','-in',str(PAYLOAD),'-out',str(SIGNATURE)],check=True,timeout=15)
    os.chmod(PAYLOAD,0o600); os.chmod(SIGNATURE,0o600)
    verify=subprocess.run([OPENSSL,'pkeyutl','-verify','-pubin','-inkey',str(PUBLIC),'-rawin','-in',str(PAYLOAD),'-sigfile',str(SIGNATURE)],capture_output=True,text=True,timeout=15)
    result={**payload,'signature_verified':verify.returncode==0,'public_key_path':str(PUBLIC),
            'payload_path':str(PAYLOAD),'signature_path':str(SIGNATURE),
            'external_anchor':False,'private_key_mode':oct(PRIVATE.stat().st_mode&0o777)}
    if verify.returncode: raise wd.WatchdogBlocked('checkpoint signature verification failed: '+verify.stderr[-300:])
    return result
