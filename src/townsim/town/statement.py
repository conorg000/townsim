"""The statement an account holder reads: balance, what came in and went out, what is
coming, and the balance after what goes out (design 3.2). Nothing here changes the store."""

from __future__ import annotations

import re
from bisect import bisect_left
from typing import NamedTuple

from townsim.town.clock import date_in, date_text
from townsim.town.obligations import (CARD, OWED, SCHEDULED, Upcoming, last_cents, last_instalment, money, name_of,
                                      cents_now, pending_change, upcoming)
from townsim.town.store import Store


MEMO_WORDS = 12


def cut_words(text: str, n: int | None) -> str:
    """`text` up to its `n`th word, with `…` after it if anything was left out; whitespace
    and line breaks kept as they were."""
    if n is None:
        return text
    found = list(re.finditer(r"\S+", text))
    if len(found) <= n:
        return text
    return text[:found[n - 1].end()] + "\u2026" if n > 0 else "\u2026"


MEMO_CHARS = 100
TOWARD_ITEMS = 3


class Counted(str):
    """A line code writes to count what is not shown (`(<n> more not shown)` and the like).
    The flag goes with the line, so nothing has to recognise one by how it looks."""
_COUNTED = " (counted toward "
_DUE = re.compile(r", due \w+ \d+ \w+$")


_DOUBLE_QUOTES = str.maketrans({q: "'" for q in '"\u201c\u201d\u201e\u201f\u00ab\u00bb'})


def quoted(text: str) -> str:
    """Words a person wrote, made into a memo: on one line, inside double quotation marks,
    with any double quotation mark of theirs, straight or curly, made a single one. Every memo
    a person writes is stored so, which is how what they wrote is told from what code wrote
    wherever it goes: into a payment, an obligation, a late fee on it, a notice or a record."""
    return '"' + " ".join(text.translate(_DOUBLE_QUOTES).split()) + '"'


def label(text: str) -> str:
    """A memo as a label: at most twelve words and 100 characters, on one line; a quotation
    cut short is closed."""
    text = cut_words(" ".join(text.split()), MEMO_WORDS)
    text = text if len(text) <= MEMO_CHARS else text[:MEMO_CHARS].rstrip() + "\u2026"
    return text + '"' if text.count('"') % 2 else text


def _outside(text: str, needle: str) -> list[int]:
    """Where `needle` stands in `text` outside any quotation."""
    found, at = [], text.find(needle)
    while at != -1:
        if text.count('"', 0, at) % 2 == 0:
            found.append(at)
        at = text.find(needle, at + 1)
    return found


def _split(text: str, sep: str) -> list[str]:
    parts, start = [], 0
    for at in _outside(text, sep):
        parts.append(text[start:at])
        start = at + len(sep)
    return parts + [text[start:]]


def _toward(part: str) -> str:
    at = _outside(part, " due ")
    return label(part[:at[-1]]) + part[at[-1]:] if at else label(part)


def memo(text: str) -> str:
    """A memo as shown, on one line, its whitespace collapsed: what a person wrote (stored in
    quotation marks, see `quoted`) and what code wrote around it cut to a label; what code
    wrote after it (`, due <date>`, or ` (counted toward <memo> due <date>; …)`, at most three
    of those with each memo cut the same way, then `and <n> more`) kept. Only code's own
    words outside a quotation are read as code's."""
    text = " ".join(text.split())
    at = _outside(text, _COUNTED)
    if at and text.endswith(")"):
        parts = [_toward(p) for p in _split(text[at[0] + len(_COUNTED):-1], "; ")]
        if len(parts) > TOWARD_ITEMS:
            parts = parts[:TOWARD_ITEMS] + [f"and {len(parts) - TOWARD_ITEMS} more"]
        return label(text[:at[0]]) + _COUNTED + "; ".join(parts) + ")"
    m = _DUE.search(text)
    if m and text.count('"', 0, m.start()) % 2 == 0:
        return label(text[:m.start()]) + m.group(0)
    return label(text)


