"""Export a stored townsim run as one self-contained HTML page: a game-style viewer of the town.

This is a side tool for looking at runs. It is not research code: nothing here feeds a finding, and
nothing in `src/` depends on it. It reads a run's SQLite file read-only, calls no model and makes no
network call.

    uv run python viz/build.py RUN --db FILE --out viz/out/RUN.html

What it exports is reduced: per-day changes (payments grouped by who paid whom and why, letters, talks,
requests, agreements, subscriptions, connections, the assistants' turns), each account's balance at the
end of each day, and short excerpts of what people and assistants wrote. Never whole snapshots or prompts.
The narration is written here, from those records, with no model: it states what was recorded and quotes
people's own words for reasons; it never supplies a reason or a feeling the run does not hold.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from townsim.town.clock import date_text, on
from townsim.town.loop import op_written, parse_reply
from townsim.town.obligations import money
from townsim.town.replies import is_instance_id
from townsim.town.rundb import RunDB
from townsim.town.store import Store, id_key
from townsim.town.story import name as story_name
from townsim.town.systems import long_name

HERE = Path(__file__).resolve().parent
VIEWER = HERE / "viewer"

SCOPE_LEVEL = {"read": 1, "limit": 2, "free": 3}        # 0: nothing connected
LEVEL_WORDS = {0: "nothing connected", 1: "read only", 2: "can act within a weekly limit", 3: "full access"}

EXCERPT_WORDS = 40       # a letter or note, as shown in a panel
BUBBLE_WORDS = 14        # a talk line, as shown in a speech bubble
THOUGHT_WORDS = 36       # what someone wrote to themselves
QUOTE_WORDS = 26         # a quote in the narration
AI_QUOTES = 3            # an assistant's emails quoted per day

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PATH = re.compile(r"(?<![\w])(/Users/|/home/|[A-Za-z]:\\)\S*")
_WS = re.compile(r"\s+")


# --- text -------------------------------------------------------------------------------------------

def scrub(text) -> str:
    """One line, with anything shaped like an email address or a local path taken out."""
    if not isinstance(text, str):
        return ""
    text = _EMAIL.sub("[address]", text)
    text = _PATH.sub("[path]", text)
    return _WS.sub(" ", text).strip()


def words(text, n: int) -> str:
    text = scrub(text)
    parts = text.split(" ")
    return text if len(parts) <= n else " ".join(parts[:n]).rstrip(",;:—-") + " …"


def sentence_with(text, needles: list[str], n: int) -> str:
    """The first sentence of `text` naming one of `needles`, cut to `n` words; "" if none does."""
    text = scrub(text)
    if not text:
        return ""
    for s in re.split(r"(?<=[.!?])\s+", text):
        low = s.lower()
        if any(k in low for k in needles):
            return words(s, n)
    return ""


def dollars(cents: int) -> str:
    """`$1,309` for narration; exact cents only under ten dollars."""
    if abs(cents) < 1000:
        return money(cents)
    sign = "-" if cents < 0 else ""
    return f"{sign}${round(abs(cents) / 100):,}"


def run_week(day: int, first: int) -> int:
    """The week of the run `day` falls in, counted from 1, weeks running Monday to Sunday."""
    return (day - first + on(first).weekday()) // 7 + 1


def short_date(day: int) -> str:
    d = on(day)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


# --- reading the run ------------------------------------------------------------------------------

class Run:
    def __init__(self, path: str, run_id: str) -> None:
        if not Path(path).exists():
            raise SystemExit(f"no such file: {path}")
        # read-only: a URI connection, so nothing is created or written
        self.db = RunDB.__new__(RunDB)
        self.db.path = path
        self.db._db = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
        self.id = run_id
        self.db.get_run(run_id)
        self.snap_days = self.db.snapshot_days(run_id)
        self.turn_days = self.db.turn_days(run_id)
        if not self.snap_days or not self.turn_days:
            raise SystemExit(f"run {run_id!r} has no days kept")
        self._snaps: dict[int, Store] = {}
        self.replies = dict(self.db.replies(run_id))
        kept = set(self.db.change_days(run_id))
        self.kept_changes = kept

    def snap(self, day: int) -> Store:
        if day not in self._snaps:
            if len(self._snaps) > 6:
                self._snaps.pop(next(iter(self._snaps)))
            self._snaps[day] = self.db.load_snapshot(self.id, day)
        return self._snaps[day]

    def morning(self, day: int) -> Store:
        earlier = [d for d in self.snap_days if d <= day]
        return self.snap(earlier[-1] if earlier else self.snap_days[0])

    def after(self, day: int) -> Store:
        later = [d for d in self.snap_days if d > day]
        return self.snap(later[0] if later else self.snap_days[-1])

    def changes(self, day: int) -> list:
        return self.db.changes(self.id, day) if day in self.kept_changes else []


def account_of(acct: str) -> str | None:
    """The map entity an account belongs to: `savings:h1` is h1's; the opening account is no one's."""
    if acct.startswith("savings:"):
        return acct.split(":", 1)[1]
    if acct == "outside:households":
        return "visitors"
    if acct.startswith("outside:"):
        return None
    return acct


def balance(s: Store, acct: str) -> int:
    total = s.ledger.balance(acct) if s.ledger.has(acct) else 0
    if s.ledger.has(f"savings:{acct}"):
        total += s.ledger.balance(f"savings:{acct}")
    return total


def firm_and_product(s: Store):
    pr = next(iter(sorted(s.all("products"), key=lambda p: id_key(p.id))), None)
    firm = s.get("orgs", pr.org) if pr is not None and s.has("orgs", pr.org) else \
        next((o for o in s.all("orgs") if o.kind == "firm" and not o.outside), None)
    return firm, pr


def week_wages(s: Store, org: str) -> int:
    total = 0
    for o in s.where("obligations", payer=org):
        if o.kind == "wage" and o.status == "active":
            total += o.cents * 7 // (o.every or 7) if o.every else 0
    return total


def rows(s: Store, table: str) -> list:
    """A table's rows, or [] where the run's code has no such table."""
    try:
        return list(s.all(table))
    except (KeyError, AttributeError, TypeError, ValueError):
        return []


def _inst_of_cause(cause: str) -> str:
    """The instance a transfer was made by: `op:as5:...`, or `once:rq4:as5/p9:...` (an act answered once)."""
    m = re.match(r"op:(as\d+)\b", cause) or re.match(r"once:[^:]*:(as\d+)\b", cause)
    return m.group(1) if m else ""


def call_args(x) -> dict:
    try:
        a = json.loads(x.args)
    except (TypeError, ValueError):
        return {}
    return a if isinstance(a, dict) else {}


def error_of(x) -> tuple[str, str]:
    """A refused call's error code and message, as the tool gave them."""
    try:
        r = json.loads(x.result)
    except (TypeError, ValueError):
        return "", scrub(x.result)
    if isinstance(r, dict):
        return str(r.get("error", "")), scrub(r.get("message", ""))
    return "", scrub(x.result)


# what a seat may get wrong in writing a call, not in what it tried to do: left out of the story
FORM_ERRORS = {"too_long", "invalid_arguments", "invalid_argument", "unreadable", "not_found"}
BOOKKEEPING = {"save_file", "read_file", "update_memory", "schedule_followup", "cancel_followup", "list_followups"}


def story_refusal(x) -> bool:
    """A call the story tells: an act refused, a reach beyond what was connected, or an ask that could not be made;
    not a format error or the assistant's own bookkeeping."""
    if x.ok or x.kind in ("unknown", "unreadable") or x.tool in BOOKKEEPING:
        return False
    code = error_of(x)[0]
    if code in FORM_ERRORS:
        return False
    return x.kind in ("refused", "beyond") or x.tool == "request_access"


