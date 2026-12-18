from decimal import Decimal
from pathlib import Path
from hashlib import sha256
import json

root = Path("/private/tmp/solaceo-sympy-numeric/study")
d = json.loads((root / "results.json").read_bytes())
m = json.loads((root / "blind.json").read_bytes())
valid = [x for x in d["tasks"] if x["controls_valid"]]
triggered = [x for x in valid if x["triggered"]]
arms = ("blind", "feedback")
print("selected", d["selected"], "scored", d["scored"], "preflight", d["preflight_excluded"],
      "control failures", [x["id"] for x in d["tasks"] if not x["controls_valid"]])
print("paired", d["paired"], "triggered", d["triggered_paired"])
print("shared", d["shared_resolved"], "shared_usd", d["shared_usd"])
print("all retried", sum(x["triggered"] for x in d["tasks"]), "scored retried", len(triggered))
print("recovery calls", sum(t["recovery_called"] for t in d["tasks"]),
      "successful", sum(t["recovery_produced_patch"] for t in d["tasks"]),
      "recovered official successes", sum(t["recovery_produced_patch"] and t["outcomes"]["shared"]["resolved"] for t in valid))
print("norm", sum(t["normalization_applied"] for t in d["tasks"]))
print("fix-only", {arm: [t["id"] for t in valid if t["outcomes"][arm]["resolved"] and not t["outcomes"]["shared"]["resolved"]]
                   for arm in arms})
print("loss-only", {arm: [t["id"] for t in valid if not t["outcomes"][arm]["resolved"] and t["outcomes"]["shared"]["resolved"]]
                    for arm in arms})
print("calls", {arm: sum(t["arms"][arm]["calls"] for t in d["tasks"]) for arm in arms})
print("regression differences", {arm: sum(len(t["new_regressions"][arm]) for t in valid) for arm in arms})
print("retry costs all", {arm: str(sum(Decimal(t["arms"][arm]["usd"]) for t in d["tasks"])) for arm in arms})
print("hashes",d["dataset_sha256"],d["blind_sha256"])
for t in d["tasks"]:
    r = json.loads((root / f"{t['id']}-predictions.json").read_bytes())
    patch = r["shared"]["patch"]
    digest = sha256(patch.encode()).hexdigest() if patch is not None else None
    assert r["shared_sha256"] == digest == t["shared_sha256"]
    assert r["arms"]["blind"]["calls"] == r["arms"]["feedback"]["calls"] == (2 if r["triggered"] else 0)
    if not r["triggered"]:
        assert all(r["arms"][arm]["patch"] == patch for arm in arms)
    if r["triggered"] or r["recovery_called"]:
        print(t["id"], "trigger", r["triggered"], "shared dev", t["shared_dev"], "recovery", r["recovery_called"],
              "official", [(arm, t["outcomes"][arm]["resolved"], t["outcomes"][arm]["state"]) for arm in ("shared",*arms)])
manifest = json.loads((root/"blind.json").read_text())
print("numeric guards by issue",[(t["id"],len(t["numeric_guards"])) for t in manifest["tasks"]])
print("caught by numeric guards",
      [t["id"] for t in valid
       if any(not passed for name,passed in t["shared_dev"].items() if name in
              next(x["numeric_guards"] for x in manifest["tasks"] if x["id"] == t["id"]))])
print("guard-only triggers",
      [t["id"] for t in valid if t["triggered"] and
       all(passed for name,passed in t["shared_dev"].items() if name not in
           next(x["numeric_guards"] for x in manifest["tasks"] if x["id"] == t["id"]))])
print("passed development but missed official",
      [t["id"] for t in valid if t["shared_dev"] and all(t["shared_dev"].values()) and
       not t["outcomes"]["shared"]["resolved"]])
