# Plan: move Solaceo to AWS (planning only)

Status: proposal for Aiden's review, 2026-12-17. Nothing has been created in AWS, deployed,
merged or changed. Every step below waits for Aiden's OK.
Exceptions to the move, as Aiden asked: the Claude API stays as it is.

**Spend cap (Aiden, 2026-12-16): $25 on AWS work in total.** Budget alarms at $10 and $20. Stop and
ask Aiden before anything that would take spend past $25. He raises the cap himself.

Cost figures are rough monthly estimates in USD for ap-southeast-2 (Sydney), from list prices as
remembered, not a quote. Check each with the AWS Pricing Calculator before any step.

## 1. Inventory: what runs today, and where

| # | Component | Runs on today | Notes that constrain the move |
|---|---|---|---|
| 1 | Live chat API `solaceo-chat-api` (solaceo-web, branch `companion`) | Render Free, 0.1 CPU, 512 MB, Singapore, auto-deploys on every commit to `companion` | Real user text. Merging to `companion` is a production deploy (Aiden only). Free plan sleeps when idle. Safety-net shadow test is on (memory ~55-85 MB of 512 MB). |
| 2 | Solaceo AI web front end and `/ai` login (solaceo-web, branch `solaceo-launch`, service `solaceo-launch-preview`) | Render | iPhone app and site both call `/ai/login` and `/ai/chat`. |
| 3 | Neural status page (`solaceo-neural`, static) | Render static site, from `solaceo-autonomous` branch `neural-site` | Reads `status.json`. Simple to move. |
| 4 | Live safety judge (`solaceo-live-judge`) | Modal, one T4 GPU, scales to zero | Real chat text goes here under `DATA_FLOW_LIVE_JUDGE.md` (shadow mode). Changing where it runs is a data-flow change. |
| 5 | Daily autonomy loop (`loop`, 03:17 UTC) and CI (`solaceo-ci`, polls PRs every 5 min) | Modal | Synthetic data only, under `DATA_FLOW_MODAL.md`. Modal is the standing CI (rule: all tests run on Modal). |
| 6 | GPU evaluations (`/modal ensemble|candidate|distill|run`) | Modal T4 | Standing rule: fewer than 8 GPUs at once. |
| 7 | GitHub Actions + Mac self-hosted runner | GitHub Actions (hosted minutes exhausted; billing blocked), Mac runner being switched off | Workflows still exist and are the fallback. |
| 8 | Results, registry, signed cycles | Git branches on GitHub (`solaceo-results/modal-*`, `autonomous-results`), `registry.jsonl` in the repo | Git is the record of truth. It is not a database. |
| 9 | Model weights and caches | Modal volume `solaceo-cache` (MiniLM, Ollama weights); safety-net export as a GitHub Actions artifact | Large, but rarely written. |
| 10 | Secrets | Render env vars; Modal secrets `solaceo-github`, `solaceo-live-judge`; `assistant/.env` on the Mac | Move to AWS Secrets Manager. Never paste secrets into chat. |
| 11 | Logs used by the shadow report | Render logs (`SOLACEO_SAFETY_SHADOW` lines), read by `tools/evaluation/safety_shadow_report.py` | The one-week report is due Sun 20 Dec, 9 AM. The report must be re-pointed to the new logs before any cutover. |
| 12 | Mobile app (Expo, `solaceo-bedrock-prototype/mobile`) | Built with Expo/EAS and Xcode on Aiden's Mac | Build tooling is not in the AWS scope. The app only calls the hostnames in items 1-2. |
| 13 | Prototype backend in `solaceo-bedrock-prototype` (SAM `template.yaml`: API Gateway, Lambda, DynamoDB rate limits, Cognito, Secrets Manager) | Not deployed | Bedrock inference is blocked (see section 5). Its design is the natural AWS target for items 1-2. |

## 2. Proposed move, per component

Principle: move what users and storage depend on, keep the GPU work on Modal unless the cost
case is clear, and keep the Claude API unchanged.