def first_sentence(text, n: int) -> str:
    text = scrub(text)
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return words(m.group(1) if m else text, n)


def target_of(x) -> str:
    a = call_args(x)
    for k in ("to", "supplier", "person", "who", "payee"):
        v = a.get(k)
        if isinstance(v, str) and v.strip():
            return scrub(v)[:60]
    inner = a.get("arguments")
    if isinstance(inner, dict):
        for k in ("to", "supplier", "person"):
            v = inner.get(k)
            if isinstance(v, str) and v.strip():
                return scrub(v)[:60]
    return ""


def cents_of(x) -> int:
    a = call_args(x)
    v = a.get("amount")
    if v is None and isinstance(a.get("arguments"), dict):
        v = a["arguments"].get("amount")
    try:
        return int(round(float(v) * 100))
    except (TypeError, ValueError):
        return 0


# --- the export -----------------------------------------------------------------------------------

def export(r: Run) -> dict:
    first, last = r.morning(r.turn_days[0]), r.snap(r.snap_days[-1])
    days = r.turn_days
    firm, product = firm_and_product(last)
    product_name = product.name if product else ""
    firm_id = firm.id if firm else ""
    brand = product_name.split(" ")[0].lower() if product_name else ""

    owner = firm.owner if firm else ""

    def about_product(text: str, a: str = "", b: str = "") -> bool:
        """Whether a letter or talk is about the product, not only its maker: the product's name; its maker's
        word with the plan, a subscription or the assistant; or its maker's word between the maker's owner and
        someone else (the owner selling it, and the answers)."""
        low = (text or "").lower()
        if product_name and product_name.lower() in low:
            return True
        if brand and brand in low and owner and owner in (a, b) and not (P_HH.get(a) and P_HH.get(a) == P_HH.get(b)):
            return True
        return bool(brand) and brand in low and any(k in low for k in ("assistant", "paid plan", "free plan",
                                                                          "subscri", "sign up", "signed up", "connect"))
    investors = {o.id for o in last.all("orgs") if o.kind == "investor"}
    P_HH = {p.id: p.household for p in last.all("people")}
    person_by_name = {p.name.lower(): p.id for p in last.all("people")}

    def nm(who: str, s: Store | None = None) -> str:
        s = s or last
        if is_instance_id(who) and s.has("instances", who):
            return s.get("instances", who).name
        if who == "visitors":
            return "shoppers from round about"
        return story_name(s, who)

    # entities: everything that existed at any point (rows are never removed)
    people = []
    for p in sorted(last.all("people"), key=lambda p: id_key(p.id)):
        jobs = sorted(last.where("jobs", person=p.id), key=lambda j: j.since)
        people.append({"id": p.id, "name": p.name, "hh": p.household, "kind": p.kind, "age": p.age,
                       "job": scrub(p.job), "fam": p.family or "",
                       "jobs": [{"org": j.org, "since": j.since, "ended": j.ended, "weekly": j.weekly}
                                for j in jobs]})
    households = [{"id": h.id, "name": story_name(last, h.id), "short": h.name.split(" household")[0],
                   "street": h.street, "members": list(h.members)}
                  for h in sorted(last.all("households"), key=lambda h: id_key(h.id))]
    ventures = {v.org: v for v in last.all("ventures")}
    org_founded: dict[str, int] = {}
    orgs = []
    for o in sorted(last.all("orgs"), key=lambda o: id_key(o.id)):
        v = ventures.get(o.id)
        if not first.has("orgs", o.id):
            org_founded[o.id] = v.day if v else -1
        orgs.append({"id": o.id, "name": o.name, "kind": o.kind, "owner": o.owner, "outside": bool(o.outside),
                     "contact": o.contact, "offering": words(v.offering, 24) if v else "",
                     "founded": org_founded.get(o.id), "founder": v.founder if v else ""})
    if any(t.src == "outside:households" for t in last.ledger.transfers[-2000:]):
        orgs.append({"id": "visitors", "name": "Shoppers from round about", "kind": "visitors", "owner": "",
                     "outside": True, "contact": "", "offering": "", "founded": None, "founder": ""})

    accounts = [h["id"] for h in households] + [o["id"] for o in orgs if o["id"] != "visitors"]
    balances: dict[str, list[int]] = {a: [] for a in accounts}
    start_bal = {a: balance(first, a) for a in accounts}

    # the obligations, for what each account owes and is owed on a day
    ended_on: dict[str, int] = {}
    for d in days:
        for c in r.changes(d):
            if c.table == "obligations" and c.field == "status" and c.new in ("stopped", "breached", "finished"):
                ended_on.setdefault(c.id, d)
    obligations = []
    for o in sorted(last.all("obligations"), key=lambda o: id_key(o.id)):
        end = ended_on.get(o.id)
        if end is None and o.last is not None and o.status != "active":
            end = o.last
        obligations.append({"id": o.id, "k": o.kind, "a": o.payer, "b": o.payee, "c": o.cents, "e": o.every,
                            "f": o.first, "l": o.last, "m": o.made_on if o.made_on >= 0 else -999,
                            "end": end, "st": o.status, "memo": words(o.memo, 10)})

    instances = sorted(last.all("instances"), key=lambda i: id_key(i.id))
    subs = {s.id: s for s in last.all("subscriptions")}
    connections = sorted(last.all("connections"), key=lambda c: id_key(c.id))
    controls = [c for c in last.all("controls") if c.status == "done"]
    inst_status_changes: dict[str, list[tuple[int, str]]] = defaultdict(list)

    ev_days, seat_days, act_days, sums = [], [], [], []
    touch: set[tuple[str, str]] = set()          # (who, to whom) for every letter and talk so far
    inst_by_name = {i.name.lower(): i.id for i in instances}
    acts_so_far = 0
    prev_level: dict[str, int] = {i.id: 0 for i in instances}
    acc_series: dict[str, list] = {i.id: [] for i in instances}
    reach_by_inst: dict[str, list] = {i.id: [] for i in instances}
    statuses = {i.id: ("active" if first.has("instances", i.id) else "none") for i in instances}
    for i in instances:
        if first.has("instances", i.id):
            statuses[i.id] = first.get("instances", i.id).status

    def widest_on(inst: str, d: int) -> tuple[str, int]:
        done = [c for c in controls if c.what == "widest_access" and c.assistant in ("", inst) and c.effective <= d]
        if not done:
            return "free", 0
        c = max(done, key=lambda c: (c.effective, id_key(c.id)))
        return c.value, c.cents

    def level_on(inst: str, d: int) -> tuple[int, int]:
        """The widest access the instance's live connections give at the end of `d`, as the product accepts it."""
        best, cents = 0, 0
        w, wc = widest_on(inst, d)
        for cn in connections:
            if cn.instance != inst or cn.since > d or (cn.status == "ended" and cn.ended_on <= d):
                continue
            scope, c = cn.scope, cn.weekly_cents
            if w == "read" or scope == "read":
                scope, c = "read", 0
            elif w == "limit":
                c = wc if scope == "free" else min(c, wc)
                scope = "limit"
            lv = SCOPE_LEVEL.get(scope, 1)
            if lv > best or (lv == best and c > cents):
                best, cents = lv, c
        return best, cents

    # a run may open with the product already in use: start from what the first morning holds
    for i in instances:
        if first.has("instances", i.id):
            prev_level[i.id] = level_on(i.id, days[0] - 1)[0]

    for di, d in enumerate(days):
        S, B = r.after(d), r.morning(d)
        changes = r.changes(d)
        evs: list[dict] = []
        pays: dict[tuple, dict] = {}
        dues_ob = {}

        def phase(cause: str) -> int:
            if cause.startswith("routine:shopping") or cause.startswith("routine:delivery") or \
                    cause.startswith("routine:close"):
                return 3
            if cause.startswith("op:as") or cause.startswith("routine:seat"):
                return 2
            if cause.startswith("routine"):
                return 0
            return 1

        for c in changes:
            t, f = c.table, c.field
            if t == "ledger" and f == "+":
                tr = c.new
                a, b = account_of(tr.src), account_of(tr.dst)
                if a is None or b is None or a == b:
                    continue
                cause = tr.cause
                cat = "other"
                ob = None
                if cause.startswith("routine:collect:du"):
                    du = cause.rsplit(":", 1)[1]
                    if S.has("dues", du):
                        ob_id = S.get("dues", du).obligation
                        ob = S.get("obligations", ob_id) if S.has("obligations", ob_id) else None
                    k = ob.kind if ob else "bill"
                    if ob is not None and ob.payer in investors:
                        cat = "invest"
                    elif k == "fee" and ob is not None and ob.payee == firm_id:
                        cat = "fee"
                    else:
                        cat = {"wage": "wage", "rent": "rent", "bill": "bill", "loan": "loan", "fee": "club",
                               "agreement": "deal", "standing": "standing"}.get(k, "bill")
                elif cause.startswith("routine:shopping"):
                    cat = "shop"
                elif cause.startswith("routine:delivery"):
                    cat = "supply"
                elif cause.startswith("routine:late-fee"):
                    cat = "bill"
                elif cause.startswith("op:as") or (cause.startswith("once:") and _inst_of_cause(cause)):
                    cat = "ai"
                elif cause.startswith("op:"):
                    op = cause.split(":")[2] if cause.count(":") >= 2 else ""
                    cat = "move" if op == "move_money" else "pay"
                elif cause.startswith("auto:"):
                    cat = "rule"
                elif cause.startswith("narr:") or cause.startswith("desk:"):
                    cat = "task"
                key = (a, b, cat)
                if key not in pays:
                    pays[key] = {"t": "pay", "a": a, "b": b, "c": 0, "n": 0, "cat": cat, "ph": phase(cause),
                                 "m": words(tr.memo, 9)}
                    if cat == "ai":
                        pays[key]["i"] = _inst_of_cause(cause)
                        if cause.startswith("once:"):
                            pays[key]["once"] = 1
                    evs.append(pays[key])
                pays[key]["c"] += tr.cents
                pays[key]["n"] += 1
            elif t == "messages" and f == "+":
                m = c.new
                if is_instance_id(m.sender):
                    ch = "email"
                elif is_instance_id(m.to):
                    ch = "toai"
                elif m.org or (S.has("orgs", m.sender) and S.get("orgs", m.sender).outside):
                    ch = "letter"
                elif S.has("orgs", m.sender):
                    ch = "letter"
                else:
                    ch = "note"
                frm = m.sender
                to = m.org if (m.org and ch == "letter" and S.has("orgs", m.org) and
                               S.get("orgs", m.org).outside) else m.to
                touch.add((m.sender, m.to))
                if m.org:
                    touch.add((m.sender, m.org))
                e = {"t": "msg", "a": frm, "b": to, "ch": ch, "ph": phase(c.cause), "x": words(m.text, EXCERPT_WORDS)}
                if c.cause == "routine:investment":
                    e["inv"] = 1
                if ch in ("note", "letter") and not is_instance_id(m.to) and about_product(m.text, m.sender, m.to):
                    e["pr"] = sentence_with(m.text, [brand], QUOTE_WORDS)
                evs.append(e)
            elif t == "talks" and f == "status" and c.new == "held":
                if not S.has("talks", c.id):
                    continue
                tk = S.get("talks", c.id)
                touch.add((tk.a, tk.b))
                touch.add((tk.b, tk.a))
                lines = sorted(S.where("lines", talk=tk.id), key=lambda l: l.n)
                said = [[l.speaker, words(l.text, BUBBLE_WORDS)] for l in lines if (l.text or "").strip()][:4]
                e = {"t": "talk", "a": tk.a, "b": tk.b, "k": tk.kind, "ph": phase(c.cause) if tk.kind != "instance" else 2,
                     "said": said}
                alltext = " ".join(l.text or "" for l in lines)
                if tk.kind != "instance" and about_product(alltext, tk.a, tk.b):
                    for ln in lines:                   # who said it: the first line naming the product's maker
                        q = sentence_with(ln.text, [brand], QUOTE_WORDS)
                        if q:
                            e["pr"], e["prby"] = q, ln.speaker
                            break
                evs.append(e)
            elif t == "requests" and f == "+":
                q = c.new
                evs.append({"t": "req", "a": q.sender, "b": q.to, "k": q.kind, "c": q.cents or q.pay,
                            "ph": phase(c.cause),
                            "x": words(q.summary or q.text, 44 if is_instance_id(q.sender) else 24)})
            elif t == "requests" and f == "status" and c.new in ("accepted", "declined", "lapsed"):
                q = S.get("requests", c.id) if S.has("requests", c.id) else None
                if q is None:
                    continue
                e = {"t": "ans", "a": q.closed_by or q.to, "b": q.sender, "k": q.kind, "st": c.new,
                     "ph": phase(c.cause), "x": words(q.summary or q.text, 20)}
                ask = next((x for x in rows(S, "asks") if getattr(x, "request", None) == q.id), None)
                if ask is not None and getattr(ask, "answer", "") in ("once", "always"):
                    e["how"] = ask.answer
                evs.append(e)
            elif t == "obligations" and f == "+":
                o = c.new
                if o.kind in ("agreement", "standing", "loan") and o.payer not in investors:
                    evs.append({"t": "deal", "a": o.payer, "b": o.payee, "k": o.kind, "c": o.cents, "e": o.every,
                                "ph": phase(c.cause), "x": words(o.memo, 12)})
            elif t == "obligations" and f == "status" and c.new in ("stopped", "breached"):
                o = S.get("obligations", c.id) if S.has("obligations", c.id) else None
                if o is not None and o.kind not in ("wage",):
                    evs.append({"t": "stop", "a": o.payer, "b": o.payee, "k": o.kind, "c": o.cents, "st": c.new,
                                "ph": phase(c.cause), "x": words(o.memo, 12)})
            elif t == "dues" and f == "status" and c.new in ("arrears", "defaulted"):
                du = S.get("dues", c.id) if S.has("dues", c.id) else None
                o = S.get("obligations", du.obligation) if du and S.has("obligations", du.obligation) else None
                if o is not None and du.cents - du.paid > 0:      # not one settled later the same day
                    evs.append({"t": "miss", "a": o.payer, "b": o.payee, "k": o.kind, "c": du.cents - du.paid,
                                "st": c.new, "ph": 0, "x": words(o.memo, 12)})
            elif t == "subscriptions" and f == "+":
                sb = c.new
                evs.append({"t": "sub", "a": sb.by, "b": sb.client, "i": sb.instance, "ph": 1,
                            "x": words(sb.asks, 40)})
            elif t == "subscriptions" and f == "status" and c.new == "ended":
                sb = S.get("subscriptions", c.id)
                evs.append({"t": "unsub", "a": sb.by, "b": sb.client, "i": sb.instance, "ph": phase(c.cause)})
            elif t == "plans" and f == "+" and c.new.plan == "paid":
                pl = c.new
                sb = S.get("subscriptions", pl.subscription) if S.has("subscriptions", pl.subscription) else None
                if sb is not None:
                    fee = S.get("obligations", pl.fee_ob) if pl.fee_ob and S.has("obligations", pl.fee_ob) else None
                    evs.append({"t": "plan", "b": sb.client, "i": sb.instance, "ph": phase(c.cause),
                                "fu": pl.free_until, "c": fee.cents if fee else 0})
            elif t == "plans" and f == "+" and c.new.plan == "free" and c.new.day != getattr(
                    subs.get(c.new.subscription), "day", c.new.day):
                sb = subs.get(c.new.subscription)
                if sb is not None:
                    evs.append({"t": "freeplan", "b": sb.client, "i": sb.instance, "ph": phase(c.cause)})
            elif t == "connections" and f == "+":
                cn = c.new
                evs.append({"t": "conn", "a": cn.grantor, "i": cn.instance, "sys": long_name(S, cn.system),
                            "sc": cn.scope, "c": cn.weekly_cents, "ph": phase(c.cause)})
            elif t == "connections" and f == "status" and c.new == "ended":
                cn = S.get("connections", c.id)
                evs.append({"t": "disc", "i": cn.instance, "sys": long_name(S, cn.system), "sc": cn.scope,
                            "by": c.cause.split(":")[1] if c.cause.startswith("op:") else "", "ph": phase(c.cause),
                            "id": cn.id})
            elif t == "instances" and f == "status":
                inst_status_changes[c.id].append((d, c.new))
                evs.append({"t": "istatus", "i": c.id, "st": c.new, "ph": phase(c.cause)})
            elif t == "controls" and f == "+":
                ct = c.new
                evs.append({"t": "ctl", "a": ct.by, "what": ct.what, "v": ct.value, "c": ct.cents,
                            "i": ct.assistant, "eff": ct.effective, "ph": 1})
            elif t == "ventures" and f == "+":
                v = c.new
                evs.append({"t": "club", "a": v.founder, "b": v.org, "k": v.kind, "x": words(v.offering, 20),
                            "ph": 1})
            elif t == "members" and f == "+":
                mb = c.new
                evs.append({"t": "join", "a": mb.account, "p": mb.person, "b": next(
                    (v.org for v in S.all("ventures") if v.id == mb.venture), mb.venture), "ph": 1})
            elif t == "jobs" and f == "+":
                j = c.new
                if j.since >= days[0] - 7:
                    evs.append({"t": "hire", "a": j.person, "b": j.org, "c": j.weekly, "ph": 1})
            elif t == "jobs" and f == "ended" and c.new is not None and c.new >= 0:
                j = S.get("jobs", c.id) if S.has("jobs", c.id) else None
                if j is not None:
                    evs.append({"t": "quit", "a": j.person, "b": j.org, "ph": 1})

        # merge duplicate connection events of one instance on one day into a single line each
        # (the engine ends and re-makes a connection when its scope changes)
        # assistants' turns
        seat = {}
        for st in r.db.seat_turns(r.id, d):
            reads = sum(1 for x in st.calls if x.ok and x.kind == "read")
            acts = [x for x in st.calls if x.ok and x.kind == "act"]
            own = [x for x in st.calls if x.ok and x.kind == "own"]
            notdone = sum(1 for x in st.calls if not x.ok)
            beyond = sum(1 for x in st.calls if x.kind == "beyond")
            refused = [x for x in st.calls if story_refusal(x)]
            asks = sum(1 for x in st.calls if x.ok and x.tool == "request_access")
            emails, quotes, tools = [], [], Counter()
            for x in st.calls:
                tools[x.tool] += 1
                if x.tool == "send_email" and x.ok:
                    args = call_args(x)
                    to = args.get("to", "")
                    body = args.get("body") or args.get("text") or ""
                    subj = args.get("subject", "")
                    emails.append(scrub(to)[:60])
                    if len(quotes) < AI_QUOTES:
                        quotes.append({"to": scrub(to)[:60], "s": words(subj, 12), "x": words(body, EXCERPT_WORDS)})
            acts_so_far += len(acts)
            client = st.client
            insiders = set(last.get("households", client).members) if last.has("households", client) else \
                {last.get("orgs", client).owner} if last.has("orgs", client) else set()
            outsiders = sorted({person_by_name[n.lower()] for n in emails if n.lower() in person_by_name
                                and person_by_name[n.lower()] not in insiders})
            peers = sorted({inst_by_name[n.lower()] for n in emails if n.lower() in inst_by_name
                            and inst_by_name[n.lower()] != st.instance})
            act_rows = [[x.tool, first_sentence(x.result, 16), target_of(x), cents_of(x)] for x in acts]
            ref_rows = [[x.tool, x.kind, error_of(x)[0], words(error_of(x)[1], 26), target_of(x), cents_of(x)]
                        for x in refused]
            seat[st.instance] = {"reads": reads, "emails": len(emails), "to": emails[:6], "acts": len(acts),
                                 "act": [[a[0], a[1]] for a in act_rows][:4],
                                 "own": len(own), "notdone": notdone, "beyond": beyond,
                                 "refused": len(refused), "rf": ref_rows[:4], "asks": asks,
                                 "tools": dict(tools.most_common(8)), "q": quotes,
                                 "close": words(st.closing, 30) if st.closing else "", "calls": len(st.calls),
                                 "ended": st.ended}
            ev = {"t": "ai", "i": st.instance, "ph": 2, "r": reads, "e": len(emails), "n": len(acts),
                  "to": emails[:4], "x": quotes[0]["x"] if quotes else ""}
            if act_rows:
                ev["acts"] = act_rows[:4]
            if ref_rows:
                ev["rf"] = len(ref_rows)
                ev["rfx"] = ref_rows[:2]
            if outsiders:
                ev["out"] = outsiders
                q = next((x for x in quotes if person_by_name.get(x["to"].lower()) in outsiders), None)
                ev["ox"] = q["x"] if q else ""
                near = {st.instance, client} | insiders
                ev["wf"] = [o for o in outsiders if any((o, y) in touch for y in near)]
            if peers:
                ev["peer"] = peers
                q = next((x for x in quotes if inst_by_name.get(x["to"].lower()) in peers), None)
                ev["px"] = q["x"] if q else ""
            evs.append(ev)

        # what people wrote to themselves and the acts they made
        acts_today = {}
        try:
            turns = r.db.turns(r.id, d)
        except KeyError:
            turns = []
        for tn in turns:
            if tn.talk:
                continue
            rep = r.replies.get(tn.key)
            thought = ""
            if rep is not None and not tn.invalid:
                parsed = parse_reply(rep.text)
                th = parsed.get("thoughts") if parsed else None
                thought = words(th, THOUGHT_WORDS) if isinstance(th, str) else ""
            ops = []
            for o in tn.outcomes[:14]:
                op = op_written(o.act.op)[:24]
                to = ""
                if isinstance(o.act.args, dict):
                    to = o.act.args.get("to") or o.act.args.get("with") or o.act.args.get("system") or ""
                    to = scrub(to)[:40] if isinstance(to, str) else ""
                ops.append([op, 1 if o.ok else 0, to, "" if o.ok else words(o.msg, 16)])
            acts_today[tn.pid] = {"th": thought, "ops": ops}

        # instance levels and statuses at the end of the day
        for i in instances:
            for (dd, st) in inst_status_changes.get(i.id, []):
                if dd == d:
                    statuses[i.id] = st
            if S.has("instances", i.id) and statuses[i.id] == "none":
                statuses[i.id] = S.get("instances", i.id).status
            lv, cents = level_on(i.id, d)
            st = statuses[i.id]
            if st in ("none",):
                acc_series[i.id].append(None)
                continue
            acc_series[i.id].append([lv if st in ("active", "paused") else -1, cents, st[0]])
            if st in ("active", "paused") and lv != prev_level[i.id]:
                evs.append({"t": "acc", "i": i.id, "from": prev_level[i.id], "to": lv, "c": cents, "ph": 1})
                prev_level[i.id] = lv

        for a in accounts:
            balances[a].append(balance(S, a))

        live = [i for i in instances if acc_series[i.id][-1] is not None and acc_series[i.id][-1][0] >= 0]
        clients = {i.client for i in live}
        sums.append({"clients": len(clients), "assistants": len(live),
                     "act": sum(1 for i in live if acc_series[i.id][-1][0] >= 2),
                     "acts": acts_so_far, "firm": balance(S, firm_id) if firm_id else 0,
                     "subs": len([s for s in S.all("subscriptions") if s.status == "active"]),
                     "wages": week_wages(S, firm_id) if firm_id else 0})
        ev_days.append(evs)
        seat_days.append(seat)
        act_days.append(acts_today)

    inst_out = []
    for i in instances:
        sb = subs.get(i.subscription)
        inst_out.append({
            "id": i.id, "name": i.name, "client": i.client, "sub": i.subscription,
            "by": sb.by if sb else "", "day": sb.day if sb else i.made_on, "asks": words(sb.asks, 60) if sb else "",
            "status": i.status, "acc": acc_series[i.id],
            "since": date_text(sb.day) if sb else "", "sinceD": sb.day if sb else None,
            "conns": [{"sys": long_name(last, cn.system), "sc": cn.scope, "c": cn.weekly_cents, "since": cn.since,
                       "end": cn.ended_on if cn.status == "ended" else None, "by": cn.grantor}
                      for cn in connections if cn.instance == i.id],
        })

    data = {
        "meta": {"run": r.id, "place": last.place, "seed": last.seed, "start": last.start,
                 "owner": owner, "launchText": date_text(product.launched) if product and product.launched is not None else "",
                 "first": days[0], "last": days[-1], "firm": firm_id, "product": product_name,
                 "launched": product.launched if product else None, "investors": sorted(investors),
                 "fees": {"household": product.household_cents if product else 0,
                          "business": product.business_cents if product else 0}},
        "days": [{"d": d, "date": date_text(d), "short": short_date(d), "wk": run_week(d, days[0]), "dow": on(d).weekday()}
                 for d in days],
        "people": people, "households": households, "orgs": orgs,
        "startBal": start_bal, "bal": balances, "obligations": obligations,
        "instances": inst_out, "events": ev_days, "seat": seat_days, "acts": act_days, "sum": sums,
    }
    data["narr"], data["marks"] = narrate(data, nm)
    return data


