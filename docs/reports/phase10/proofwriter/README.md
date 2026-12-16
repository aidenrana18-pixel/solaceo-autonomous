# Independent Phase 10 reasoning trial · ProofWriter

Study protocol and inference code frozen at 06c1fc4. Seed 8570001469804337814
was drawn afterwards. The source was the official AI2 ProofWriter V2020.12.3
OWA depth-5 test file. The sample contains one question per theory and six
examples per label. True and False questions had an annotated proof depth of
at least three. The balanced sample measures these cases. It does not
estimate the natural label distribution's score for the full test split.

[ProofWriter paper and authors](https://aclanthology.org/2021.findings-acl.317/) ·
[Official release archive](https://aristo-data-public.s3.amazonaws.com/proofwriter/proofwriter-dataset-V2020.12.3.zip)

Both arms received the released English theory and statement and had one
claude-haiku-5-5 call with the same 5,000 output-token ceiling. Call order was
randomized within pairs. Direct produced a label. Solaceo produced a Horn
formalization and derived the label with forward chaining. The solver
does not verify whether the translation preserves every English premise.
The tasks were held aside for Solaceo development. The underlying model's
exposure to this public benchmark is unknown.

| Label | Direct | Solaceo |
|---|---:|---:|
| True | 5/6 | 6/6 |
| False | 5/6 | 6/6 |
| Unknown | 6/6 | 6/6 |
| Overall | 16/18 | 18/18 |

Two candidate-only successes, zero baseline-only successes. Exact two-sided
McNemar p = 0.50. Wilson 95% intervals were 67.2%–96.9% for direct and
82.4%–100% for Solaceo. The difference is preliminary. All 36 responses
were usable. Reported provider spend was USD 0.0091533, excluding Modal
compute. This study covers the reasoning dimension alone, with weight 15
of 100. The scorecard leaves the overall total blank.

Only the aggregate scorecard and frozen manifest are committed. Prompts and
labels stayed outside Git and out of skill learning. Grading uploaded task IDs,
answer labels and model predictions to the network-blocked Modal CPU worker.
The grader also checked the solver against synthetic polarity and inference
fixtures. The first worker launch failed at startup when it resolved the
local repository from a cloud path. Retrying after fixing the path used the
same frozen answers and labels.

[Successful Modal run](https://modal.com/apps/abhirana2402/main/ap-l67XXlTewjcRApdlKqsk81) ·
[Scorecard](scorecard.json) · [Manifest](manifest.json)

## Reproduce

From the repo root, download the official archive into a temporary directory.
The following commands use new paths for the study directory and grader output.
The inference command makes paid calls and reads the key into process memory.

```sh
python scripts/proofwriter_trial.py freeze /private/tmp/proofwriter-study \
  --archive /private/tmp/proofwriter.zip --seed 8570001469804337814
shasum -a 256 /private/tmp/proofwriter-study/manifest.json
python scripts/proofwriter_trial.py infer /private/tmp/proofwriter-study \
  --env assistant/.env > /private/tmp/proofwriter-study/answers.json
~/.venvs/modal/bin/modal run scripts/modal/proofwriter_grading.py \
  --study /private/tmp/proofwriter-study \
  --expected-sha256 46f0f91ab4db825aa027d2ee7e9ef0703fbb10087d01a2c37029d94eb9fc40b5 \
  --out /private/tmp/proofwriter-scorecard.json
```

The freeze and scoring are deterministic. The provider may return different
outputs on a rerun. A larger replication should use new theories and a frozen
analysis plan. The remaining nine dimensions need separate evidence.
