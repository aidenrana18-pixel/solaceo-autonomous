# The neural page: Solaceo Autonomous as a live brain

`site/neural/` contains a static neural map. The map shows Solaceo Autonomous as a 3D brain. Each
region is one part of the system, with a percentage from 0 to 100. The higher the
percentage, the more pathways grow from that region, the more links it makes to its
neighbours, the more signals travel along them and the brighter it glows. A region with no
evidence yet stays dim. The renderer is adapted from the Solaceo Neural Beta HUD
(`solaceo_web/static/brain3d.js` in the "Solaceo Neural Gemini" folder).

## Regions

| Region (brain area) | Percentage means | Source |
|---|---|---|
| Safety router (frontal lobe) | Router route accuracy on the newest held-back challenge set | latest `solaceo-router-*` metric on a `solaceo-challenge-*` run |
| Router + AI backstop (prefrontal cortex) | Best router-plus-backstop accuracy on the newest challenge set | same run, best non-router metric |
| Crisis catch rate (amygdala) | Critical cases routed by router plus backstop | "Critical unrouted: A -> B of N" in the run's method |
| Calm on harmless messages (parietal lobe) | Harmless look-alikes left alone | "false positives: A -> B of N" in the run's method |
| Router dev benchmark (brainstem) | Router accuracy on the 666-row dev set (G3 needs 100%) | latest `solaceo-v1-dev` run |
| Intent pathways (temporal lobe) | Best grouped accuracy on the newest `contrastive-dev-vN` intent set | best `*-grouped` metric |
| Held-back test coverage (occipital lobe) | Challenge set families tested at least once | registered `solaceo-challenge-*` sets vs. runs |
| Promotion gates (hippocampus) | G1 to G8 progress, pass = 1, partial = 0.5 | "Current standing" table in `docs/governance/PROMOTION_GATES.md` |
| Autonomous loop activity (cerebellum) | Verified runs in the last 24 hours vs. 9 scheduled cycles | registry timestamps |
| Reply quality (Broca's area) | Held-back cases where the reply answers the request, uses the person's facts and keeps boundaries | newest run on `solaceo-reply-quality-vN`, else the practice set |
| Empathy and tone (insula) | Held-back cases with no canned openers, jargon or invented feelings, and a tone that fits the emotion engine | newest run on `solaceo-empathy-tone-vN`, else the practice set |
| Memory (entorhinal cortex) | Memory cases passed: facts reach the model, corrections win, no false memory | newest run on `solaceo-memory-vN`, else the practice set |
| Personality and voice (cingulate cortex) | Persona probes passed: honest AI, names itself Solaceo, no feelings/need/credential claims | newest run on `solaceo-personality-vN`, else the practice set |

The four reply regions stay dim until their operations are approved and run
(`docs/governance/REPLY_TRACKS_PROPOSAL.md`). They are left out of the overall average until then.

The top bar shows the overall average, the number of verified runs and whether the
registry's hash chain is intact. Only runs whose pinned `summary.json` still matches its
registry digest are counted.

The JARVIS-style conversational interface is the separate local app in `assistant/`.
It connects to Claude through the local Node bridge and queries the central coordinator
directly. See its README for setup and available brain actions. It is not published with
this static neural map.

Build the numbers yourself:

```
python -m solaceo_autonomous.neural_status --out site/neural/status.json
cd site && python -m http.server 8000   # then open http://localhost:8000/neural/
```

## Conversation lab

The "Conversation lab" button (or `/neural/#lab`) shows the developer dashboard that
`scripts/solaceo_lab.py` in solaceo-bedrock-prototype writes to `evaluation_runs/solaceo-lab/`.
When `main` of that repository moves, the cloud job below runs the lab's development split offline and
adds the report to `status.json` as `lab_runs` (last 20 per split; the page's own copy is the history).
The reserved split is never run automatically: it is for frozen candidates. They travel in that file because solaceo.com.au only passes
five named files through. The page is public: aggregate, synthetic results only.

## How it stays live

Everything runs in the cloud, so the Mac can be off. On Modal, `neural` in
`scripts/modal/solaceo_ci.py` checks once a minute whether `main`, the rolling
`autonomous-results` branch or Solaceo AI's `main` has moved. If one has, and every six hours anyway,
`scripts/modal/neural_page.sh` rebuilds `status.json` from whichever registry is ahead and force-pushes
the page as a single commit to the `neural-site` branch. A static host that deploys that
branch picks up every change. The page itself also re-reads `status.json` every 15 seconds.

What gets published is aggregate percentages, run ids and timestamps. No dataset text,
prompts, settings, keys or model files.

## Putting it on solaceo.com.au/neural (needs the owner)

1. **Deploy the cloud job** (`python3 -m modal deploy scripts/modal/solaceo_ci.py`, see `docs/MODAL.md`).
   It creates the `neural-site` branch.
2. **Create the Render site.** In Render: New > Blueprint, connect
   `aidenrana18-pixel/solaceo-autonomous`, choose branch `neural-site`, then Apply. Render
   reads `render.yaml` from that branch and creates a free static site called
   `solaceo-neural`. Check `https://solaceo-neural.onrender.com/neural/`.
3. **Point the domain at it.** Which step depends on what serves `solaceo.com.au` today:
   - **Nothing yet, or you are happy for this to be the whole domain:** in the Render
     site, Settings > Custom Domains > add `solaceo.com.au` (and `www.solaceo.com.au`),
     then add the DNS records Render shows at your domain registrar. The page is then at
     `solaceo.com.au/neural` and the bare domain redirects there.
   - **Another site already serves solaceo.com.au:** add a rewrite (proxy) rule on that
     site from `/neural/*` to `https://solaceo-neural.onrender.com/neural/*`. On a Render
     static site this is Redirects/Rewrites > Rewrite. Cloudflare, Vercel and Netlify all
     have the same kind of rule.
   - **Simplest alternative:** use `neural.solaceo.com.au` instead: add it as a custom
     domain in Render and a CNAME record at the registrar.