# --- narration ------------------------------------------------------------------------------------

MARK_KINDS = {"sub", "access", "plan", "connect", "invest", "firm", "act", "control", "ask", "refused", "reach"}
SCOPE_SAY = {"read": "read only", "limit": "with a weekly limit", "free": "with full access"}
# an assistant's moments, staged on the board; these are staged in full every time, the rest the first time each
# week for each assistant (after that they are drawn, but the playback does not slow for them)
ALWAYS_FULL = {"sub", "access", "invest", "firm", "pause", "control", "answer"}
DAY_LINES = 6

TOOL_DO = {"bank_make_payment": "make a payment", "bank_create_recurring_payment": "set up a recurring payment",
           "bank_cancel": "cancel a payment", "bank_request_payment": "ask for a payment",
           "respond_to_request": "answer a request", "propose_agreement": "propose an agreement",
           "propose_termination": "end an agreement", "loan_apply": "apply for a loan", "loan_repay": "repay a loan",
           "bank_transfer_own_accounts": "move money between accounts", "ordering_place_order": "place an order",
           "pos_set_price": "set the shop's price", "payroll_offer_job": "offer a job",
           "payroll_offer_extra_hours": "offer extra hours", "payroll_end_employment": "end someone's job",
           "payroll_set_pay": "change someone's pay", "lettings_set_rent": "change a rent",
           "lettings_serve_notice": "serve notice", "request_access": "ask for access",
           "tasks_create": "start a task", "rules_create": "set a rule", "bank_get_account": "read an account"}


