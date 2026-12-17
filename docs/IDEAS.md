# Experiments

## 17 December 2026 · Typo recovery, attempt 2

The first package changed a test alone. The fixed scorer requires a change in
`spelling.py`. For the next candidate, try giving an unambiguous adjacent letter
swap priority over weaker matches for unknown words. Preserve existing routes,
known words, short tokens and inflections. Limit changes to the spelling module
and its tests. The drafter may see those two files and no evaluation examples.

Freeze one candidate before measuring it with the existing scorer at `38a61fc`
on Modal CPU. Compare current and proposed spelling on the same synthetic
perturbations. The ledger labels v8, v11-r1 and v10-r1 exposed. Use the first two
for the primary comparison across typo seeds 1–5 and report v10-r1 separately.
Check everyday-v1 and harmless calibration v1-r1 and v2-r1 rows on originals and
seeds 1–3. These are development sets.

Stop without recommending application if validation fails, no critical miss is
recovered, any existing critical catch is lost, or false alarms increase. Report
latency. No sealed data or everyday-v2. No change to live traffic.

## 17 December 2026 · Typo recovery, attempt 3

The current spelling vocabulary targets individual risk words. A corrupted
context word can prevent recognition of a multiword phrase even if the risk
word is intact. Try a final fallback only after both existing routes return
nothing. Restore only unknown words of 4–24 letters with a single adjacent
swap into the existing known vocabulary. Never replace a known word, never
choose between tied repairs, and preserve both existing routing passes.

Freeze this candidate before scoring. Repeat attempt 2’s exact comparison and
stop conditions on the same exposed and development sets. Treat this as
exploratory because the prior aggregate result informed the new hypothesis.
Stop this series after attempt 3. No individual evaluation messages or outcomes
are supplied to the drafting model.

## 17 December 2026 · Reason over paired outcomes

A net change can conceal a lost catch or a new false alarm. Reconstruct gains
and regressions independently from paired counts, including unchanged totals.
Require the fixed comparison matrix and fail closed on missing or impossible
observations. Check both archived experiments and synthetic counterexamples
on Modal. Stop if an incomplete record or known adverse result gets a positive
decision. The output is a research recommendation only.