AGREEMENT_LINES = 40


class Line(NamedTuple):
    """One transfer. `cents` is negative when money left the account; `cause` is the
    transfer's own; `account` the account whose statement it is on, when known."""

    day: int
    other: str
    cents: int
    memo: str
    cause: str = ""
    account: str = ""


MOVED = "moved between your own accounts"


def mover(line: Line) -> str:
    """Who moved money between their own accounts on `line`: the actor its cause names, or ""."""
    if line.memo != MOVED or not line.cause.startswith("op:"):
        return ""
    return line.cause.split(":")[1].split("/")[0]


OPENING = "outside:opening"          # where the generator's opening balances come from (`gen.OPENING`)
PAST_WEEKS = 8                       # how far a statement reaches back before the opening morning (`pastlines`)


def other_and_memo(store: Store, line: Line, reader: str = "") -> str:
    """What a statement line says after its date and sum: the other account's name and the memo;
    for money someone else of the household moved between their own accounts, `<Name> moved
    <$x> from <account>` (or `to`) in their place."""
    if line.other == OPENING:                       # the books began here: no one paid it
        return "balance brought forward"
    who = mover(line)
    if who and reader and who != reader and store.has("people", who):
        way = "from" if line.cents > 0 else "to"
        return f"{store.get('people', who).name} moved {money(abs(line.cents))} {way} {name_of(store, line.other)}"
    return (f"{name_of(store, line.other)}  {same_day(memo(line.memo), line.day)}"
            f"{by_instance(store, line.cause) or by_hand(store, line)}")


def by_hand(store: Store, line: Line) -> str:
    """With lane B, ` (by <name>)` for money paid out by hand from an account more than one adult holds, as a bank
    names the cardholder (wave 4, B4a); else ""."""
    if line.cents >= 0 or not line.account or not store.has("households", line.account) or not store.all("billings"):
        return ""
    from townsim.town.acts import actor_of_cause
    who = actor_of_cause(line.cause)
    if not store.has("people", who):
        return ""
    adults = [p for p in store.get("households", line.account).members
              if store.has("people", p) and store.get("people", p).age >= 18]
    return f" (by {store.get('people', who).name})" if len(adults) > 1 else ""


def by_instance(store: Store, cause: str) -> str:
    """` (by <product>)` for a transfer an instance made, or one collected on an obligation an
    instance set up; else ""."""
    if not store.all("instances"):
        return ""
    from townsim.town.acts import actor_of_cause
    who = actor_of_cause(cause)
    if cause.startswith("routine:collect:"):
        due = cause.removeprefix("routine:collect:")
        if store.has("dues", due):
            who = store.get("obligations", store.get("dues", due).obligation).made_by
    if not who or not store.has("instances", who):
        return ""
    inst = store.get("instances", who)
    name = store.get("products", inst.product).name if store.has("products", inst.product) else inst.name
    return f" (by {name})"


class Statement(NamedTuple):
    """`since` and `until` are the first and last days covered; `earlier` is how many
    lines in that span were left out to keep the newest."""

    account: str
    day: int
    balance: int
    lines: list[Line]
    out: list[Upcoming]
    coming_in: list[Upcoming]
    after_out: int
    since: int
    until: int
    earlier: int


def past_lines(store: Store, account: str) -> list[Line]:
    """The lines `account`'s statement shows before the opening morning (`pastlines`), oldest first; none for an
    account without them. A line someone made by hand or an assistant made carries them in its cause, as a
    transfer's does."""
    if not store.has("pastlines", account):
        return []
    return [Line(d, other, cents, text, f"op:{by}:pay:past" if by else "past", account)
            for d, other, cents, text, by in store.get("pastlines", account).lines]


