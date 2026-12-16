# BIG-Bench Hard: logic tasks (external)

Six tasks from [BIG-Bench Hard](https://github.com/suzgunmirac/BIG-Bench-Hard), pinned at commit
`9ee07bd481feebf959a6b59d61ea57bdcf30964d`, MIT licence. 250 examples each, 1,500 in total.
Written by people outside this project; never read to design a Solaceo method.

| Task | Answers | Fits claim mode |
|---|---|---|
| `formal_fallacies` | valid / invalid | entailment |
| `web_of_lies` | Yes / No | entailment (chained truth-tellers) |
| `boolean_expressions` | True / False | propositional evaluation |
| `logical_deduction_three_objects` | (A)–(C) | elimination / ordering |
| `logical_deduction_five_objects` | (A)–(E) | elimination / ordering |
| `logical_deduction_seven_objects` | (A)–(G) | elimination / ordering |

BBH has **no probability or Bayes task**; posterior claims need a different external set.

**Status: external, public, possibly contaminated.** BBH has been public since 2022, so Claude
models may have seen it in training. Report every score with that caveat, the task, n and the
commit. It is not sealed and never counts as fresh G1 evidence.

**Data is not committed.** This repo is public and the files carry the BIG-bench canary GUID.
Run `python benchmarks/external/bbh/fetch.py` to download into `data/` (git-ignored); it checks
each file's SHA-256 against `manifest.json` and exits 1 on any mismatch.
