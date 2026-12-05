# DataPulse: on-chain freshness guarantees for public datasets

Data providers say "this dataset is updated weekly". Today nobody can hold them to it.
DataPulse turns that sentence into a stake-backed promise that GenLayer validators check
against the live source, and that the contract (not a model) judges.

> Status: contract and local tests are done. **Studio results, deployed addresses, website
> and video are still to do** (see the checklist at the bottom). Nothing below is claimed
> as tested on Studio until the table says so.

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

## Studio test plan (to be run)
| Case | Steward point | Expected | Result |
|---|---|---|---|
| T1 register + activate on a live source | live data read | `ACTIVE`, `last_updated` stored | pending |
| T2 activate on a missing page | failed retrieval | stays `PENDING` | pending |
| T3 audit the live source (other wallet) | fresh verdict | `FRESH`, no penalty | pending |
| T4 audit a stale source after one cadence has passed | stale verdict | `STALE`, stake slashed to auditor | pending |
| T5 audit the same feed again within one cadence | no double penalty | `STALE`, penalty 0 | pending |
| T6 `verify_owner` with the marker in the source | ownership proof | `owner_verified` true | pending |

## Files
- `contracts/datapulse.py`: the Intelligent Contract
- `tests/test_datapulse.py`: local tests
- `demo/`: demo sources (`stale.json`, `owner.json`)

## Contract methods
Write: `register_feed` (payable), `activate_feed`, `verify_owner`, `audit`, `request_exit`, `finalize_exit`, `withdraw`
View: `get_config`, `list_feeds`, `get_feed`, `list_audits`, `get_audit`, `get_credit`

## Still to do
- [ ] Run the Studio test plan and fill the table
- [ ] Deploy demo and live contracts, list both addresses
- [ ] Website (dApp) with the full transaction lifecycle
- [ ] Demo video
- [ ] Project Explorer form