| Component | Move to | Why | Monthly (rough) | Stays? |
|---|---|---|---|---|
| 1 Live chat API | App Runner (or ECS Fargate 0.5 vCPU / 1 GB, if App Runner can't run the image) | Always on, no sleep, no ALB cost with App Runner | $15-30 | Render kept as rollback for 2 weeks |
| 2 Front end and `/ai` login | Same runtime as item 1, or S3 + CloudFront if it is static | One origin for the app and the site | $1-5 (static) | Render until cutover |
| 3 Neural page | S3 + CloudFront | Static file, one `status.json` | $1 | Render until cutover |
| 4 Live judge | **Stay on Modal** | A GPU that scales to zero is cheap on Modal; on AWS an always-on `g4dn` costs about $380/month, or it needs a cold-start design. New AWS accounts usually have a G-instance vCPU quota of 0. | $0-10 at current volume | Yes, unless Aiden decides otherwise |
| 5 CI and daily loop | Phase 1: AWS CodeBuild with a GitHub webhook and an EventBridge schedule for the loop. Modal CI keeps running until CodeBuild is green for 14 days. | Replaces the Actions dependency without touching the approved Modal flow | $0-10 (100 build minutes a month in the free tier) | Modal stays as the GPU path |
| 6 GPU evaluations | Stay on Modal | Same reasoning as item 4; the $30 credit covers current use | $0-10 | Yes |
| 7 GitHub Actions and Mac runner | Retire after item 5 is proven. Keep GitHub as the code host. | Saves the blocked minutes problem | $0 | GitHub stays (code is not in AWS scope) |
| 8 Results and registry | Keep in git. Mirror to S3 (versioned bucket) for artifacts | Git history is the audit trail the governance docs rely on | $1 | Git stays |
| 9 Weights and caches | S3 bucket with lifecycle rules; Modal reads it | Removes the Modal volume as the only copy | $1-3 | Modal reads it |
| 10 Secrets | Secrets Manager (about $0.40 per secret) | Replaces Render env vars and Modal secrets over time | $2-4 | Modal keeps its own secrets until item 4/6 decision |
| 11 Logs | CloudWatch Logs with 30-day retention; the report tool reads from there | Same content-free `SOLACEO_SAFETY_SHADOW` lines | $2-5 | Render logs kept until report is repointed |
| 12 Mobile app | No change (EAS and Xcode stay outside AWS) | Not a hosting component | $0 | Yes |
| 13 Prototype SAM stack | Use as the template for item 1-2 APIs, but only after Bedrock access is resolved or the model choice changes | Its auth and rate-limit design is already written | depends | Not deployed yet |

Rough total at steady state: about $25-60 a month, plus the Anthropic API bill, which does not change.
Current Render cost is $0 on the Free plan, but Free sleeps and has 512 MB. The AWS number is the
price of always-on. Modal is about $0-20 a month at current use.

Data-flow note: moving item 1 moves real chat text to AWS Sydney (Render is in Singapore). That is
likely better for privacy, but it is still a new place for real conversation data. It needs its
own short note under `docs/governance/` and Aiden's approval, the same way `DATA_FLOW_LIVE_JUDGE.md`
did. Item 4 stays on Modal, so the approved live judge flow does not change.

## 3. Cutover order

0. **Now:** no change to any running system. Aiden approves this plan.
1. **After the 20 Dec shadow report:** re-point the report tool to the new log location (no user impact).
2. **Storage first (low risk):** create the versioned S3 bucket; copy `solaceo-results` and weights; Modal reads from S3 in a test run.
3. **CI second:** CodeBuild runs the same test command as `modal/tests`, in parallel for 14 days. Modal stays the gate until CodeBuild matches it on every PR.
4. **Static sites third:** neural page to S3 + CloudFront on a new hostname; check `status.json`; then point the old hostname at it.
5. **Live chat last, one at a time:** deploy item 1 on AWS behind a new hostname; run the same smoke tests the iPhone app uses (`/ai/login`, `/ai/chat` with `adult_confirmed`); send a small share of traffic (or run only as a shadow copy) for a week; then move the app and site hostname.
6. **Retire** Render services only after two weeks with no rollback, and suspend them before deleting.

## 4. Rollback, per step

- Storage: S3 versioning; Modal keeps the old volume until item 2 is proven. Delete nothing before then.
- CI: `modal/tests` stays the required check until CodeBuild matches it; re-enable the Actions workflows (or the Mac runner) if needed.
- Static sites: point the hostname back to Render; the Render service is not deleted until week 2.
- Live chat: DNS or the app's `/ai` base URL goes back to `solaceo-chat-api` on Render (suspend, not delete). The `companion` merge is reverted by a PR that Aiden merges.
- Secrets: keep the old Render and Modal values until the new ones are verified; rotate afterwards.
- Every step has a named owner (Aiden) for the decision to roll back.

## 5. Blockers and risks

- **Bedrock block: needs re-check on the new account.** `docs/AWS_BLOCKER.md` in `solaceo-bedrock-prototype` records zero Nova Lite quota and `Operation not allowed` in ap-southeast-2. Those findings were from the previous AWS account. Aiden says the new account has Bedrock access. This planning pass has no AWS credentials and has not checked it, so the blocker is treated as unverified, not gone. Re-check in the new account: model access for the chosen model, and the Nova Lite (or other) on-demand quota in ap-southeast-2. Do not switch to cross-region inference without Aiden's approval. `AWS_BLOCKER.md` is not edited until the re-check is done.
- **Claude is not on Bedrock here.** Aiden kept the Claude API, so any Claude call stays on the Anthropic API.
- **New-account quotas.** G and P instance quotas are often 0 on a new account. This is one more reason to keep GPU work on Modal.
- **Credential hygiene.** The coordinator's note said to ignore the previous AWS account. No credentials were read or used for this plan.
- **Scope creep.** The plan keeps 12 of 13 components in their current place or moves them only as needed. A full move of everything would also move the GPU work and the approved data flows, which need new approvals.

## 6. The 7 "Explore AWS" activities

The console screenshot (Dec 17, Sydney region) shows the "Earn AWS credits" list: 0 of 7 done, $0 of $100.
Visible rows, each listed as $20: (1) Deploy a full-stack web app with AWS Amplify; (2) Create a web app using AWS Lambda; (3) Use a foundation model in the Amazon Bedrock playground; (4) Create an Aurora or RDS database; (5) Create your first Amazon DynamoDB table. Page 2 has two more that are not visible here.

Note: the total cap is $100, so five $20 rows already fill it. Check page 2's rewards before doing all 7; the last two may add nothing.

| Activity | Component it serves | Real use or practice? | Cost | Leftover spend to avoid |
|---|---|---|---|---|
| 1 Amplify full-stack app | Items 2-3 (front end or neural page on Amplify Hosting) | Real if it hosts the neural page or front end | Free tier covers low use | Delete the Amplify app after the activity if not used |
| 2 Lambda web app | Item 13 pattern: a small status or health API (for example the neural `status.json` endpoint behind API Gateway) | Real if it replaces a piece of item 1 | Free tier: 1M requests a month | Delete the function and its API Gateway stage |
| 3 Bedrock playground model | Tests whether Bedrock can serve the prototype | Practice; status to re-check on the new account (see section 5) | Pennies per playground call | Nothing to delete; do not enable cross-region |
| 4 Aurora or RDS | No current component needs a relational DB. The prototype uses DynamoDB. | Practice only | Aurora Serverless and RDS can run $15+/month | Create the smallest free-tier-eligible RDS instance only if the activity requires it; delete it the same day |
| 5 DynamoDB table | Item 13 `RateLimitTable` (live chat rate limits) | Real and small | On-demand, free tier covers practice | Keep only if item 1 uses it; otherwise delete the table |
| 6-7 Unknown (page 2) | To be read off the console before planning | — | — | — |

Activities that Aiden must do himself with his own sign-in: all seven (the console and the credit
claims need his account), the Bedrock model-access request, any root-account or MFA step, billing
and budget alerts, and deleting or keeping any resource. Claude can give the commands and
checklists, but should not sign in, and should not use his browser unless he allows it.
Set the $10 and $20 budget alarms before activity 1, so leftover spend is caught early. Stop at $25.

## 7. Decisions needed from Aiden

1. Approve the plan as the base, or mark which components should move now.
2. Approve the new data-flow note for live chat on AWS Sydney (needed before item 5).
3. Confirm that the GPU work stays on Modal.
4. Read page 2 of the activity list and tell us the rewards for rows 6-7.
5. Decide whether activity 4 (RDS) is worth doing, or skip it.
6. Say whether Claude may use the built-in browser to read the console. Otherwise Aiden reads it and pastes only the list text.

Pending: the 20 Dec shadow report, then cutover step 1.
