# Research: which ideas could make a large difference (22 Dec 2026)

## The gap
Every planner in the repository is told its world's rules (or has a model extract them from an English description).
Nothing learns the rules of an unfamiliar environment by acting in it.

## Bets, best first
1. **Learn a world's rules by experiment, then plan (being built here).** Free to build and test.
   - On ARC-AGI-3 (unfamiliar interactive games) people solve 100% while the best AI models scored below 1% in
     March 2026 (arxiv.org/abs/2603.24621). Its preview was won with 12.58% by a small network that learned which
     actions change the screen; second place (6.71%) built a graph of states.
   - A coding agent that writes and checks its own executable world model averaged 32.6% on the 25 public games
     (arxiv.org/abs/2605.05138). GPT-5.4, $34 to $620 a run, no ablations, public games only.
   - OLAM learns action rules by trying actions: precision 0.99 and recall 0.92 on 23 planning worlds, against 0.45
     and 0.63 for random exploration (Lamanna et al., IJCAI 2021). It uses no language model.
2. **Have a model write a planning heuristic as code once, then search for free.** DeepSeek R1 heuristics solved 373 of
   720 tasks against 174 when it planned directly, for $6.12 against $13.62 (arxiv.org/abs/2503.18809).
   Needs a model to write the code. Fits the planning thread.
3. **Improve prompts from written feedback on failures (GEPA).** 54.9 against 48.9 for reinforcement learning on Qwen3 8B,
   with 1,839 to 7,051 tries against 24,000 (arxiv.org/abs/2507.19457). Needs many model calls. Fits the daily loop.
4. **Change the agent's code first, train weights only when that stalls (SIA).** LawBench 13.5% to 50.0% with code changes
   alone, 70.1% with weights too (arxiv.org/abs/2605.27276). Needs GPUs; its authors warn of overfitting one checker.

Not read: arxiv.org/abs/2612.28069 (learning action models for generalized planning). Two fetches hit a rate limit. It
looks close to bet 1, so read it before claiming anything is new.
