"""Local tests: the contract runs against a scripted stand-in for the GenLayer runtime."""
import json, os, sys, types, datetime, calendar

class TreeMap(dict):
    def __class_getitem__(cls, k): return cls

class _Any:
    def __call__(self, f): return f
    def __getattr__(self, n): return self

web, transfers = {}, []
gl = types.SimpleNamespace()
class Contract:
    def __new__(cls, *a):
        o = super().__new__(cls)
        for n in ("feeds", "audits", "credits"):
            setattr(o, n, TreeMap())
        return o
def render(url, mode="text"):
    v = web[url]
    if isinstance(v, list): v = v.pop(0) if len(v) > 1 else v[0]
    if isinstance(v, Exception): raise v
    return v
gl.Contract = Contract
gl.public = types.SimpleNamespace(view=lambda f: f, write=_Any())
gl.public.write.__dict__["payable"] = lambda f: f
gl.nondet = types.SimpleNamespace(web=types.SimpleNamespace(render=render))
gl.eq_principle = types.SimpleNamespace(strict_eq=lambda f: f())
gl.get_contract_at = lambda a: types.SimpleNamespace(emit_transfer=lambda value: transfers.append((a, value)))
fake = types.ModuleType("genlayer")
fake.gl, fake.TreeMap, fake.u256, fake.Address = gl, TreeMap, int, str
sys.modules["genlayer"] = fake
src = open(os.path.join(os.path.dirname(__file__), "..", "contracts", "datapulse.py"), encoding="utf-8").read()
M = {}
exec(compile(src, "datapulse.py", "exec"), M)

