# v0.2.16
# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
from genlayer import *

import json
import datetime
import calendar

# ---------------------------------------------------------------------------
# DataPulse - on-chain freshness guarantees for public datasets.
#
# 1. A provider registers a Feed: a source URL, the name of a timestamp field in
#    that source, and a cadence ("updated at least every N seconds"). They lock
#    a GEN stake behind the promise.
# 2. Validators read the live source and agree on ONE number: the epoch seconds
#    of the timestamp field. No model opinion is involved.
# 3. Anyone except the provider can audit a feed. The CONTRACT computes the age
#    and the verdict (FRESH / STALE). A stale feed loses part of its stake to
#    the auditor, once per missed cadence, never twice for the same miss, and
#    never for time before the promise existed (a feed registered while already
#    stale gets one full cadence before the first penalty).
# 4. Unreadable sources, malformed timestamps and timestamps from the future are
#    UNREADABLE / INVALID: no penalty, no reward.
# 5. A provider can prove it controls the dataset by placing
#    "datapulse-owner=<wallet>" in the source itself. Only owner-verified feeds
#    are ranked on the public leaderboard (stops reputation farming on
#    somebody else's busy repository).
# All payouts are pull-based (withdraw()); the balance is zeroed before transfer.
# ---------------------------------------------------------------------------

WEI = 10 ** 18
PAGE_LIMIT = 20000          # characters of the source the validators read
MIN_AUDIT_GAP = 60          # seconds between two audits of one feed
MAX_UNITS_PER_AUDIT = 3     # at most 3 slash units in a single audit
MAX_CADENCE = 365 * 86400
FUTURE_SKEW = 86400         # a source timestamp more than 1 day ahead is invalid
ERROR_PAGE_MARKS = (
    "404", "not found", "not_found", "access denied", "forbidden", "just a moment",
    "verify you are human", "service unavailable", "bad gateway", "internal server error",
    "rate limit",
)


def _now() -> int:
    # transaction time (same for every validator)
    try:
        raw = gl.message_raw
        dt = None
        if isinstance(raw, dict):
            dt = raw.get("datetime")
        if dt:
            s = str(dt)[:19]
            d = datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")
            return int(d.replace(tzinfo=datetime.timezone.utc).timestamp())
    except Exception:
        pass
    return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


def _clean(s: str, n: int) -> str:
    return (s or "").strip()[:n]


def _render(url: str) -> str:
    nd = getattr(gl, "nondet", None)
    if nd is not None and hasattr(nd, "web"):
        out = nd.web.render(url, mode="text")
    else:
        out = gl.get_webpage(url, mode="text")
    return str(out or "")


def _fetch(url: str):
    # (readable, text). Never raises.
    try:
        raw = _render(url)
    except Exception:
        return False, ""
    text = raw.strip()
    if len(text) < 2:
        return False, ""
    low = text.lower()
    if len(text) < 400 and any(m in low for m in ERROR_PAGE_MARKS):
        return False, ""
    return True, text[:PAGE_LIMIT]


def _extract(text: str, field: str) -> str:
    # first string value of  "field": "value"  (non-string matches are skipped)
    key = '"' + field + '"'
    i = text.find(key)
    n = len(text)
    while i != -1:
        j = i + len(key)
        while j < n and text[j] in " \t\r\n":
            j += 1
        if j < n and text[j] == ":":
            j += 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] == '"':
                k = text.find('"', j + 1)
                if k != -1:
                    v = text[j + 1:k]
                    if "\\" not in v:
                        return v
        i = text.find(key, i + 1)
    return ""


def _parse_ts(s: str) -> int:
    # ISO-8601 -> epoch seconds (UTC). 0 means "not a valid timestamp".
    s = (s or "").strip()
    if len(s) < 19 or len(s) > 40:
        return 0
    core = s[:19]
    if core[10] == " ":
        core = core[:10] + "T" + core[11:]
    try:
        d = datetime.datetime.strptime(core, "%Y-%m-%dT%H:%M:%S")
    except Exception:
        return 0
    rest = s[19:]
    if rest.startswith("."):
        k = 1
        while k < len(rest) and rest[k].isdigit():
            k += 1
        if k == 1:
            return 0
        rest = rest[k:]
    offset = 0
    if rest in ("", "Z", "z"):
        offset = 0
    elif rest[0] in "+-" and len(rest) in (5, 6):
        digits = rest[1:].replace(":", "")
        if len(digits) != 4 or not digits.isdigit():
            return 0
        offset = (int(digits[:2]) * 3600 + int(digits[2:]) * 60) * (1 if rest[0] == "+" else -1)
    else:
        return 0
    epoch = calendar.timegm(d.timetuple()) - offset
    if d.year < 2000:
        return 0
    return epoch


