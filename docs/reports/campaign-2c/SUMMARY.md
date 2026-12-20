# Campaign 2c: CLUTRR rerun

Reruns the CLUTRR track of campaign 2 after fixing its 300-token extraction cap and its chain-strict grading (now graded on the answer; chain match kept as a diagnostic). Code at af11ae1.

- Manifest SHA-256: `8230af5ccb4899da637acd983a36f0df64f3db8d5e19d4ff46888b203983710c` (rebuilt deterministically, matched)
- Seed: 559183580293212773; model claude-haiku-5-5 in every arm; caps paid $2, Modal $1
- Rating: Phase 4 (learning and memory) 7/10; gate passed: False (earlier skills retained: False)
- Group A: reset 109/171 (63.7%) vs incumbent = frozen 124/171 (72.5%), McNemar p=0.024
- Group B: reset 100/171 (58.5%) vs incumbent = frozen 125/171 (73.1%), McNemar p=4.1e-05
- Pooled frozen: 249/342 (72.8%, 95% CI 67.9-77.2%); pooled reset 209/342 (61.1%, 55.8-66.1%)
- Chain-match diagnostic: A incumbent 47 / reset 36; B incumbent 43 / reset 40
- Paid spend (receipt usd fields summed): $0.7205
- Interventions: 0
- Verify: `"byte_identical": true`
- Public benchmark; training exposure unknown.
