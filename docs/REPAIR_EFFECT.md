# Check that the measured module changes

A test-only patch can pass CI with no chance of changing router behavior.
For behavior experiments, require a specific source path before submitting
the candidate to Modal. Test on disposable fixtures with syntax-equivalent
changes, missing targets, unsafe paths and an actual change. Stop if an
ineligible edit reaches Modal or a valid implementation change is blocked.

Use the optional flag `--effect-target src/solaceo_autonomous/spelling.py`
with `solaceo_autonomous.self_repair_agent` in validation mode. It compares
parsed Python before and after the patch, ignoring comments, formatting and
docstrings. It cannot establish reachability or a beneficial effect.
Continue to measure the frozen patch against an independent baseline.
Ordinary documentation and test repairs can omit the flag.