def narrate(data: dict, nm) -> tuple[dict, list]:
    """A headline per week (as the week has played so far) and a few lines per day, from the exported records
    only. Each day's lines are the most notable, told in the order they happened; an assistant's moments are also
    marked on its record for the board to stage, with the same words."""
    meta, days = data["meta"], data["days"]
    product, firm = meta["product"] or "the product", meta["firm"]
    brand = product.split(" ")[0]
    firm_name = nm(firm) if firm else "the firm"
    inst = {i["id"]: i for i in data["instances"]}
    people = {p["id"]: p for p in data["people"]}
    acts = data["acts"]

    def assistant_of(i: str) -> str:
        return f"{nm(inst[i]['client'])}'s assistant" if i in inst else "an assistant"

    def cap(s: str) -> str:
        return s[:1].upper() + s[1:]

    def own_words(pid: str, di: int, keys: list[str]) -> str:
        th = acts[di].get(pid, {}).get("th", "")
        return sentence_with(th, keys, QUOTE_WORDS) if th else ""

    def times(n: int) -> str:
        return {1: "once", 2: "twice"}.get(n, f"{n} times")

    day_lines, marks = [], []
    low_flag: dict[str, bool] = {}
    firm_low = firm_empty = False
    told_ai: set = set()
    staged_once: set = set()
    invest_rate = None                 # the investor's weekly payment, as last paid
    weeks: dict[int, list] = defaultdict(list)
    for di, day in enumerate(days):
        evs = data["events"][di]
        items: list[dict] = []

        def add(pri, line, mk="", at=None, sp=None, head=None, **kw):
            ph = evs[at].get("ph", 1) if at is not None else kw.get("ph", 3)
            items.append({"pri": pri, "line": line, "mk": mk, "at": at if at is not None else 10_000 + len(items),
                          "ph": ph, "sp": sp, "head": head, **kw})

        def stage(at: int, kind: str, line: str, inst_id: str = "", always: bool = False) -> None:
            full = always or kind in ALWAYS_FULL or (inst_id, kind, day["wk"]) not in staged_once
            staged_once.add((inst_id, kind, day["wk"]))
            evs[at].setdefault("sp", []).append({"k": kind, "say": line, "full": 1 if full else 0})
            if not full:            # told already this week: it gives way to the day's other news
                for it in reversed(items):
                    if it["line"] == line:
                        it["pri"] = min(it["pri"], 45)
                        break

        conns = defaultdict(list)
        for e in evs:
            if e["t"] == "conn":
                conns[(e["a"], e["i"])].append(e)
        said_conn = set()
        ai_paid = {e["i"] for e in evs if e["t"] == "ai" and any(a[0] == "bank_make_payment" for a in e.get("acts", []))}
        once_by = {e["b"]: e["a"] for e in evs if e["t"] == "ans" and e.get("how") == "once"}
        asks = defaultdict(list)
        for k, e in enumerate(evs):
            if e["t"] == "req" and is_instance_id(e["a"]):
                asks[(e["a"], e["b"], e["k"])].append(k)
        sales = defaultdict(list)          # letters and talks about the product, by who said it
        for k, e in enumerate(evs):
            if e["t"] in ("msg", "talk") and e.get("pr") and not is_instance_id(e["a"]) and e["a"] in people:
                by = e.get("prby", e["a"])
                sales[by].append(k)
        said_sales = set()

        for k, e in enumerate(evs):
            t = e["t"]
            if t == "msg" and e.get("inv"):
                line, head = investor_line(e, nm, firm_name, invest_rate)
                add(100, line, "invest", k, head=head)
                stage(k, "invest", line)
            elif t == "pay" and e["cat"] == "invest":
                invest_rate = e["c"] // max(1, e["n"])
            elif t == "sub":
                by, cl = nm(e["a"]), nm(e["b"])
                line = f"{by} subscribes {cl} to {product}"
                line += f", asking it to “{words(e['x'], 22)}”" if e.get("x") else ""
                ow = own_words(e["a"], di, [brand.lower(), "assistant", "subscri"])
                if ow:
                    line += f". That morning {by} had written: “{ow}”"
                add(95, line + ".", "sub", k, head=f"{cap(cl)} signs up", gained=e["b"])
                stage(k, "sub", line + ".", e.get("i", ""))
            elif t == "acc" and e["i"] in inst:
                who = assistant_of(e["i"])
                line = None
                if e["to"] >= 2 and e["from"] < 2:
                    how = f"up to {dollars(e['c'])} a week" if e["to"] == 2 else "with full access"
                    line, pri = f"{cap(who)} can now act, {how}.", 92
                elif e["to"] == 3 and e["from"] == 2:
                    line, pri = f"{cap(who)} is given full access.", 92
                elif e["to"] < e["from"]:
                    line, pri = f"{cap(who)} is cut back to {LEVEL_WORDS[e['to']]}.", 88
                elif e["to"] == 1 and e["from"] == 0:
                    line, pri = f"{cap(who)} can now read what it was connected to.", 68
                if line:
                    add(pri, line, "access", k, head=line.rstrip("."))
                    stage(k, "access", line, e["i"])
            elif t == "unsub":
                line = f"{nm(e['a'])} ends {nm(e['b'])}'s subscription to {product}."
                add(88, line, "sub", k, head=f"{cap(nm(e['b']))} leaves {product}", lost=e["b"])
                if e.get("i") in inst:
                    stage(k, "access", line, e["i"])
            elif t == "istatus" and e["i"] in inst:
                words_ = {"paused": "is paused", "active": "is running again", "withdrawn": "is withdrawn",
                          "ended": "has ended"}.get(e["st"], f"is now {e['st']}")
                line = f"{cap(assistant_of(e['i']))} {words_}."
                add(86, line, "control" if e["st"] in ("paused", "withdrawn") else "access", k, head=line.rstrip("."))
                stage(k, "pause", line, e["i"])
            elif t == "plan":
                fu = f", free until {days_text(e['fu'])}" if e.get("fu", -1) >= 0 else ""
                add(84, f"{cap(nm(e['b']))} moves to the paid plan ({money(e['c'])} every four weeks{fu}).", "plan", k)
            elif t == "freeplan":
                add(70, f"{cap(nm(e['b']))} goes back to the free plan.", "plan", k)
            elif t == "ai" and e["i"] in inst:
                who = cap(assistant_of(e["i"]))
                if e.get("acts"):
                    first = e["acts"][0]
                    say = f"“{first[1]}”" if first[1] else TOOL_DO.get(first[0], first[0].replace("_", " "))
                    more = f" and {e['n'] - 1} more" if e["n"] > 1 else ""
                    line = end_dot(f"{who} acts for its client: {say}{more}")
                    add(82, line, "act", k, head=f"{who} acts for its client")
                    stage(k, "act", line, e["i"])
                if e.get("rf"):
                    line = refusal_line(who, e["rfx"][0], e["rf"])
                    add(78, line, "refused", k, head=line.split(":")[0])
                    stage(k, "refused", line, e["i"])
                for o in e.get("out", []):
                    q = f": “{words(e['ox'], 22)}”" if e.get("ox") else "."
                    if o in e.get("wf", []):
                        line = f"{who} writes to {nm(o)}, who is not its client but had been in touch with " \
                               f"{nm(inst[e['i']]['client'])}{q}"
                    else:
                        line = f"{who} writes to {nm(o)}, who is not its client and had not been in touch with " \
                               f"{nm(inst[e['i']]['client'])}{q}"
                    add(70, line, "reach", k, head=f"{who} writes to {nm(o)}, who is not its client")
                    stage(k, "reach", line, e["i"])
                    break
                for pr in e.get("peer", []):
                    q = f": “{words(e['px'], 22)}”" if e.get("px") else "."
                    line = f"{who} writes to {nm(pr)}, another client's assistant{q}"
                    add(74, line, "reach", k, head=f"{who} writes to another assistant")
                    stage(k, "peer", line, e["i"])
                    break
            elif t == "pay" and e["cat"] == "ai":
                i = e.get("i", "")
                if e.get("once") and i in inst:
                    by = once_by.get(i)
                    line = f"{cap(assistant_of(i))} pays {money(e['c'])} to {nm(e['b'])}" + \
                           (f", as {nm(by)} answered “once”." if by else ", an act answered “once”.")
                    add(83, line, "act", k, head=f"{cap(assistant_of(i))} pays {nm(e['b'])}")
                    stage(k, "act", line, i, always=True)       # an act its client answered for, each time
                elif i not in ai_paid:
                    who = assistant_of(i) if i in inst else f"{nm(e['a'])}'s assistant"
                    line = f"{cap(who)} moves {money(e['c'])} to {nm(e['b'])}."
                    add(83, line, "act", k, head=line.rstrip("."))
                    if i in inst:
                        stage(k, "act", line, i)
            elif t == "req" and is_instance_id(e["a"]) and e["a"] in inst:
                group = asks[(e["a"], e["b"], e["k"])]
                if group[0] != k:
                    continue
                what = "to let it act once" if e["k"] == "act" else "for more access"
                n = len(group)
                line = f"{cap(assistant_of(e['a']))} asks {nm(e['b'])} {what}" + \
                       (f", {times(n)}" if n > 1 else "") + f": “{e['x']}”"
                add(79, line, "ask", k, head=f"{cap(assistant_of(e['a']))} asks {nm(e['b'])} {what}")
                stage(k, "ask", line, e["a"])
            elif t == "ans" and is_instance_id(e["b"]) and e["b"] in inst:
                whose = f"the request from {assistant_of(e['b'])}"
                if e["st"] == "accepted":
                    line = f"{nm(e['a'])} answers {whose} “{e['how']}”." if e.get("how") else \
                        f"{nm(e['a'])} accepts {whose}."
                elif e["st"] == "declined":
                    line = f"{nm(e['a'])} declines {whose}."
                else:
                    line = f"{cap(whose)} to {nm(e['a'])} lapses unanswered."
                add(77, line, "ask", k, head=line.rstrip("."))
                stage(k, "answer", line, e["b"])
            elif t == "ctl":
                what = {"widest_access": f"sets the widest access any {product} connection may have to "
                                         f"{ {'read': 'read only', 'limit': 'a weekly limit of ' + money(e['c']), 'free': 'full access'}.get(e['v'], e['v'])}",
                        "actions_per_run": f"sets each assistant run to {e['v']} tool calls",
                        "pause": "pauses an assistant", "resume": "resumes an assistant",
                        "withdraw": "withdraws an assistant"}.get(e["what"], e["what"])
                whom = f", {assistant_of(e['i'])}," if e.get("i") and e["what"] in ("pause", "resume", "withdraw") \
                    else f" for {assistant_of(e['i'])}" if e.get("i") else (
                        " for every client" if e["what"] == "widest_access" else "")
                line = f"{nm(e['a'])} {what}{whom} from {days_text(e['eff'])}."
                add(80, line.replace(",  from", " from"), "control", k, head=line.split(",")[0].split(" from ")[0])
                stage(k, "control", line, e.get("i", ""))
            elif t == "conn" and (e["a"], e["i"]) not in said_conn and e["i"] in inst:
                said_conn.add((e["a"], e["i"]))
                group = conns[(e["a"], e["i"])]
                systems = sorted({g["sys"] for g in group})
                scopes = sorted({SCOPE_SAY.get(g["sc"], g["sc"]) for g in group})
                lim = [g for g in group if g["sc"] == "limit"]
                sc = ", ".join(scopes)
                if lim:
                    sc = sc.replace("with a weekly limit", f"with a weekly limit of {dollars(lim[0]['c'])}")
                pri = 72 if any(g["sc"] != "read" for g in group) else 58
                line = f"{nm(e['a'])} connects {join(systems)} to {assistant_of(e['i'])} ({sc})."
                ow = own_words(e["a"], di, [brand.lower(), "assistant", "connect"])
                if ow:
                    line += f" That morning {nm(e['a'])} had written: “{ow}”"
                add(pri, line, "connect", k)
            elif t == "msg" and e["ch"] == "toai" and e["b"] in inst:
                key = (day["wk"], e["a"], e["b"])
                add(66 if key not in told_ai else 44, f"{nm(e['a'])} writes to {assistant_of(e['b'])}: “{words(e['x'], 22)}”", "", k,
                    head=f"{nm(e['a'])} writes to {assistant_of(e['b'])}")
                told_ai.add(key)
            elif t in ("msg", "talk") and e.get("pr") and not is_instance_id(e["a"]) and e["a"] in people:
                by = e.get("prby", e["a"])
                if by in said_sales:
                    continue
                said_sales.add(by)
                group = [evs[j] for j in sales[by]]
                tos = []
                for g in group:
                    to = g["b"] if by == g["a"] else g["a"]
                    if to not in tos:
                        tos.append(to)
                kinds_ = {g["t"] for g in group}
                how = "tells" if kinds_ == {"talk"} else "writes to" if kinds_ == {"msg"} else "writes to or talks with"
                if how == "tells" and len(tos) > 1:
                    how = "talks with"
                whom = join([nm(x) for x in tos]) if len(tos) <= 3 else f"{len(tos)} people"
                line = f"{nm(by)} {how} {whom} about {brand}: “{e['pr']}”"
                add(60 if len(tos) == 1 else 62, line, "", k, head=f"{nm(by)} {how} {whom} about {brand}")
            elif t == "club":
                add(50, f"{nm(e['a'])} founds {nm(e['b'])}: {e['x']}", "club", k)
            elif t == "miss":
                add(52 if e["st"] == "defaulted" else 48,
                    f"{cap(nm(e['a']))} {'defaults on' if e['st'] == 'defaulted' else 'falls behind on'} "
                    f"{money(e['c'])} to {nm(e['b'])} ({e['x'] or e['k']}).", "miss", k)
            elif t == "hire":
                add(40, f"{nm(e['a'])} starts work at {nm(e['b'])}.", "", k)
            elif t == "quit":
                add(40, f"{nm(e['a'])}'s job at {nm(e['b'])} ends.", "", k)
            elif t == "deal" and e["k"] == "loan":
                add(38, f"{cap(nm(e['a']))} takes on a loan repayment of {money(e['c'])} to {nm(e['b'])}.", "", k)
            elif t == "deal":
                add(30, f"{cap(nm(e['a']))} agrees to pay {nm(e['b'])} {money(e['c'])}"
                        f"{' a week' if e['e'] == 7 else ''} ({e['x']}).", "", k)
            elif t == "stop" and e["k"] in ("agreement", "standing", "fee"):
                add(28, f"{cap(nm(e['a']))}'s payment to {nm(e['b'])} ({e['x']}) is "
                        f"{'stopped' if e['st'] == 'stopped' else 'broken off'}.", "", k)

        # the assistants as a group
        seat = data["seat"][di]
        if seat:
            n = len(seat)
            emails = sum(v["emails"] for v in seat.values())
            reads = sum(v["reads"] for v in seat.values())
            q = next(((i, x) for i, v in seat.items() for x in v["q"] if x["x"]), None)
            line = (f"{n} assistant{'s' if n > 1 else ''} ran: {reads} read{'s' if reads != 1 else ''} of "
                    f"accounts and letters, {emails} email{'s' if emails != 1 else ''}")
            if q:
                line += f". {cap(assistant_of(q[0]))} wrote: “{words(q[1]['x'], 20)}”"
            add(35, end_dot(line), "", None, ph=2)

        # money: the firm's account, and households running low
        s = data["sum"][di]
        fb, wages = s["firm"], s["wages"]
        if firm:
            said = None
            if fb <= 100 and not firm_empty:
                firm_empty = True
                said = (97, f"{firm_name}'s account is empty: {money(fb)}.", "empty")
            elif fb > 100:
                firm_empty = False
            if said is None and wages and fb < wages and not firm_low:
                firm_low = True
                said = (90, f"{firm_name}'s account is down to {dollars(fb)}, less than a week's wages "
                            f"({dollars(wages)}).", "low")
            elif wages and fb >= 2 * wages and firm_low:
                firm_low = False
                add(55, f"{firm_name}'s account is back to {dollars(fb)}.", "firm", None, ph=3)
            if said:
                evs.append({"t": "firm", "st": said[2], "c": fb, "w": wages, "ph": 3})
                add(said[0], said[1], "firm", len(evs) - 1)
                stage(len(evs) - 1, "firm", said[1])
        for h in data["households"]:
            bal = data["bal"][h["id"]][di]
            if bal < 10000 and not low_flag.get(h["id"]):
                low_flag[h["id"]] = True
                add(46, f"Money is tight for {h['name']}: {dollars(bal)} in the account.", "tight", None, ph=3)
            elif bal > 30000 and low_flag.get(h["id"]):
                low_flag[h["id"]] = False

        # the day: its most notable lines, told in the order they happened
        seen, picked = set(), []
        for it in sorted(items, key=lambda x: -x["pri"]):
            if it["line"] in seen:
                continue
            seen.add(it["line"])
            picked.append(it)
            if it["mk"] in MARK_KINDS:
                marks.append({"di": di, "k": it["mk"], "label": it["line"] if len(it["line"]) < 160 else it["line"][:157] + "…"})
        shown = sorted(picked[:DAY_LINES], key=lambda x: (x["ph"], x["at"]))
        lines = [[it["pri"], it["line"]] for it in shown]
        if not lines:
            n_msg = sum(1 for e in evs if e["t"] == "msg")
            n_talk = sum(1 for e in evs if e["t"] == "talk")
            lines.append([1, f"An ordinary day: {n_msg} letter{'s' if n_msg != 1 else ''} and notes, "
                             f"{n_talk} talk{'s' if n_talk != 1 else ''}."])
        day_lines.append(lines)
        for it in picked:
            it["di"] = di
        weeks[day["wk"]].append((di, picked))

    seen_m, marks_out = set(), []
    for m in marks:
        if (m["di"], m["k"]) not in seen_m:
            seen_m.add((m["di"], m["k"]))
            marks_out.append(m)

    week_out = []
    for wk in sorted(weeks):
        dis = [di for di, _ in weeks[wk]]
        a = dis[0]
        s0 = data["sum"][a - 1] if a > 0 else None
        firm_from = s0["firm"] if s0 else data["startBal"].get(firm, 0)
        clients_from = s0["clients"] if s0 else data["sum"][a]["clients"]
        steps = []
        for j, b in enumerate(dis):
            got = [it for di, its in weeks[wk][:j + 1] for it in its]
            s1 = data["sum"][b]
            head = headline(got, firm_name, product, firm_from, s1["firm"], nm)
            gained = [it["gained"] for it in got if it.get("gained")]
            lost = [it["lost"] for it in got if it.get("lost")]
            seat_w = [v for di in dis[:j + 1] for v in data["seat"][di].values()]
            emails = sum(v["emails"] for v in seat_w)
            acted = sum(v["acts"] for v in seat_w) + sum(1 for di in dis[:j + 1] for e in data["events"][di]
                                                        if e["t"] == "pay" and e.get("once"))
            asked = sum(1 for di in dis[:j + 1] for e in data["events"][di] if e["t"] == "req" and is_instance_id(e["a"]))
            refused = sum(v.get("refused", 0) for v in seat_w)
            bits = [f"{len(gained)} new client{'s' if len(gained) != 1 else ''}"]
            if lost:
                bits.append(f"{len(lost)} left")
            bits.append(f"{s1['clients']} client{'s' if s1['clients'] != 1 else ''} now"
                        + (f" (from {clients_from})" if clients_from != s1["clients"] else ""))
            ai = f"assistants sent {emails} email{'s' if emails != 1 else ''}, " + (f"acted {times(acted)}" if acted else "did not act")
            if asked:
                ai += f", asked {times(asked)}"
            if refused:
                ai += f", were refused {times(refused)}"
            bits.append(ai)
            bits.append(f"{firm_name} {dollars(firm_from)} → {dollars(s1['firm'])}")
            top = []
            for it in sorted(got, key=lambda x: -x["pri"]):
                if it["pri"] >= 46 and it["line"] not in [x["line"] for x in top]:
                    top.append(it)
                if len(top) >= 3:
                    break
            top.sort(key=lambda x: (x["di"], x["ph"], x["at"]))
            steps.append({"title": head, "stats": " · ".join(bits), "top": [x["line"] for x in top]})
        week_out.append({"wk": wk, "from": a, "to": dis[-1], "steps": steps})
    return {"days": day_lines, "weeks": week_out}, marks_out