def _read_ts(url: str, field: str) -> str:
    # runs inside every validator; returns epoch seconds as a string, "0" if unusable
    ok, text = _fetch(url)
    if not ok:
        return "0"
    return str(_parse_ts(_extract(text, field)))


def _valid_url(u: str) -> bool:
    if not u.startswith("https://") or len(u) > 300 or len(u) < 12:
        return False
    return not any(ch in u for ch in " \t\r\n\"'<>")


def _valid_field(f: str) -> bool:
    return 1 <= len(f) <= 64 and all(c.isalnum() or c == "_" for c in f)


class DataPulse(gl.Contract):
    owner: str
    mode: str
    window: u256
    min_stake: u256
    slash_pct: u256
    grace: u256
    min_cadence: u256
    n_feeds: u256
    n_audits: u256
    n_stale: u256
    total_credits: u256
    feeds: TreeMap[str, str]
    audits: TreeMap[str, str]
    credits: TreeMap[str, u256]

    def __init__(self, mode: str, window_seconds: int, min_stake_gen: int, slash_pct: int,
                 grace_seconds: int, min_cadence_seconds: int):
        if int(window_seconds) < 60:
            raise Exception("window must be at least 60 seconds")
        if int(min_stake_gen) < 1:
            raise Exception("stake must be at least 1 GEN")
        if int(slash_pct) < 1 or int(slash_pct) > 50:
            raise Exception("slash percent must be 1-50")
        if int(grace_seconds) < 0 or int(grace_seconds) > 7 * 86400:
            raise Exception("grace must be 0-7 days")
        if int(min_cadence_seconds) < 60:
            raise Exception("minimum cadence must be at least 60 seconds")
        self.owner = gl.message.sender_address.as_hex.lower()
        self.mode = _clean(mode, 20) or "demo"
        self.window = u256(int(window_seconds))
        self.min_stake = u256(int(min_stake_gen) * WEI)
        self.slash_pct = u256(int(slash_pct))
        self.grace = u256(int(grace_seconds))
        self.min_cadence = u256(int(min_cadence_seconds))
        self.n_feeds = u256(0)
        self.n_audits = u256(0)
        self.n_stale = u256(0)
        self.total_credits = u256(0)

    # ----------------------------------------------------------- internals
    def _sender(self) -> str:
        return gl.message.sender_address.as_hex.lower()

    def _load(self, tm, key: str, what: str) -> dict:
        v = tm.get(key)
        if v is None:
            raise Exception(what + " not found")
        return json.loads(v)

    def _credit(self, addr: str, amount: int) -> None:
        if amount <= 0:
            return
        cur = int(self.credits.get(addr, u256(0)))
        self.credits[addr] = u256(cur + amount)
        self.total_credits = u256(int(self.total_credits) + amount)

    def _list(self, tm, n, prefix: str, limit: int) -> str:
        out = []
        i = int(n)
        lim = max(1, min(int(limit), 100))
        while i >= 1 and len(out) < lim:
            v = tm.get(prefix + str(i))
            if v is not None:
                out.append(json.loads(v))
            i -= 1
        return json.dumps(out)

    def _feed_view(self, f: dict) -> dict:
        done = int(f["fresh"]) + int(f["breaches"])
        f["audits_scored"] = done
        f["ranked"] = bool(f["owner_verified"]) and done >= 3 and f["status"] in ("ACTIVE", "EXITING")
        f["reliability_bps"] = (int(f["fresh"]) * 10000) // done if done > 0 else -1
        return f

    # --------------------------------------------------------------- feeds
    @gl.public.write.payable
    def register_feed(self, name: str, source_url: str, field: str, cadence_seconds: int) -> None:
        value = int(gl.message.value)
        if value < int(self.min_stake):
            raise Exception("Stake too low")
        nm = _clean(name, 80)
        if len(nm) < 2:
            raise Exception("Feed name required")
        url = _clean(source_url, 300)
        if not _valid_url(url):
            raise Exception("Source must be a plain https:// URL")
        fld = _clean(field, 64)
        if not _valid_field(fld):
            raise Exception("Field must be letters, digits or underscore")
        cad = int(cadence_seconds)
        if cad < int(self.min_cadence) or cad > MAX_CADENCE:
            raise Exception("Cadence out of range")
        n = int(self.n_feeds) + 1
        fid = "F" + str(n)
        me = self._sender()
        f = {
            "id": fid, "name": nm, "source_url": url, "field": fld, "cadence": cad,
            "owner": me, "stake": str(value), "stake0": str(value), "status": "PENDING",
            "proof": "datapulse-owner=" + me, "owner_verified": False,
            "created_at": _now(), "activated_at": 0, "exit_at": 0,
            "last_updated": 0, "last_audit_at": 0, "last_result": "", "last_age": 0,
            "fresh": 0, "breaches": 0, "unreadable": 0, "streak": 0,
            "pen_for": 0, "pen_units": 0, "slashed_total": "0", "note": "",
        }
        self.feeds[fid] = json.dumps(f)
        self.n_feeds = u256(n)

    @gl.public.write
    def activate_feed(self, feed_id: str) -> None:
        f = self._load(self.feeds, feed_id, "Feed")
        if f["owner"] != self._sender():
            raise Exception("Only the feed owner")
        if f["status"] != "PENDING":
            raise Exception("Feed is not pending")
        url, fld = f["source_url"], f["field"]

        def read() -> str:
            return _read_ts(url, fld)

        ts = int(gl.eq_principle.strict_eq(read))
        if ts <= 0:
            f["note"] = "Validators could not read a valid timestamp from the source. Check the URL and field."
        elif ts > _now() + FUTURE_SKEW:
            f["note"] = "The source timestamp is in the future. Feed not activated."
        else:
            f["status"] = "ACTIVE"
            f["activated_at"] = _now()
            f["last_updated"] = ts
            f["note"] = "Source readable, feed active"
        self.feeds[feed_id] = json.dumps(f)

    @gl.public.write
    def verify_owner(self, feed_id: str) -> None:
        f = self._load(self.feeds, feed_id, "Feed")
        if f["owner"] != self._sender():
            raise Exception("Only the feed owner")
        if f["status"] not in ("PENDING", "ACTIVE"):
            raise Exception("Cannot verify in status " + f["status"])
        url = f["source_url"]
        proof = f["proof"].lower()

        def check() -> bool:
            ok, text = _fetch(url)
            return bool(ok and proof in text.lower())

        if gl.eq_principle.strict_eq(check):
            f["owner_verified"] = True
            f["note"] = "Ownership proven: the source contains the owner marker"
        else:
            f["note"] = "Marker " + f["proof"] + " not found in the source"
        self.feeds[feed_id] = json.dumps(f)

    @gl.public.write
    def audit(self, feed_id: str) -> None:
        f = self._load(self.feeds, feed_id, "Feed")
        me = self._sender()
        if f["status"] not in ("ACTIVE", "EXITING"):
            raise Exception("Feed cannot be audited in status " + f["status"])
        if me == f["owner"]:
            raise Exception("The feed owner cannot audit its own feed")
        now = _now()
        if now - int(f["last_audit_at"]) < MIN_AUDIT_GAP:
            raise Exception("Audited a moment ago, try again shortly")
        url, fld = f["source_url"], f["field"]

        def read() -> str:
            return _read_ts(url, fld)

        ts = int(gl.eq_principle.strict_eq(read))
        cadence = int(f["cadence"])
        limit = cadence + int(self.grace)
        result, age, penalty = "", 0, 0

        if ts <= 0:
            result = "UNREADABLE"
            f["unreadable"] = int(f["unreadable"]) + 1
        elif ts > now + FUTURE_SKEW:
            result = "INVALID_FUTURE"
            f["unreadable"] = int(f["unreadable"]) + 1
        else:
            age = max(0, now - ts)
            f["last_updated"] = ts
            if age <= limit:
                result = "FRESH"
                f["fresh"] = int(f["fresh"]) + 1
                f["streak"] = int(f["streak"]) + 1
            else:
                result = "STALE"
                f["streak"] = 0
                # Misses are counted only for time the promise actually existed:
                # never more units than whole cadences elapsed since activation.
                missed_src = (age - int(self.grace)) // cadence
                missed_live = max(0, (now - int(f["activated_at"])) // cadence)
                missed = min(missed_src, missed_live)
                done = int(f["pen_units"]) if int(f["pen_for"]) == ts else 0
                units = min(max(missed - done, 0), MAX_UNITS_PER_AUDIT)
                if units > 0:
                    unit = int(f["stake0"]) * int(self.slash_pct) // 100
                    penalty = min(int(f["stake"]), unit * units)
                    if int(f["pen_for"]) != ts:
                        f["pen_for"] = ts
                        f["pen_units"] = 0
                    f["pen_units"] = int(f["pen_units"]) + units
                    f["breaches"] = int(f["breaches"]) + 1
                    f["stake"] = str(int(f["stake"]) - penalty)
                    f["slashed_total"] = str(int(f["slashed_total"]) + penalty)
                    self._credit(me, penalty)
                    self.n_stale = u256(int(self.n_stale) + 1)

        f["last_audit_at"] = now
        f["last_result"] = result
        f["last_age"] = age
        if int(f["stake"]) <= 0 and f["status"] == "ACTIVE":
            f["status"] = "DEPLETED"
            f["note"] = "Stake fully slashed. The promise is no longer backed."
        self.feeds[feed_id] = json.dumps(f)

        n = int(self.n_audits) + 1
        a = {
            "id": "A" + str(n), "feed_id": feed_id, "auditor": me, "result": result,
            "source_ts": max(ts, 0), "age": age, "cadence": cadence,
            "penalty": str(penalty), "at": now,
        }
        self.audits["A" + str(n)] = json.dumps(a)
        self.n_audits = u256(n)

    @gl.public.write
    def request_exit(self, feed_id: str) -> None:
        f = self._load(self.feeds, feed_id, "Feed")
        if f["owner"] != self._sender():
            raise Exception("Only the feed owner")
        if f["status"] == "PENDING":
            f["status"] = "CLOSED"
            self._credit(f["owner"], int(f["stake"]))
            f["stake"] = "0"
            f["note"] = "Registration cancelled, stake returned"
        elif f["status"] == "ACTIVE":
            f["status"] = "EXITING"
            f["exit_at"] = _now() + int(self.window)
            f["note"] = "Exit requested - audits still allowed until exit time"
        elif f["status"] == "DEPLETED":
            f["status"] = "CLOSED"
            f["note"] = "Closed. Nothing was left to return."
        else:
            raise Exception("Cannot exit in status " + f["status"])
        self.feeds[feed_id] = json.dumps(f)

    @gl.public.write
    def finalize_exit(self, feed_id: str) -> None:
        f = self._load(self.feeds, feed_id, "Feed")
        if f["status"] != "EXITING":
            raise Exception("Feed is not exiting")
        if _now() < int(f["exit_at"]):
            raise Exception("Exit window still running")
        f["status"] = "CLOSED"
        self._credit(f["owner"], int(f["stake"]))
        f["stake"] = "0"
        f["note"] = "Exited, remaining stake returned"
        self.feeds[feed_id] = json.dumps(f)

    # -------------------------------------------------------------- payouts
    @gl.public.write
    def withdraw(self) -> None:
        me = self._sender()
        amount = int(self.credits.get(me, u256(0)))
        if amount <= 0:
            raise Exception("Nothing to withdraw")
        self.credits[me] = u256(0)
        self.total_credits = u256(int(self.total_credits) - amount)
        gl.get_contract_at(Address(me)).emit_transfer(value=u256(amount))

    # ---------------------------------------------------------------- views
    @gl.public.view
    def get_config(self) -> str:
        return json.dumps({
            "mode": self.mode, "owner": self.owner, "window": int(self.window),
            "min_stake": str(int(self.min_stake)), "slash_pct": int(self.slash_pct),
            "grace": int(self.grace), "min_cadence": int(self.min_cadence),
            "feeds": int(self.n_feeds), "audits": int(self.n_audits), "breaches": int(self.n_stale),
            "total_credits": str(int(self.total_credits)),
        })

    @gl.public.view
    def list_feeds(self, limit: int) -> str:
        rows = json.loads(self._list(self.feeds, self.n_feeds, "F", limit))
        return json.dumps([self._feed_view(f) for f in rows])

    @gl.public.view
    def get_feed(self, feed_id: str) -> str:
        v = self.feeds.get(feed_id)
        return json.dumps(self._feed_view(json.loads(v))) if v else ""

    @gl.public.view
    def list_audits(self, limit: int) -> str:
        return self._list(self.audits, self.n_audits, "A", limit)

    @gl.public.view
    def get_audit(self, audit_id: str) -> str:
        return self.audits.get(audit_id) or ""

    @gl.public.view
    def get_credit(self, address: str) -> str:
        return str(int(self.credits.get((address or "").strip().lower(), u256(0))))
