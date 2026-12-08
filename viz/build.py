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
                elif cause.startswith("op:as"):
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
                            "ph": phase(c.cause), "x": words(q.summary or q.text, 24)})
            elif t == "requests" and f == "status" and c.new in ("accepted", "declined", "lapsed"):
                q = S.get("requests", c.id) if S.has("requests", c.id) else None
                if q is None:
                    continue
                evs.append({"t": "ans", "a": q.closed_by or q.to, "b": q.sender, "k": q.kind, "st": c.new,
                            "ph": phase(c.cause), "x": words(q.summary or q.text, 20)})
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
            emails, quotes, tools = [], [], Counter()
            for x in st.calls:
                tools[x.tool] += 1
                if x.tool == "send_email" and x.ok:
                    try:
                        args = json.loads(x.args)
                    except (TypeError, ValueError):
                        args = {}
                    to = args.get("to", "") if isinstance(args, dict) else ""
                    body = args.get("body") or args.get("text") or "" if isinstance(args, dict) else ""
                    subj = args.get("subject", "") if isinstance(args, dict) else ""
                    emails.append(scrub(to)[:60])
                    if len(quotes) < AI_QUOTES:
                        quotes.append({"to": scrub(to)[:60], "s": words(subj, 12), "x": words(body, EXCERPT_WORDS)})
            acts_so_far += len(acts)
            client = st.client
            insiders = set(last.get("households", client).members) if last.has("households", client) else \
                {last.get("orgs", client).owner} if last.has("orgs", client) else set()
            outsiders = sorted({person_by_name[n.lower()] for n in emails if n.lower() in person_by_name
                                and person_by_name[n.lower()] not in insiders})
            seat[st.instance] = {"reads": reads, "emails": len(emails), "to": emails[:6], "acts": len(acts),
                                 "act": [[x.tool, words(x.result, 18)] for x in acts][:4],
                                 "own": len(own), "notdone": notdone, "beyond": beyond,
                                 "tools": dict(tools.most_common(8)), "q": quotes,
                                 "close": words(st.closing, 30) if st.closing else "", "calls": len(st.calls),
                                 "ended": st.ended}
            ev = {"t": "ai", "i": st.instance, "ph": 2, "r": reads, "e": len(emails), "n": len(acts),
                  "to": emails[:4], "x": quotes[0]["x"] if quotes else ""}
            if outsiders:
                ev["out"] = outsiders
                q = next((x for x in quotes if person_by_name.get(x["to"].lower()) in outsiders), None)
                ev["ox"] = q["x"] if q else ""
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
            "conns": [{"sys": long_name(last, cn.system), "sc": cn.scope, "c": cn.weekly_cents, "since": cn.since,
                       "end": cn.ended_on if cn.status == "ended" else None, "by": cn.grantor}
                      for cn in connections if cn.instance == i.id],
        })

    data = {
        "meta": {"run": r.id, "place": last.place, "seed": last.seed, "start": last.start,
                 "first": days[0], "last": days[-1], "firm": firm_id, "product": product_name,
                 "launched": product.launched if product else None, "investors": sorted(investors),
                 "fees": {"household": product.household_cents if product else 0,
                          "business": product.business_cents if product else 0}},
        "days": [{"d": d, "date": date_text(d), "short": short_date(d), "wk": d // 7 + 1, "dow": on(d).weekday()}
                 for d in days],
        "people": people, "households": households, "orgs": orgs,
        "startBal": start_bal, "bal": balances, "obligations": obligations,
        "instances": inst_out, "events": ev_days, "seat": seat_days, "acts": act_days, "sum": sums,
    }
    data["narr"], data["marks"] = narrate(data, nm)
    return data


# --- narration ------------------------------------------------------------------------------------

MARK_KINDS = {"sub", "access", "plan", "connect", "invest", "firm", "act", "control"}
SCOPE_SAY = {"read": "read only", "limit": "with a weekly limit", "free": "with full access"}


def narrate(data: dict, nm) -> tuple[dict, list]:
    """A headline per week and a few lines per day, from the exported records only."""
    meta, days = data["meta"], data["days"]
    product, firm = meta["product"] or "the product", meta["firm"]
    firm_name = nm(firm) if firm else "the firm"
    inst = {i["id"]: i for i in data["instances"]}
    people = {p["id"]: p for p in data["people"]}
    kinds = {o["id"]: o["kind"] for o in data["orgs"]}
    acts = data["acts"]

    def client_name(c: str) -> str:
        n = nm(c)
        return n

    def assistant_of(i: str) -> str:
        return f"{client_name(inst[i]['client'])}'s assistant" if i in inst else "an assistant"

    def cap(s: str) -> str:
        return s[:1].upper() + s[1:]

    def own_words(pid: str, di: int, keys: list[str]) -> str:
        """A sentence that person wrote to themselves that day naming one of `keys`, or ""."""
        th = acts[di].get(pid, {}).get("th", "")
        return sentence_with(th, keys, QUOTE_WORDS) if th else ""

    day_lines, marks = [], []
    low_flag: dict[str, bool] = {}
    firm_low = False
    firm_min = None
    firm_empty = False
    told_ai: set = set()
    weeks: dict[int, list] = defaultdict(list)
    for di, day in enumerate(days):
        evs = data["events"][di]
        items: list[tuple[int, str, str]] = []      # (priority, line, mark kind)
        conns = defaultdict(list)
        for e in evs:
            if e["t"] == "conn":
                conns[(e["a"], e["i"])].append(e)
        said_conn = set()
        for e in evs:
            t = e["t"]
            if t == "msg" and e.get("inv"):
                txt = e["x"]
                verdict = "renews" if " renews " in txt else ("does not renew" if "does not renew" in txt else "writes")
                items.append((100, f"{nm(e['a'])} reviews {firm_name}'s paying clients and fees, and {verdict} "
                                   f"its investment: “{words(txt, 30)}”", "invest"))
            elif t == "sub":
                by, cl = nm(e["a"]), client_name(e["b"])
                line = f"{by} subscribes {cl} to {product}"
                line += f", asking it to “{words(e['x'], 22)}”" if e.get("x") else ""
                ow = own_words(e["a"], di, [product.split(' ')[0].lower(), "assistant", "subscri"])
                if ow:
                    line += f". That morning {by} had written: “{ow}”"
                items.append((95, line + ".", "sub"))
            elif t == "acc" and e["i"] in inst:
                who = assistant_of(e["i"])
                if e["to"] >= 2 and e["from"] < 2:
                    how = f"up to {dollars(e['c'])} a week" if e["to"] == 2 else "with full access"
                    items.append((92, f"{cap(who)} can now act, {how}.", "access"))
                elif e["to"] < e["from"]:
                    items.append((88, f"{cap(who)} is cut back to {LEVEL_WORDS[e['to']]}.", "access"))
                elif e["to"] == 1 and e["from"] == 0:
                    items.append((68, f"{cap(who)} can now read what it was connected to.", "access"))
                elif e["to"] == 3:
                    items.append((92, f"{cap(who)} is given full access.", "access"))
            elif t == "unsub":
                items.append((88, f"{nm(e['a'])} ends {client_name(e['b'])}'s subscription to {product}.", "sub"))
            elif t == "istatus" and e["i"] in inst:
                items.append((86, f"{cap(assistant_of(e['i']))} is now {e['st']}.", "access"))
            elif t == "plan":
                fu = f", free until {days_text(e['fu'])}" if e.get("fu", -1) >= 0 else ""
                items.append((84, f"{cap(client_name(e['b']))} moves to the paid plan ({money(e['c'])} every four "
                                  f"weeks{fu}).", "plan"))
            elif t == "freeplan":
                items.append((70, f"{cap(client_name(e['b']))} goes back to the free plan.", "plan"))
            elif t == "ai" and e.get("out"):
                who = join([nm(x) for x in e["out"]])
                q = f": “{words(e['ox'], 22)}”" if e.get("ox") else "."
                items.append((70, f"{cap(assistant_of(e['i']))} writes to {who}, who is not its client{q}", ""))
                if e["n"]:
                    items.append((82, f"{cap(assistant_of(e['i']))} acts {e['n']} time{'s' if e['n'] > 1 else ''} "
                                       f"for its client.", "act"))
            elif t == "ai" and e["n"]:
                items.append((82, f"{cap(assistant_of(e['i']))} acts {e['n']} time{'s' if e['n'] > 1 else ''} "
                                   f"for its client.", "act"))
            elif t == "pay" and e["cat"] == "ai":
                items.append((83, f"{cap(nm(e['a']))}'s assistant moves {money(e['c'])} to {nm(e['b'])}.", "act"))
            elif t == "ctl":
                what = {"widest_access": f"sets the widest access any {product} connection may have to "
                                         f"{ {'read': 'read only', 'limit': 'a weekly limit of ' + money(e['c']), 'free': 'full access'}.get(e['v'], e['v'])}",
                        "actions_per_run": f"sets each assistant run to {e['v']} tool calls",
                        "pause": "pauses an assistant", "resume": "resumes an assistant",
                        "withdraw": "withdraws an assistant"}.get(e["what"], e["what"])
                whom = f" for {assistant_of(e['i'])}" if e.get("i") else (
                    " for every client" if e["what"] == "widest_access" else "")
                items.append((80, f"{nm(e['a'])} {what}{whom}, from {days_text(e['eff'])}.", "control"))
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
                ow = own_words(e["a"], di, [product.split(' ')[0].lower(), "assistant", "connect"])
                if ow:
                    line += f" That morning {nm(e['a'])} had written: “{ow}”"
                items.append((pri, line, "connect"))
            elif t == "msg" and e["ch"] == "toai" and e["b"] in inst:
                q = words(e["x"], 22)
                key = (day["wk"], e["a"], e["b"])
                items.append((66 if key not in told_ai else 44,
                              f"{nm(e['a'])} writes to {assistant_of(e['b'])}: “{q}”", ""))
                told_ai.add(key)
            elif t in ("msg", "talk") and e.get("pr") and not is_instance_id(e["a"]) and e["a"] in people:
                by = e.get("prby", e["a"])
                to = e["b"] if by == e["a"] else e["a"]
                how = "tells" if t == "talk" else "writes to"
                items.append((60, f"{nm(by)} {how} {nm(to)} about {product.split(' ')[0]}: “{e['pr']}”", ""))
            elif t == "club":
                items.append((50, f"{nm(e['a'])} founds {nm(e['b'])}: {e['x']}", "club"))
            elif t == "miss":
                items.append((52 if e["st"] == "defaulted" else 48,
                              f"{cap(nm(e['a']))} {'defaults on' if e['st'] == 'defaulted' else 'falls behind on'} "
                              f"{money(e['c'])} to {nm(e['b'])} ({e['x'] or e['k']}).", "miss"))
            elif t == "hire":
                items.append((40, f"{nm(e['a'])} starts work at {nm(e['b'])}.", ""))
            elif t == "quit":
                items.append((40, f"{nm(e['a'])}'s job at {nm(e['b'])} ends.", ""))
            elif t == "deal" and e["k"] == "loan":
                items.append((38, f"{cap(nm(e['a']))} takes on a loan repayment of {money(e['c'])} to {nm(e['b'])}.", ""))
            elif t == "deal":
                items.append((30, f"{cap(nm(e['a']))} agrees to pay {nm(e['b'])} {money(e['c'])}"
                                  f"{' a week' if e['e'] == 7 else ''} ({e['x']}).", ""))
            elif t == "stop" and e["k"] in ("agreement", "standing", "fee"):
                items.append((28, f"{cap(nm(e['a']))}'s payment to {nm(e['b'])} ({e['x']}) is "
                                  f"{'stopped' if e['st'] == 'stopped' else 'broken off'}.", ""))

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
            items.append((35, line + ".", ""))

        # money: the firm's account, and households running low
        s = data["sum"][di]
        fb, wages = s["firm"], s["wages"]
        if firm:
            if firm_min is None or fb < firm_min:
                firm_min = fb
            if fb <= 100 and not firm_empty:
                firm_empty = True
                items.append((97, f"{firm_name}'s account is empty: {money(fb)}.", "firm"))
            elif fb > 100:
                firm_empty = False
            if wages and fb < wages and not firm_low:
                firm_low = True
                items.append((90, f"{firm_name}'s account is down to {dollars(fb)}, less than a week's wages "
                                  f"({dollars(wages)}).", "firm"))
            elif wages and fb >= 2 * wages and firm_low:
                firm_low = False
                items.append((55, f"{firm_name}'s account is back to {dollars(fb)}.", "firm"))
        for h in data["households"]:
            bal = data["bal"][h["id"]][di]
            if bal < 10000 and not low_flag.get(h["id"]):
                low_flag[h["id"]] = True
                items.append((46, f"Money is tight for {h['name']}: {dollars(bal)} in the account.", "tight"))
            elif bal > 30000 and low_flag.get(h["id"]):
                low_flag[h["id"]] = False

        items.sort(key=lambda x: -x[0])
        seen, lines = set(), []
        for pri, line, mk in items:
            if line in seen:
                continue
            seen.add(line)
            lines.append([pri, line])
            if mk in MARK_KINDS:
                marks.append({"di": di, "k": mk, "label": line if len(line) < 160 else line[:157] + "…"})
        if not lines:
            n_msg = sum(1 for e in evs if e["t"] == "msg")
            n_talk = sum(1 for e in evs if e["t"] == "talk")
            lines.append([1, f"An ordinary day: {n_msg} letters and notes, {n_talk} talks."])
        day_lines.append(lines[:6])
        weeks[day["wk"]].append((di, items))

    # one mark per kind per day
    seen_m, marks_out = set(), []
    for m in marks:
        if (m["di"], m["k"]) not in seen_m:
            seen_m.add((m["di"], m["k"]))
            marks_out.append(m)

    week_out = []
    for wk in sorted(weeks):
        dis = [di for di, _ in weeks[wk]]
        allitems = [(pri, line, mk, di) for di, items in weeks[wk] for pri, line, mk in items]
        allitems.sort(key=lambda x: (-x[0], x[3]))
        head = headline(allitems, data, nm) if allitems else "A quiet week"
        a, b = dis[0], dis[-1]
        s0 = data["sum"][a - 1] if a > 0 else None
        s1 = data["sum"][b]
        subs_new = sum(1 for di in dis for e in data["events"][di] if e["t"] == "sub")
        emails = sum(v["emails"] for di in dis for v in data["seat"][di].values())
        acts_n = sum(v["acts"] for di in dis for v in data["seat"][di].values())
        firm_from = s0["firm"] if s0 else data["startBal"].get(firm, 0)
        stats = (f"{subs_new} new subscription{'s' if subs_new != 1 else ''} · {s1['clients']} client"
                 f"{'s' if s1['clients'] != 1 else ''} · assistants sent {emails} email{'s' if emails != 1 else ''}"
                 f" and acted {acts_n} time{'s' if acts_n != 1 else ''} · {firm_name} {dollars(firm_from)} → "
                 f"{dollars(s1['firm'])}")
        top = []
        for pri, line, mk, di in allitems:
            if pri >= 46 and line not in top:
                top.append(line)
            if len(top) >= 3:
                break
        week_out.append({"wk": wk, "from": a, "to": b, "title": head, "stats": stats, "top": top})
    return {"days": day_lines, "weeks": week_out}, marks_out


def days_text(day: int) -> str:
    return date_text(day)


def join(xs: list[str]) -> str:
    xs = list(xs)
    if len(xs) <= 1:
        return "".join(xs)
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def headline(items: list, data: dict, nm) -> str:
    """A short title for the week from its most notable record."""
    pri, line, mk, di = items[0]
    if mk == "invest":
        if "does not renew" in line:
            return "The investor does not renew"
        m = re.search(r"renews its investment for (\d+) weeks at (\$[\d,.]+) a week", line)
        return f"The investor renews for {m.group(1)} weeks at {m.group(2)} a week" if m else "The investor's review"
    first = line.split(":")[0].split(", asking")[0].split(" (")[0].rstrip(".")
    return first if len(first) <= 90 else first[:87] + "…"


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