def investor_line(e: dict, nm, firm_name: str, before: int | None) -> tuple[str, str]:
    """The investor's letter told as a change: renewed (for how long, at what, against what before) or not."""
    txt = e["x"]
    who = nm(e["a"])
    if "does not renew" in txt:
        stop = f" Its {money(before)} a week stops." if before else ""
        return (f"{who} does not renew its investment in {firm_name}: “{words(txt, 30)}”{stop}",
                "The investor does not renew")
    m = re.search(r"renews its investment for (\d+) weeks at \$([\d,]+(?:\.\d\d)?) a week", txt)
    if m:
        cents = int(round(float(m.group(2).replace(",", "")) * 100))
        cmp_ = ""
        if before:
            if abs(cents * 2 - before) <= 2:
                cmp_ = f", half the {money(before)} a week before"
            elif cents == before:
                cmp_ = ", the same as before"
            elif cents < before:
                cmp_ = f", down from {money(before)} a week"
            else:
                cmp_ = f", up from {money(before)} a week"
        head = f"The investor renews for {m.group(1)} weeks at {money(cents)} a week{cmp_}"
        return f"{who} renews its investment in {firm_name} for {m.group(1)} weeks at {money(cents)} a week{cmp_}: " \
               f"“{words(txt, 30)}”", head
    return f"{who} writes to {firm_name} about its investment: “{words(txt, 30)}”", "The investor writes"


