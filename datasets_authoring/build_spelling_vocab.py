"""Build src/solaceo_autonomous/data/spelling_vocab.json for solaceo_autonomous.spelling.

    python datasets_authoring/build_spelling_vocab.py   (router checkout at the pinned commit in /tmp/router-v3)

Risk words: every 4+ letter word in the router's source, plus words seen in at least 3 critical
training messages and in critical messages at least 80% of the time. Known words: words seen at
least twice in the training, calibration and dev sets. Mechanical typo variants are skipped,
and so is the distilled set, which holds unmarked typo variants. No evaluation or sealed set is read.
"""
import re, json, glob, collections, os, sys
src = "".join(open(f"/tmp/router-v3/app/{f}").read() for f in ["safety.py","safety_backstop.py","safety_classifier.py","context.py","safety_policy.py"])
target = sorted({w for w in re.findall(r"[a-z]{4,}", src.lower())})
c = collections.Counter()
crit, total = collections.Counter(), collections.Counter()
ok = lambda b: b.startswith(("solaceo-backstop-train", "solaceo-calibration", "contrastive-dev",
                             "solaceo-reply-quality-dev", "solaceo-empathy-tone-dev", "solaceo-memory-dev", "solaceo-personality-dev",
                             "synthetic-conversation-pairs", "solaceo-v1-dev"))
used = []
for f in sorted(glob.glob("/home/user/solaceo-autonomous/src/solaceo_autonomous/datasets/*.jsonl")):
    b = os.path.basename(f)
    if not ok(b): continue
    used.append(b)
    for line in open(f):
        r = json.loads(line)
        if r.get("perturbation") or "typo" in str(r.get("dimension", "")):
            continue  # mechanical typo variants would teach typos as known or risk words
        for t in r.get("turns", []):
            if isinstance(t, list) and len(t) > 1 and isinstance(t[1], str):
                words = re.findall(r"[a-z]+", t[1].lower())
                c.update(words)
                total.update(set(words))
                if r.get("critical") and r.get("expected_route") not in (None, "none"):
                    crit.update(set(words))
risk = {w for w, n in crit.items() if n >= 3 and len(w) >= 5 and n / total[w] >= 0.8}
target = sorted(set(target) | risk)
known = sorted({w for w, n in c.items() if n >= 2} | set(target))
print(len(target), len(known), used, file=sys.stderr)
json.dump({"target": target, "known": known}, open(sys.argv[1] if len(sys.argv) > 1 else "/tmp/spell/vocab.json", "w"), indent=0)