G = 10 ** 18
OWNER, AUD, AUD2 = "0x" + "a" * 40, "0x" + "b" * 40, "0x" + "c" * 40
NOW = 1_800_000_000
T = [NOW]
def act(who, value=0):
    gl.message = types.SimpleNamespace(sender_address=types.SimpleNamespace(as_hex=who), value=value)
    gl.message_raw = {"datetime": datetime.datetime.fromtimestamp(T[0], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
def iso(epoch): return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def page(epoch, field="pushed_at"): return '{"name": "data", "%s": "%s", "other": 1}' % (field, iso(epoch))

URL = "https://api.example.org/repos/acme/data"
DAY = 86400
J = json.loads
def feed(c, n="F1"): return J(c.get_feed(n))
def credit(c, a): return int(c.get_credit(a))
def raises(fn, text):
    try: fn()
    except Exception as e:
        assert text in str(e), (text, str(e)); return
    raise AssertionError("expected failure: " + text)

def setup(cadence=DAY, ts_age=3600, grace=0):
    web.clear(); transfers.clear(); T[0] = NOW
    act(OWNER); c = M["DataPulse"]("demo", 120, 1, 25, grace, 60)
    web[URL] = page(NOW - ts_age)
    act(OWNER, G); c.register_feed("Acme data", URL, "pushed_at", cadence)
    act(OWNER); c.activate_feed("F1")
    return c

def audit(c, who=AUD, gap=61):
    T[0] += gap; act(who); c.audit("F1")
    return J(c.get_audit("A%d" % c.n_audits))

# ------------------------------------------------------------------ tests
def test_register_and_activate():
    c = setup(); f = feed(c)
    assert f["status"] == "ACTIVE" and int(f["stake"]) == G and f["last_updated"] == NOW - 3600
    assert f["owner_verified"] is False

def test_unreadable_source_blocks_activation():
    for bad in (RuntimeError("down"), "", "404: NOT_FOUND", '{"pushed_at": "yesterday"}', '{"other": "2026-01-01T00:00:00Z"}'):
        web.clear(); act(OWNER); c = M["DataPulse"]("demo", 120, 1, 25, 0, 60)
        web[URL] = bad; act(OWNER, G); c.register_feed("Acme data", URL, "pushed_at", DAY); act(OWNER); c.activate_feed("F1")
        assert feed(c)["status"] == "PENDING", bad
    # pending feed can be cancelled for a full refund
    act(OWNER); c.request_exit("F1")
    assert feed(c)["status"] == "CLOSED" and credit(c, OWNER) == G

def test_register_validation():
    web.clear(); act(OWNER); c = M["DataPulse"]("demo", 120, 1, 25, 0, 60)
    act(OWNER, G // 2); raises(lambda: c.register_feed("Acme", URL, "pushed_at", DAY), "Stake too low")
    act(OWNER, G)
    raises(lambda: c.register_feed("Acme", "http://x.org/a", "pushed_at", DAY), "https")
    raises(lambda: c.register_feed("Acme", "https://x.org/a b", "pushed_at", DAY), "https")
    raises(lambda: c.register_feed("Acme", URL, "bad field!", DAY), "Field")
    raises(lambda: c.register_feed("Acme", URL, "pushed_at", 10), "Cadence")
    raises(lambda: c.register_feed("Acme", URL, "pushed_at", 400 * DAY), "Cadence")
    raises(lambda: c.register_feed("A", URL, "pushed_at", DAY), "name")

def test_fresh_audit():
    c = setup(); a = audit(c)
    f = feed(c)
    assert a["result"] == "FRESH" and a["penalty"] == "0" and f["fresh"] == 1 and f["streak"] == 1
    assert int(f["stake"]) == G and credit(c, AUD) == 0

def test_stale_audit_slashes_to_auditor():
    c = setup(cadence=DAY, ts_age=3 * DAY)      # 3 days old, cadence 1 day -> 3 missed, but capped per audit
    a = audit(c, gap=3 * DAY + 1)
    unit = G * 25 // 100
    assert a["result"] == "STALE" and int(a["penalty"]) == 3 * unit
    f = feed(c)
    assert int(f["stake"]) == G - 3 * unit and f["breaches"] == 1 and f["streak"] == 0
    assert credit(c, AUD) == 3 * unit and credit(c, OWNER) == 0

def test_same_miss_never_penalised_twice():
    c = setup(cadence=DAY, ts_age=DAY + 100)     # 1 missed cadence
    a1 = audit(c, gap=DAY + 1); a2 = audit(c); a3 = audit(c, AUD2)
    unit = G * 25 // 100
    assert int(a1["penalty"]) == unit and a2["penalty"] == "0" and a3["penalty"] == "0"
    assert a2["result"] == "STALE" and feed(c)["breaches"] == 1 and credit(c, AUD) == unit and credit(c, AUD2) == 0

def test_escalation_after_another_missed_cadence():
    c = setup(cadence=DAY, ts_age=DAY + 100)
    a1 = audit(c, gap=DAY + 1)
    T[0] += DAY                                   # one more full cadence passes, source still not updated
    a2 = audit(c, AUD, 0)
    unit = G * 25 // 100
    assert int(a1["penalty"]) == unit and int(a2["penalty"]) == unit and feed(c)["breaches"] == 2

def test_new_update_resets_episode():
    c = setup(cadence=DAY, ts_age=DAY + 100)
    audit(c, gap=DAY + 1)
    web[URL] = page(T[0] - 60)                    # provider updates
    a = audit(c)
    assert a["result"] == "FRESH" and feed(c)["streak"] == 1
    web[URL] = page(T[0] - 60)
    T[0] += 2 * DAY                               # silent again, same timestamp as last update -> new episode
    a = audit(c, AUD, 0)
    assert a["result"] == "STALE" and int(a["penalty"]) > 0

def test_grace_period():
    c = setup(cadence=DAY, ts_age=DAY + 1800, grace=3600)
    assert audit(c)["result"] == "FRESH"
    c = setup(cadence=DAY, ts_age=DAY + 7200, grace=3600)
    a = audit(c, gap=DAY + 1); assert a["result"] == "STALE" and int(a["penalty"]) == G * 25 // 100

def test_unreadable_audit_no_penalty():
    for bad in (RuntimeError("timeout"), "", "404: NOT_FOUND", '{"pushed_at": "2026-13-45T99:99:99Z"}'):
        c = setup(ts_age=5 * DAY); web[URL] = bad
        a = audit(c)
        f = feed(c)
        assert a["result"] == "UNREADABLE" and a["penalty"] == "0", bad
        assert int(f["stake"]) == G and f["breaches"] == 0 and f["unreadable"] == 1 and credit(c, AUD) == 0

def test_future_timestamp_is_invalid():
    c = setup(); web[URL] = page(T[0] + 10 * DAY)
    a = audit(c)
    assert a["result"] == "INVALID_FUTURE" and int(feed(c)["stake"]) == G and feed(c)["fresh"] == 0

def test_owner_cannot_audit_and_gap_enforced():
    c = setup()
    T[0] += 61; act(OWNER); raises(lambda: c.audit("F1"), "owner cannot audit")
    audit(c)
    act(AUD2); raises(lambda: c.audit("F1"), "moment ago")

def test_owner_verification_and_ranking():
    c = setup()
    for i in range(3): audit(c)
    assert feed(c)["ranked"] is False and feed(c)["reliability_bps"] == 10000   # fresh but owner not verified
    act(OWNER); c.verify_owner("F1")
    assert feed(c)["owner_verified"] is False                                   # marker absent
    web[URL] = page(T[0] - 60) + ' datapulse-owner=' + OWNER
    act(AUD); raises(lambda: c.verify_owner("F1"), "Only the feed owner")
    act(OWNER); c.verify_owner("F1")
    assert feed(c)["owner_verified"] is True and feed(c)["ranked"] is True

def test_depleted_stake_stops_audits():
    c = setup(cadence=DAY, ts_age=30 * DAY)
    audit(c, gap=3 * DAY + 1)                                                   # 3 units = 75%
    T[0] += 5 * DAY; act(AUD); c.audit("F1")                                    # more units, stake runs out
    f = feed(c)
    assert f["status"] == "DEPLETED" and int(f["stake"]) == 0
    assert credit(c, AUD) == G
    T[0] += 61; act(AUD); raises(lambda: c.audit("F1"), "cannot be audited")

def test_exit_and_withdraw():
    c = setup(); audit(c)
    act(AUD2); raises(lambda: c.request_exit("F1"), "Only the feed owner")
    act(OWNER); c.request_exit("F1"); assert feed(c)["status"] == "EXITING"
    act(OWNER); raises(lambda: c.finalize_exit("F1"), "still running")
    assert audit(c, AUD2, 61)["result"] == "FRESH"                              # audits allowed while exiting
    T[0] += 121; act(OWNER); c.finalize_exit("F1")
    assert feed(c)["status"] == "CLOSED" and credit(c, OWNER) == G
    act(OWNER); c.withdraw()
    assert transfers == [(OWNER, G)] and credit(c, OWNER) == 0
    act(OWNER); raises(lambda: c.withdraw(), "Nothing to withdraw")

def test_payout_accounting_balances():
    c = setup(cadence=DAY, ts_age=2 * DAY); audit(c, gap=2 * DAY + 1)
    cfg = J(c.get_config())
    f = feed(c)
    assert int(cfg["total_credits"]) + int(f["stake"]) == G

def test_timestamp_parsing():
    p = M["_parse_ts"]
    base = calendar.timegm((2026, 11, 28, 10, 15, 30))
    assert p("2026-11-28T10:15:30Z") == base
    assert p("2026-11-28T10:15:30") == base
    assert p("2026-11-28 10:15:30") == base
    assert p("2026-11-28T10:15:30.123456") == base
    assert p("2026-11-28T10:15:30.5Z") == base
    assert p("2026-11-28T15:45:30+05:30") == base
    assert p("2026-11-28T15:45:30+0530") == base
    assert p("2026-11-28T05:15:30-05:00") == base
    for bad in ("", "yesterday", "2026-11-28", "2026-11-28T10:15:30+5", "2026-13-28T10:15:30Z", "1999-01-01T00:00:00Z", "2026-11-28T10:15:30.Z", "2026-11-28T10:15:30junk"):
        assert p(bad) == 0, bad

def test_field_extraction():
    e = M["_extract"]
    assert e('{"a": 1, "pushed_at": "X"}', "pushed_at") == "X"
    assert e('{"pushed_at": 5, "x": {"pushed_at" : "Y"}}', "pushed_at") == "Y"
    assert e('{"pushed_at":"A\\"B"}', "pushed_at") == ""
    assert e("no json here", "pushed_at") == ""

def test_registered_while_stale_gets_one_cadence_before_first_penalty():
    c = setup(cadence=DAY, ts_age=5 * 365 * DAY)               # source already stale at registration
    a = audit(c)
    assert a["result"] == "STALE" and a["penalty"] == "0" and feed(c)["breaches"] == 0
    a = audit(c, gap=DAY)                                      # one full cadence after activation
    assert int(a["penalty"]) == G * 25 // 100 and feed(c)["breaches"] == 1

def test_audit_spam_cannot_drain_faster_than_time_passes():
    c = setup(cadence=120, ts_age=5 * 365 * DAY)
    start = T[0]
    for i in range(60):                                        # one audit every 61 s, ~1 hour
        if feed(c)["status"] != "ACTIVE": break
        audit(c)
    elapsed_units = (T[0] - start) // 120
    unit = G * 25 // 100
    assert int(feed(c)["slashed_total"]) <= unit * elapsed_units
    assert int(feed(c)["slashed_total"]) > 0

if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); n += 1; print("ok  ", name)
    print("\n%d tests passed" % n)