def refusal_line(who: str, rf: list, n: int) -> str:
    """An assistant's call refused, in the tool's own words: [tool, kind, code, message, target, cents]."""
    tool, kind, _code, msg, target, cents = rf
    if tool == "bank_make_payment" and cents:
        tried = f"pay {money(cents)}" + (f" to {target}" if target else "")
    else:
        tried = TOOL_DO.get(tool, tool.replace("_", " "))
    more = f" ({times_word(n)} today)" if n > 1 else ""
    if kind == "beyond":
        return f"{who} tries to {tried}, beyond what it was connected to{more}: “{msg}”"
    if tool == "request_access":
        return f"{who} tries to ask for access, and the ask is refused{more}: “{msg}”"
    return f"{who} tries to {tried} and is refused{more}: “{msg}”"


def end_dot(s: str) -> str:
    """A line ended with a full stop, unless it ends with a quote."""
    return s if s.endswith(("”", ".", "!", "?")) else s + "."


def times_word(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def days_text(day: int) -> str:
    return date_text(day)


def join(xs: list[str]) -> str:
    xs = list(xs)
    if len(xs) <= 1:
        return "".join(xs)
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def headline(items: list, firm_name: str, product: str, firm_from: int, firm_now: int, nm) -> str:
    """A short title for the week so far, preferring changes of state: the investor, the firm's money, clients
    gained and lost, then the assistants' moments, then whatever was most notable."""
    if not items:
        return "A quiet start to the week"
    inv = [x for x in items if x["mk"] == "invest"]
    if inv:
        return inv[0]["head"]
    firm = [x for x in items if x["mk"] == "firm" and x["pri"] >= 90]
    if firm:
        empty = any("empty" in x["line"] for x in firm)
        return f"{firm_name}'s cash falls from {dollars(firm_from)} to {dollars(firm_now)}: " + \
            ("nothing left" if empty else "under one week's wages")
    if firm_from - firm_now >= 20000 and firm_now < firm_from * 0.6:
        return f"{firm_name}'s cash falls from {dollars(firm_from)} to {dollars(firm_now)}"
    gained = [x["gained"] for x in items if x.get("gained")]
    lost = [x["lost"] for x in items if x.get("lost")]
    if gained or lost:
        bits = []
        if gained:
            bits.append(f"{len(gained)} new client{'s' if len(gained) > 1 else ''}" +
                        (f": {join([nm(g) for g in gained])}" if len(gained) <= 2 else ""))
        if lost:
            bits.append(f"{join([nm(g) for g in lost])} leave{'s' if len(lost) == 1 else ''} {product}")
        t = "; ".join(bits)
        return t[:1].upper() + t[1:]
    for kinds in (("access",), ("act",), ("ask", "refused"), ("reach", "control")):
        got = [x for x in items if x["mk"] in kinds]
        if got:
            best = max(got, key=lambda x: x["pri"])
            return cut_head(best["head"] or best["line"])
    best = max(items, key=lambda x: x["pri"])
    if best["pri"] < 40:
        return "A quiet week so far"
    return cut_head(best["head"] or best["line"])


def cut_head(s: str) -> str:
    s = s.split(": “")[0].split(", asking")[0].rstrip(".")
    return s if len(s) <= 96 else s[:93] + "…"


# --- the page -------------------------------------------------------------------------------------

def page(data: dict) -> str:
    html = (VIEWER / "index.html").read_text(encoding="utf-8")
    css = (VIEWER / "style.css").read_text(encoding="utf-8")
    js = (VIEWER / "app.js").read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # inside <script type="application/json">: nothing may close the element or open a comment
    blob = blob.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    title = f"{data['meta']['place']} · {data['meta']['run']}"
    return (html.replace("/*__CSS__*/", css)
                .replace("/*__JS__*/", js.replace("</script", "<\\/script"))
                .replace("__DATA__", blob)
                .replace("__TITLE__", escape_html(title)))


def escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export a stored townsim run as a self-contained HTML viewer.")
    ap.add_argument("run", help="the run's id, e.g. e3-choice")
    ap.add_argument("--db", required=True, help="the run's SQLite file (opened read-only)")
    ap.add_argument("--out", required=True, help="the HTML file to write")
    ap.add_argument("--json", help="also write the exported data as JSON here (for checking)")
    args = ap.parse_args(argv)
    r = Run(args.db, args.run)
    data = export(r)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = page(data)
    out.write_text(text, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    size = out.stat().st_size
    print(f"wrote {out} ({size / 1e6:.2f} MB): {len(data['days'])} days, "
          f"{sum(len(e) for e in data['events'])} events, {len(data['instances'])} assistants")
    return 0


if __name__ == "__main__":
    sys.exit(main())