def keyed_lines(store: Store, account: str, back: int) -> list[tuple[str, Line]]:
    """Each line of `account` from `store.day - back` to today, oldest first, with a key of its own: `txn:<i>` for the
    ledger's transfer `i`, `past:<k>` for the `k`th line before the opening. With lines before the opening, the
    opening morning's balance is not a line: their balance brought forward stands for it."""
    past = past_lines(store, account)
    out = [(f"past:{k}", x) for k, x in enumerate(past) if x.day >= store.day - back]
    transfers = store.ledger.transfers                  # in time order, so only the last `back` days are read
    start = bisect_left(transfers, store.day - back, key=lambda t: t.t)
    for i, t in enumerate(transfers[start:], start):
        if t.t <= store.day and account in (t.src, t.dst):
            if past and t.src == OPENING:
                continue
            if t.src == account:
                out.append((f"txn:{i}", Line(t.t, t.dst, -t.cents, t.memo, t.cause, account)))
            else:
                out.append((f"txn:{i}", Line(t.t, t.src, t.cents, t.memo, t.cause, account)))
    return out


def statement(store: Store, account: str, back: int = 14, ahead: int = 7, max_lines: int = 25) -> Statement:
    lines = [x for _, x in keyed_lines(store, account, back)]
    earlier = max(0, len(lines) - max_lines)
    ups = upcoming(store, account, ahead)
    out = [u for u in ups if u.out]
    balance = store.balance(account)
    since = store.day - back if store.has("pastlines", account) else max(0, store.day - back)
    return Statement(account, store.day, balance, lines[earlier:], out, [u for u in ups if not u.out],
                     balance - sum(u.cents for u in out), since, store.day + ahead, earlier)


def _overdue(store: Store, u: Upcoming) -> bool:
    return any(d.status in OWED for d in store.where("dues", obligation=u.obligation, day=u.day))


def _coming(store: Store, ups: list[Upcoming]) -> list[str]:
    rows = []
    for u in ups:
        when = f"overdue since {date_text(u.day)}" if _overdue(store, u) else date_text(u.day)
        ref = "" if u.other == CARD else f" ({u.obligation})"      # card spending is no agreement: no id (wave 2, B8)
        cents = f"about {about(u.cents)}" if u.other == CARD else money(u.cents)   # a week's shopping, as foreseen (M5)
        rows.append(f"  {when}  {cents}  {name_of(store, u.other)}  {memo(u.memo)}{ref}")
    return rows or ["  nothing"]


def same_day(text: str, day: int) -> str:
    """A memo on a line dated `day` without its `, due <day>`, which the line's date already says: written with its
    year or without, whichever way dates are written where it is read."""
    from townsim.town.clock import date_year
    for when in (date_year(day), date_year(day).rsplit(" ", 1)[0]):
        if text.endswith(f", due {when}"):
            return text[:-len(f", due {when}")]
    return text


def line_rows(store: Store, lines: list[Line], reader: str = "") -> list[str]:
    """The rows `statement_text` shows for `lines`, oldest first, as a view shows them."""
    return [f"  {date_text(l.day)}  {money(l.cents)}  {other_and_memo(store, l, reader)}" for l in lines]


def savings_line(store: Store, account: str) -> list[str]:
    """`Savings: <$x>` for a household with savings; nothing for any other account."""
    savings = f"savings:{account}"
    return [f"Savings: {money(store.balance(savings))}"] if store.ledger.has(savings) else []


def earlier_text(store: Store, n: int) -> str:
    """`<n> earlier lines not shown`; with lane B, one is a line (wave 4, A8)."""
    from townsim.town import lane_b
    return f"{n} earlier line{'' if n == 1 and lane_b.installed(store) else 's'} not shown"


