# Independent general capability scorecard

This scorecard records evaluations for Solaceo Autonomous. The downstream
Solaceo AI safety and operations scorecard has a separate purpose and dataset.
Use the agreed ten weights in general_capability_scorecard.py. Each task
counts once in one dimension. The candidate and baseline must both have Boolean
correctness grades for the same task IDs. Record the system versions in the
system names or the evaluator's accompanying run notes.

## Evaluator workflow

1. Ask an independent author to prepare held-aside tasks and scoring rubrics.
   Keep prompts, expected outcomes and scoring criteria outside the development
   workflow until the benchmark is run. Assign each task one stable ID and
   a scorecard dimension. Keep the task corpus, rubric and attempt logs with
   the evaluator.
2. Freeze the manifest and keep the SHA-256 from the frozen version. Include
   schema solaceo-capability-v1, the author, authorship independent, exposure
   held_aside, and a tasks array of objects with id and dimension. The evaluator
   is responsible for the accuracy of those declarations.
3. Compare the frozen Solaceo candidate with its underlying model under the
   agreed conditions. Grade both with the original rubric. Write a JSON object
   with manifest_sha256, baseline and candidate. Each system record has a
   system name and a correct object mapping task IDs to Booleans. Record cost,
   time, intervention count and evaluation conditions separately.
4. Run the scorer using the manifest digest from step 2.

```sh
PYTHONPATH=src python -m solaceo_autonomous.general_capability_scorecard \
  frozen-manifest.json paired-grades.json --expected-sha256 HASH_FROM_STEP_2
```

The report shows dimensions measured, sample sizes, Wilson intervals,
discordant outcomes and points earned in measured dimensions. A complete
weighted score requires evidence in all ten dimensions. A digest checks
consistency with the supplied frozen manifest. Authorship, exposure,
fairness and scoring provenance still require independent review. Scores on
local synthetic experiments stay in their corresponding phase reports.
