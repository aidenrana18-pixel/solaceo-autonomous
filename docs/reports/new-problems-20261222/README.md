# New kinds of problems: puzzles, puzzle pictures and bar charts without a model (22 December 2026)

Build phase 8, the free part. No model, no network at run time, $0. Before this, nothing in the repository could
solve a grid puzzle or measure a chart without a model, so the comparison point is zero.

## Puzzles

`grid_puzzles.solve` searches for a rule that reproduces every demonstration and applies it to the test grid. It
chains whole-grid steps (crop, mirror, split into panels, repair a pattern) and learns short if/then rules about
cells. It stays silent when no rule fits.

| Public ARC-AGI-1 puzzles, two attempts | Solved | Answers it trusts | Right among those |
|---|---:|---:|---:|
| Training half used while building (198) | 107 (54%) | 103 | 99 (96%) |
| Training half not used (198) | 93 (47%) | 93 | 83 (89%) |
| Evaluation puzzles, not used (385) | 104 (27%) | 107 | 94 (88%) |

An answer is trusted when the rule is a fixed step, or when a learned rule, re-learned without each demonstration
in turn, still predicts at least half of them. Outside that group only 10 of 29 (training) and 10 of 35
(evaluation) answers were right, so the check is a useful sign of when not to answer.

## Bar charts

`picture_reading.find_bars` measures bars in pixels, stacked and two-sided ones included. Tested on ChartQA
**validation** charts, using the published box and value of each bar.

| Bar charts | Half used while building | Half not used |
|---|---:|---:|
| Charts with usable labels | 323 | 341 |
| Labelled bars found and measured (within 5 pixels) | 3,635 of 4,166 (87%) | 3,480 of 4,229 (82%) |
| Found bars that match a label | 92% | 89% |
| Other bars' values right within 5% when only the longest bar's value is known | 92% | 2,949 of 3,152 (94%) |

`check_values` compares values read off a chart with the measured lengths. On the 286 unused charts with four or
more matched bars, one value was made wrong on purpose. The check caught 274 (96%), and its replacement was within
5% of the truth in 265. It raised a false alarm on 3 charts whose values were all correct.

## Puzzle pictures

`read_grid` turns a drawn grid into numbers. On 198 puzzles drawn in three styles it was exact on 198 of 198 with
lines, 198 of 198 with lines and a margin, and 176 of 198 without lines. The 22 misses are drawings made only of
even blocks: without lines, those read as a smaller grid. These pictures were drawn by the test itself, not photographed.

## In the benchmark arms

Both are options that development rounds may switch on. They are off by default, so prompts are unchanged.

- `arc_agi_2`: `rule_search` gives a trusted rule the first attempt and leaves the second for the model.
- `chartqa`: `measure_bars` adds the measured bars to the prompt (PNG charts only).

Whether they help a real model is **not measured**. That needs a paid run. Campaigns already frozen pin their code
hash and must keep running from their own checkout.

## Limits

- ARC-AGI-2 is much harder than ARC-AGI-1. Expect a far lower score there.
- The puzzles are public and Claude, who wrote the solver, has probably seen them. The unused halves were not opened
  while building, but the choice of steps still reflects general knowledge of ARC.
- The unused puzzles were scored twice. The first run gave 92 and 103. A synthetic unit test then showed that the
  search missed a plain two-step rule; the fix, tested on the building half, gained one puzzle in each set and lost none.
- 173 of the 837 bar charts had no usable boxes (fewer than two, or boxes around the printed numbers) and are not scored.
- Bar measuring ignores line and pie charts, reads no text, and assumes that the axis starts at zero.
- `check_values` was tested with each value already paired with its bar. Pairing a model's reading is untested.
- Campaign 4 stayed closed: its task ids, read from the manifest, were used only to leave 4 training and 15
  evaluation puzzles out. No ChartQA test chart was opened.

## Reproduce

```
python scripts/eval_grid_puzzles.py --data ARC-AGI --splits docs/reports/new-problems-20261222/arc1_splits.json --out OUT
python scripts/eval_chart_bars.py --data CHARTQA_VAL --out OUT
```

Data: fchollet/ARC-AGI at 3990304 (Apache-2.0); ChartQA release zip, `val/` only (GPL-3.0). Neither is committed.