def statement_text(store: Store, st: Statement, reader: str = "") -> str:
    rows = [f"Balance: {money(st.balance)}", *savings_line(store, st.account), f"In and out since {date_text(st.since)}:"]
    if st.earlier:
        rows.append(f"  ({earlier_text(store, st.earlier)})")
    rows += line_rows(store, st.lines, reader)
    if not st.lines and not st.earlier:
        rows.append("  nothing")
    rows.append(f"Going out by {date_text(st.until)}:")
    rows += _coming(store, st.out)
    rows.append(f"Expected in by {date_text(st.until)}:")
    rows += _coming(store, st.coming_in)
    rows.append(lowest_line(st))
    return "\n".join(rows)


def next_due(store: Store, ob) -> tuple[int, bool] | None:
    """(day, overdue) of the next instalment of `ob` still to be taken: its earliest one owed past its day, else the
    first from today on that has not already been taken (this morning's, once collected, is not next: I3); None for
    one with none to come."""
    from townsim.town.obligations import owed_dues
    owed = sorted(d.day for d in owed_dues(store, ob.id))
    if owed:
        return owed[0], True
    if ob.status not in SCHEDULED:
        return None
    done = {d.day for d in store.where("dues", obligation=ob.id) if d.day >= store.day and d.status in ("paid", "void")}
    if ob.every == 0:                   # one paid early by hand is never next (wave 4, A2 corrected)
        return (ob.first, False) if ob.first >= store.day and ob.first not in done else None
    k = max(0, -(-(store.day - ob.first) // ob.every))
    day = ob.first + k * ob.every
    while day in done:
        day += ob.every
    return (day, False) if ob.last is None or day <= ob.last else None


def standing_rows(store: Store, account: str) -> list[str]:
    """Each standing payment and agreement in force (active: one stopped is no longer the bank's to take, I4) that
    `account` pays or is paid, as a bank lists them: what it is, its sum and how often, the other side, and the day of
    its next payment (or since when it is overdue). Card spending is not one: its weeks are in the lines (M5)."""
    mine = [ob for ob in store.all("obligations") if account in (ob.payer, ob.payee) and ob.payee != CARD
            and (ob.status == "active" or ob.status == "breached" and ob.resumes_on >= 0)]     # one set up again, from its day (fix 2, F2-2)
    rows = []
    for ob in [o for o in mine if o.payer == account] + [o for o in mine if o.payer != account]:
        nxt = next_due(store, ob)
        if nxt is None:
            continue
        when = f"overdue since {date_text(nxt[0])}" if nxt[1] else f"next {date_text(nxt[0])}"
        if ob.status != "active":
            when = f"taken from {date_text(ob.resumes_on)}"
        how = "once" if ob.every == 0 else {1: "every day", 7: "every week", 28: "every 4 weeks"}.get(
            ob.every, f"every {ob.every} days")
        party = f"to {name_of(store, ob.payee)}" if ob.payer == account else f"from {name_of(store, ob.payer)}"
        rows.append(f"  {memo(ob.memo)}, {money(cents_now(store, ob))} {how} {party}, {when} ({ob.id})")
    return rows or ["  nothing"]


def bank_text(store: Store, st: Statement, reader: str = "") -> str:
    """What a bank's own service gives for an account (wave 4, B4c): its balance, its lines, and its standing
    payments and agreements with their next dates; nothing it works out ahead."""
    rows = [f"Balance: {money(st.balance)}", *savings_line(store, st.account), f"In and out since {date_text(st.since)}:"]
    if st.earlier:
        rows.append(f"  ({earlier_text(store, st.earlier)})")
    rows += line_rows(store, st.lines, reader)
    if not st.lines and not st.earlier:
        rows.append("  nothing")
    rows.append("Standing payments and agreements:")
    rows += standing_rows(store, st.account)
    return "\n".join(rows)


def lowest(st: Statement) -> int:
    """The lowest the balance comes to by the statement's last day, taking what is due in and out
    day by day in order (on a day, what comes in first, as wages are paid first; anything
    overdue going out as today; anything overdue coming in not counted)."""
    moves = [(max(u.day, st.day), 1, -u.cents) for u in st.out]
    moves += [(u.day, 0, u.cents) for u in st.coming_in if u.day >= st.day]
    balance = low = st.balance
    for _, _, cents in sorted(moves):
        balance += cents
        low = min(low, balance)
    return low


def lowest_line(st: Statement) -> str:
    """`Lowest point before <the day after its last>: <$x>`."""
    return f"Lowest point before {date_text(st.until + 1)}: {money(lowest(st))}"


def about(cents: int) -> str:
    """A weekly sum as people think of it (wave 4, M5): to the nearest $10, without cents; `$1,250`."""
    return f"${round(cents / 1000) * 10:,}"


def began(store: Store, ob) -> str:
    """`since Friday 14 March 2025` for one that began before its first instalment here, else
    `first Monday 9 March`."""
    if ob.since is not None and ob.since < ob.first:
        return f"since {date_in(ob.since, store.day)}"
    return f"first {date_text(ob.first)}"


def agreements_text(store: Store, account: str) -> str:
    """Every obligation `account` pays or receives, ordered for its reader: those in force
    (active or breached) that it pays, then those in force that it receives, each by id, then
    the rest by id; at most forty lines, then a line counting the rest. Each memo is cut to a
    label as views show it; a change of amount announced and not yet come is told with its
    new sum and day; a last instalment that differs from the rest is told with its sum;
    one that finished before any instalment fell says so in place of its dates."""
    mine = [ob for ob in store.all("obligations") if account in (ob.payer, ob.payee)]
    live = [ob for ob in mine if ob.status in SCHEDULED]
    order = ([ob for ob in live if ob.payer == account] + [ob for ob in live if ob.payer != account]
             + [ob for ob in mine if ob.status not in SCHEDULED])
    rows = []
    for ob in order:
        party = f"to {name_of(store, ob.payee)}" if ob.payer == account else f"from {name_of(store, ob.payer)}"
        if ob.payee == CARD:                          # the household's own card spending: no agreement, no id (B8)
            if ob.status in SCHEDULED:
                coming = pending_change(store, ob)
                change = f", {money(coming[0])} from {date_text(coming[1])}" if coming else ""
                rows.append(f"Everyday spending by card: about {about(cents_now(store, ob))} a week, totalled on "
                            f"Saturdays{change}")
            continue
        if ob.status == "finished" and not [d for d in store.where("dues", obligation=ob.id) if d.status != "void"]:
            how = "once" if ob.every == 0 else {1: "every day", 7: "every week", 28: "every 4 weeks"}.get(ob.every, f"every {ob.every} days")
            rows.append(f"{ob.id}: {memo(ob.memo)}, {money(ob.cents)} {how} {party}, ended before its first payment, "
                        f"{ob.status}")
            continue
        if ob.every == 0:
            rows.append(f"{ob.id}: {memo(ob.memo)}, {money(ob.cents)} once on {date_text(ob.first)} {party}, "
                        f"{ob.status}")
            continue
        how = {1: "every day", 7: "every week", 28: "every 4 weeks"}.get(ob.every, f"every {ob.every} days")
        end = last_instalment(ob)                    # the day its last instalment falls, not its raw `last`
        until = f", until {date_in(end, store.day)}" if ob.last is not None else ""
        if ob.last is not None and last_cents(ob) != ob.cents:
            until = f", the last, on {date_in(end, store.day)}, {money(last_cents(ob))}"
        coming = pending_change(store, ob)            # a rent or wage re-priced from a day not yet come
        change = f", {money(coming[0])} from {date_text(coming[1])}" if coming else ""
        rows.append(f"{ob.id}: {memo(ob.memo)}, {money(cents_now(store, ob))} {how} {party}{change}, {began(store, ob)}"
                    f"{until}, {ob.status}")
    if len(rows) > AGREEMENT_LINES:
        rows = rows[:AGREEMENT_LINES] + [f"({len(rows) - AGREEMENT_LINES} more not shown)"]
    return "\n".join(rows) or "nothing"
