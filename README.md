# DataPulse: on-chain freshness guarantees for public datasets

Data providers say "this dataset is updated weekly". Today nobody can hold them to it.
DataPulse turns that sentence into a stake-backed promise that GenLayer validators check
against the live source, and that the contract (not a model) judges.

> Status: contract, 20 local tests, Studio evidence on a test deployment and the website are done.
> The live deployment, the hosted site link and the video are still to do (checklist at the bottom).
> Anything not listed in the Studio results table has not been run on Studio.

## How it works
| Step | What happens |
|---|---|
| Register | A provider names a source URL, the timestamp field in it, and a cadence ("at least every N seconds"), and locks a GEN stake. |
| Activate | Validators read the source and must agree on one epoch-seconds number. Unreadable source or invalid timestamp: the feed is not activated. |
| Verify owner (optional) | The provider puts `datapulse-owner=<wallet>` inside the source. Validators confirm it. Only owner-verified feeds are ranked. |
| Audit | Anyone except the provider audits. Validators agree on the timestamp; **the contract computes the age and the verdict**. |
| Slash | A stale feed loses `slash_pct`% of its original stake per missed cadence, paid to the auditor. At most 3 units per audit. The same miss is never charged twice, and misses only count for time after the feed was activated (a feed registered while already stale gets one full cadence first). |
| Exit | The provider requests exit, audits stay open during a waiting window, then the remaining stake is returned. |

## Why it is safe
- The only thing validators decide is a number (the source timestamp), with strict equality. The verdict is arithmetic in the contract, so there is no model opinion to argue about.
- Unreadable pages, malformed timestamps and timestamps more than a day in the future are `UNREADABLE` / `INVALID_FUTURE`: no penalty and no reward.
- The provider cannot audit its own feed.
- Slashing is bounded by time: total units never exceed the whole cadences elapsed since activation, so spamming audits cannot drain a stake faster than time passes. A new source update resets the episode.
- Reputation farming is blocked: a feed only reaches the leaderboard after the owner marker is proven inside the source, and after at least 3 scored audits.
- Payouts are pull-based (`withdraw()`); the balance is zeroed before the transfer. Tests check that credits plus remaining stake always equal the original stake.

## Known limits (read before relying on it)
- A timestamp proves the source *was touched*, not that the data is *good*. Choose the field carefully: for GitHub use `pushed_at` (not `updated_at`, which also changes when someone stars the repo).
- The first matching string value of the field is used. Prefer sources that return one record (for example a CKAN `package_show`, not `package_search`).
- Validators must be able to fetch the source. Sites that block bots, or rate-limit, produce `UNREADABLE`, which is safe but gives no verdict.
- A registered feed is a promise by a wallet. Without the owner marker it does not prove that wallet controls the dataset.

## Two deployments (same contract)
| | constructor args | purpose |
|---|---|---|
| Demo | `"demo", 120, 1, 25, 0, 60` | 2-minute exit window, 1 GEN stake, 25% slash unit, no grace, 60 s minimum cadence |
| Live | `"live", 172800, 2, 10, 3600, 3600` | 48-hour exit window, 2 GEN stake, 10% slash unit, 1 h grace, 1 h minimum cadence |

## Tests
`python3 tests/test_datapulse.py` runs the contract against a local stand-in for the GenLayer
runtime (web pages are scripted, the transaction clock is controlled). 20 tests cover
activation, registration limits, fresh and stale audits, double-penalty protection,
escalation, grace, unreadable and future timestamps, owner proof, depletion, exit,
withdrawal accounting, timestamp parsing and field extraction. The tests were also
checked by deliberately breaking the contract; each break was caught. One design flaw (over-slashing of a feed registered while already stale) was found during the first Studio run and fixed; a test now guards it.

## Studio results (test deployment)
Test contract: `0x05Ea20097350404f7FEF5F024D4a5258F3e40018` (GenLayer Studio, args `"demo", 120, 1, 25, 0, 60`).
Each row has a screenshot in `evidence/`.

| Evidence | What it shows | Result |
|---|---|---|
| A `evidence-A-live-source-read.png` | Validators read a live source and agree on its timestamp | Feed `ACTIVE`, `last_updated` = 1609459200 |
| B `evidence-B-stale-verdict.png` | Stale verdict computed by the contract | `STALE`, 2 whole cadences since activation, penalty 0.5 GEN |
| B2 `evidence-B2-auditor-credit.png` | The penalty is paid to the auditor | `get_credit` = 0.5 GEN |
| C1 `evidence-C1-first-penalty.png` | First penalty on a second feed | `STALE`, penalty 0.25 GEN (1 cadence) |
| C2 `evidence-C2-no-double-penalty.png` | Same miss is never charged twice | `STALE`, penalty 0 |
| D `evidence-D-unreadable-source.png` | A missing page is not accepted | Feed stays `PENDING`, nothing slashed |
| E `evidence-E-owner-verified.png` | Ownership proof from the source itself | `owner_verified` = true |
| F `evidence-F-fresh-verdict.png` | Live public API, fresh verdict | `FRESH`, source 5275 s old, cadence 7 days, penalty 0 |

Not yet exercised on Studio (covered by the local tests only): grace period, stake depletion,
`UNREADABLE` and `INVALID_FUTURE` audits, exit, `finalize_exit` and `withdraw`.

A design flaw was found during the first Studio run (a feed registered while already stale lost
75% of its stake in one audit). It was fixed so misses only count from activation, and a test guards it.
The evidence above was produced with the fixed contract.

## Website
`site/` is a static app (no build step) that calls the contract with `genlayer-js`: wallet picker,
network switch, feed list with search and filter, register form with validation, a "My feeds" page
(activate, verify owner, exit, withdraw), audit log, and every write shows the full transaction
lifecycle (fee quote, wallet confirmation, validators working, accepted or failed with the reason).
The Live network stays disabled until its contract address is set in `site/config.js`.

## Files
- `contracts/datapulse.py`: the Intelligent Contract
- `tests/test_datapulse.py`: local tests
- `site/`: the website
- `evidence/`: Studio screenshots
- `demo/`: sample sources used by the tests (`stale.json`, `owner.json`)

## Contract methods
Write: `register_feed` (payable), `activate_feed`, `verify_owner`, `audit`, `request_exit`, `finalize_exit`, `withdraw`
View: `get_config`, `list_feeds`, `get_feed`, `list_audits`, `get_audit`, `get_credit`

## Still to do
- [x] Run the Studio test plan and fill the table
- [ ] Deploy demo and live contracts, list both addresses
- [ ] Website (dApp) with the full transaction lifecycle
- [ ] Demo video
- [ ] Project Explorer form
