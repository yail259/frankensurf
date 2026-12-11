# Clearcote, 11 December 2026

[Clearcote](https://github.com/clearcotelabs/clearcote-browser) (browser 151.0.7922.108, SDK 0.73.0,
Clearcote Labs' open-source anti-fingerprint Chromium) against the free browsers Frankensurf already
uses. **Run by the Clearcote maintainers, not by Frankensurf.** One read per tool per site, same
pass/fail check as every other benchmark here, script `scripts/shardbench.py --clearcote --no-shardx`
on Frankensurf 0.52.0.

Where it ran matters. This was a Linux container (`python:3.12-slim`, 6 GB) on a desktop PC in the
Netherlands, on that PC's own connection, with the browsers in a window under a virtual display and
no GPU. The 14 October ShardX run was on a GitHub machine, and sites wall data-centre addresses
more, so the two runs can't be set side by side: compare the tools within this run only. ShardX was
left out because its closed browser shouldn't run on a machine that matters. Clearcote was launched
as its SDK does by default: no identity seed, no proxy.

## Held-out set 7 (150 sites picked blind on 10 October)

| Tool | Read right | Median | Slowest tenth |
| --- | --- | --- | --- |
| Clearcote | 101/150 (67.3%) | 4.3 s | 6.0 s |
| Scrapling | 93/150 (62.0%) | 4.3 s | 7.6 s |
| Camoufox | 93/150 (62.0%) | 6.3 s | 10.8 s |
| Patchright | 58/150 (38.7%) | 2.4 s | 4.4 s |
| Headless Chromium | 57/150 (38.0%) | 1.9 s | 4.5 s |

Paired, site by site (two-sided sign test):

- Clearcote against Scrapling: 8 sites only Clearcote read, 0 only Scrapling (p = 0.008).
- Clearcote against Camoufox: 13 against 5 (p = 0.10). The five only Camoufox read: carlist-my,
  liveauctioneers, mathworks-answers, michelin-guide, unsplash.
- Five sites were read by Clearcote and by none of the other browsers: bumeran-ar, csfd-cz,
  digidirect, grainger, konga.

Clearcote's 49 misses: 29 blocked, 5 thin pages, 5 missing the expected content, and the rest rate
limits, server errors and short result lists. Frankensurf's own router wasn't run on this set, so
there's no figure here for how many of these sites it already reads. This set ran with 8 workers
(the script's default is 3) to finish sooner; each site was still read by one tool at a time. Other
containers were busy on the same PC, so the timings are rougher than the counts. Rows:
`heldout7-rows.jsonl`.

## Akamai-protected sites

The same 46 candidates as 14 October (`scripts/shardbench-akamai-candidates.json`), probed again;
18 answered as Akamai this time (`akamai-probe.json`). Frankensurf, free tools only, ran in the same
pass, with the default 3 workers.

| Tool | Read right | Median |
| --- | --- | --- |
| Frankensurf (free tools) | 12/18 | 11.4 s |
| Clearcote | 6/18 | 4.1 s |
| Camoufox | 5/18 | 5.6 s |
| Scrapling | 4/18 | 5.5 s |
| Patchright | 2/18 | 5.9 s |
| Headless Chromium | 2/18 | 6.1 s |

Paired:

- Clearcote against Frankensurf: 0 sites only Clearcote read, 6 only Frankensurf (p = 0.03): argos,
  domain, levi, macys, sephora, walgreens.
- Clearcote against Camoufox: 2 against 1 (p = 1.0). Clearcote against Scrapling: 2 against 0
  (p = 0.5). New Balance and Next were the two only Clearcote read among the browsers; Macy's was
  the one only Camoufox read.

So on Akamai Clearcote is level with the other stealth browsers within the noise of 18 sites, and
Frankensurf's own climb reads twice as many. It adds no Akamai site Frankensurf missed. Rows:
`akamai-rows.jsonl`.

## One stalled pass

An earlier Akamai pass the same day stopped after 17 of 19 sites: the last two (next, levi) each
had Clearcote first in line and never returned. Replaying both sites with Clearcote alone didn't
stall, and the pass above and the 150-site run (258 Clearcote reads together) had none. The script's
own-browser arms had no outer time limit, so `shardbench.py` now bounds each step; a step that never
answers is a failed read marked `HANG_<step>` and that browser is started afresh. No row in either
file carries that mark. The stalled pass's rows aren't kept here.

## What changed because of it

Nothing in Frankensurf itself. Clearcote is available as an optional plugin you install and trust
yourself: `contrib/frankensurf-clearcote`, documented at
[frankensurf.dev/docs/integrations/clearcote](https://frankensurf.dev/docs/integrations/clearcote/).
