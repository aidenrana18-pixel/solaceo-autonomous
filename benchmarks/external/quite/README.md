# QUITE: Bayesian-network word problems (external)

[QUITE](https://github.com/boschresearch/quite-emnlp24) (Bosch Research, EMNLP 2024), pinned at
commit `2d5197b867452da937ab9cd44091ec962da8a0b4`. Dataset licence **CC BY 4.0**, per the source
README (cite the paper, `data/CITATION.cff`). 30 networks from the bnlearn repository, written as
numeric natural-language premises, with evidence/query pairs and exact answers. We use the
`test` split networks only, through `quite_adapter.py` and the `network` claim mode.

**Status: external, public, possibly contaminated.** Report every score with that caveat, n,
seed and the commit. Not sealed; never counts as fresh G1 evidence.

Data is not committed. `python benchmarks/external/quite/fetch.py` downloads into `data/`
(git-ignored), checks SHA-256 against `manifest.json` and unzips.
