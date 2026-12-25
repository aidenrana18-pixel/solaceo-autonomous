# The small trial (phase 8)

Ten practice tasks, a model alone and Solaceo with the model, on GitHub's own machine. Approved by Aiden: this trial only, up to $0.50.
The workflow is `.github/workflows/model-help-trial.yml`. It starts when `stage` changes on this branch: `free` runs the tasks with a made-up
model and no key, `paid` runs them once with the key in the repository secret `ANTHROPIC_API_KEY`.

The tasks are practice tasks. Spreadsheets: SpreadsheetBench Verified (KAKA22/SpreadsheetBench, CC BY-SA 4.0). Bugs: SWE-rebench V2
(nebius/SWE-rebench-V2, CC BY 4.0). Lab: ScienceWorld. The spreadsheets and bugs are a small unchanged selection.
