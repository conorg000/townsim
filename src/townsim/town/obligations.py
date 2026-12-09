"""One schedule for everything owed (design 3.2).

Every payment due on a schedule is an `Obligation`; each instalment of it is a `Due`
row, opened once by `ensure_due`. `collect` is the only code that takes money for a
due, and it takes it in one transfer or not at all. Unpaid dues age through a ladder:
a late fee at 7 days, a notice at 14, default at 28. A defaulted due is still owed:
collect keeps trying it and a payment by hand counts toward it (design 3.2: what cannot
be paid does not vanish). A default never changes the obligation's status.

Only `stop` on an agreement breaches it: the payer withholding payment. A `breached`
obligation keeps its schedule: its dues open on their days, but they are not taken
automatically. Each goes to arrears on its
day, climbs the same ladder, and can be paid by hand.
"""

from __future__ import annotations

import random
from typing import Iterator, Literal, NamedTuple

from townsim.econ.ledger import Overdraft

from townsim.town.clock import date_text
from townsim.town.entities import Due, Notice, Obligation, Record
from townsim.town.store import Store, id_key

KIND_ORDER = ("wage", "rent", "loan", "bill", "agreement", "standing", "fee")
ENDS = ("payer", "both", "service")
# What a household may not stop, and why not: what it spends to live, the house's energy while
# it lives there, and a bill for work already done.
UNSTOPPABLE = {"living": "that is what the household spends to live; it cannot be stopped.",
               "energy": "the house's energy cannot be stopped while you live there.",
               "work": "that is a bill for work already done."}

LATE_FEE_CENTS = 2500
FEE_AFTER_DAYS = 7
NOTICE_AFTER_DAYS = 14
DEFAULT_AFTER_DAYS = 28

OWED = ("arrears", "defaulted")      # still owed after their day
SCHEDULED = ("active", "breached")   # obligations whose instalments still fall due


class Match(NamedTuple):
    """Part of a payment by hand counted toward one due."""

    due: str
    cents: int


class Upcoming(NamedTuple):
    day: int
    obligation: str
    other: str
    cents: int
    memo: str
    out: bool


def money(cents: int) -> str:
    """`130850` gives `$1,308.50`."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}${whole:,}.{part:02d}"


def _is_int(x: object) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def create(store: Store, *, kind: str, payer: str, payee: str, cents: int, first: int, every: int = 0,
           last: int | None = None, memo: str, ends: str, made_by: str, cause: str,
           penalty: bool = False, final_cents: int = 0, cannot_stop: str = "", party: str = "") -> str:
    """Add an obligation and return its id. Raises ValueError, changing nothing, on bad arguments.

    `first` may not be before today. If an instalment falls today its due is opened here,
    so an obligation made after that day's `open_dues` is still collected today. A
    `final_cents` above 0 is the instalment that falls on `last`, which must then be given.
    `cannot_stop`, a key of `UNSTOPPABLE`, marks one its payer may not stop. `party` is the
    person who agreed to an agreement `made_by` proposed.
    """
    if kind not in KIND_ORDER:
        raise ValueError(f"kind {kind!r} is not one of {KIND_ORDER}")
    if ends not in ENDS:
        raise ValueError(f"ends {ends!r} is not one of {ENDS}")
    if not _is_int(cents) or cents <= 0:
        raise ValueError(f"cents must be a positive int, got {cents!r}")
    if not _is_int(every) or every < 0:
        raise ValueError(f"every must be an int >= 0, got {every!r}")
    if not _is_int(first) or first < store.day:
        raise ValueError(f"first must be an int >= today ({store.day}), got {first!r}")
    if last is not None and (not _is_int(last) or last < first):
        raise ValueError(f"last must be None or an int >= first, got {last!r}")
    for account in (payer, payee):
        if not store.ledger.has(account):
            raise ValueError(f"no ledger account {account!r}")
    if payer == payee:
        raise ValueError(f"payer and payee are both {payer!r}")
    if not _is_int(final_cents) or final_cents < 0 or (final_cents > 0 and last is None):
        raise ValueError(f"final_cents must be an int >= 0, and above 0 only with a last day, got {final_cents!r}")
    if cannot_stop and cannot_stop not in UNSTOPPABLE:
        raise ValueError(f"cannot_stop {cannot_stop!r} is not one of {tuple(UNSTOPPABLE)}")
    ob = Obligation(store.new_id("ob", cause), kind, payer, payee, cents, first, every, last, memo, ends,
                    made_by, store.day, penalty, final_cents=final_cents, cannot_stop=cannot_stop, party=party)
    store.add("obligations", ob, cause)
    if falls_on(ob, store.day):
        ensure_due(store, ob.id, store.day, cause)
    return ob.id


def on_schedule(ob: Obligation, day: int) -> bool:
    """Whether `day` is one of the days of an active or breached obligation's schedule,
    whatever its instalment that day is for."""
    if ob.status not in SCHEDULED or day < ob.first or (ob.last is not None and day > ob.last):
        return False
    return day == ob.first or (ob.every > 0 and (day - ob.first) % ob.every == 0)


def falls_on(ob: Obligation, day: int) -> bool:
    """Whether an instalment of an active or breached obligation falls on `day`: a day of its
    schedule whose instalment is for more than nothing (a wage re-priced to nothing falls on
    no day while it is nothing)."""
    return on_schedule(ob, day) and instalment_cents(ob, day) > 0


def next_on_schedule(ob: Obligation, day: int) -> int:
    """The first day on or after `day` of a repeating obligation's schedule, ignoring its
    status, end and amounts."""
    if day <= ob.first or ob.every == 0:
        return ob.first
    return ob.first + -(-(day - ob.first) // ob.every) * ob.every


def _zero_from(ob: Obligation) -> int | None:
    """The day from which every instalment of `ob` is for nothing, or None."""
    if ob.next_from != -1:
        return ob.next_from if ob.next_cents == 0 else None
    return ob.first if ob.cents == 0 else None


def last_instalment(ob: Obligation) -> int | None:
    """The day the last instalment of `ob` falls (not its `last` day, which may lie between
    instalments); None if it runs until ended."""
    return _last_instalment(ob)


def _last_instalment(ob: Obligation) -> int | None:
    if ob.every == 0:
        return ob.first
    if ob.last is None:
        return None
    return ob.first + (ob.last - ob.first) // ob.every * ob.every


def instalment_cents(ob: Obligation, day: int) -> int:
    """What the instalment of `ob` on `day` is for: `final_cents` on its last instalment when
    that is above 0; `next_cents` from `next_from` when a change of amount is pending (see
    `reprice`); else `cents`. The one place an instalment's amount is read."""
    if ob.final_cents > 0 and day == _last_instalment(ob):
        return ob.final_cents
    if ob.next_from != -1 and day >= ob.next_from:
        return ob.next_cents
    return ob.cents


CARD_WEEK = (0.88, 1.12)             # a week's card purchases, around the level in force (wave 4, C1)


def due_cents(store: Store, ob: Obligation, day: int, priced: int | None = None) -> int:
    """What the instalment of `ob` on `day` takes: `instalment_cents` (as of `priced`, if given, else `day`); for a
    week's card purchases, the level in force times a factor within `CARD_WEEK` drawn for the household and the week
    on a stream of its own, as no two weeks of shopping come to the same (wave 4, C1)."""
    cents = instalment_cents(ob, day if priced is None else priced)
    if ob.payee != CARD:
        return cents
    week = round(cents * _card_factor(store, ob.payer, day))
    return week + 1 if week == round(cents * _card_factor(store, ob.payer, day - 7)) else week   # never last week's


def _card_factor(store: Store, household: str, day: int) -> float:
    return random.Random(f"card-week:{store.seed}:{household}:{day}").uniform(*CARD_WEEK)


def last_cents(ob: Obligation) -> int:
    """What the last instalment of `ob` is for."""
    return ob.final_cents if ob.final_cents > 0 else ob.cents


def _find_due(store: Store, ob_id: str, day: int) -> Due | None:
    found = store.where("dues", obligation=ob_id, day=day)
    return found[0] if found else None


def owed_dues(store: Store, ob_id: str) -> list[Due]:
    """The obligation's dues still owed after their day (arrears and defaulted), in id order."""
    return sorted((d for s in OWED for d in store.where("dues", obligation=ob_id, status=s)), key=lambda d: id_key(d.id))


def ensure_due(store: Store, ob_id: str, day: int, cause: str) -> Due:
    """The one row for this obligation's instalment on `day`, created if absent."""
    due = _find_due(store, ob_id, day)
    if due is None:
        ob = store.get("obligations", ob_id)
        due = Due(store.new_id("du", cause), ob_id, day, due_cents(store, ob, day))
        store.add("dues", due, cause)
        if ob.next_from != -1 and ob.next_from <= day <= store.day:   # the change has come: it is the amount now
            store.set("obligations", ob_id, cause, cents=ob.next_cents, next_cents=0, next_from=-1)
        # a due opened ahead of today (paid toward by hand) is priced by `instalment_cents`; a change
        # still to come stays pending, so it can be taken back from the next day after it
    return due


def reprice(store: Store, ob_id: str, cents: int, from_day: int, cause: str) -> None:
    """Make the instalments of a weekly or other repeating obligation that fall on or after
    `from_day` for `cents`; those before keep their amount. A second change before `from_day`
    replaces the one pending. A due already opened on or after `from_day` and not yet paid
    takes the new amount. `cents` may be 0: an instalment of nothing opens no due and is
    taken from no one. It never changes the obligation's status: a breached one stays breached
    at its new price. Raises ValueError, changing nothing: for an unknown obligation, one
    neither active nor breached, once-only, with a `last` or a `final_cents`; cents not an int of 0 or more; a
    `from_day` that is not a day of its schedule after today; or a due on or after `from_day`
    already paid in full or paid more than `cents` (any due at all, for 0)."""
    if not isinstance(ob_id, str) or not store.has("obligations", ob_id):
        raise ValueError(f"no obligation {ob_id!r}")
    ob = store.get("obligations", ob_id)
    if ob.status not in SCHEDULED or ob.every == 0 or ob.last is not None or ob.final_cents:
        raise ValueError(f"{ob_id} cannot be re-priced: it is {ob.status}, every {ob.every}, last {ob.last}")
    if not _is_int(cents) or cents < 0:
        raise ValueError(f"cents must be an int of 0 or more, got {cents!r}")
    if not _is_int(from_day) or from_day <= store.day or not on_schedule(ob, from_day):
        raise ValueError(f"{from_day!r} is not a day of the schedule of {ob_id} after today")
    later = [d for d in store.where("dues", obligation=ob_id) if d.day >= from_day and d.status != "void"]
    if any(d.status == "paid" or d.paid > cents or cents == 0 for d in later):
        raise ValueError(f"{ob_id} has a due on or after day {from_day} already paid")
    with store.transaction():
        _fold(store, ob, cause)
        store.set("obligations", ob_id, cause, next_cents=cents, next_from=from_day)
        for d in later:
            if d.cents != cents:
                store.set("dues", d.id, cause, cents=cents)


def open_dues(store: Store) -> None:
    for ob in store.all("obligations"):
        _fold(store, ob, "routine:due")
        if falls_on(ob, store.day):
            ensure_due(store, ob.id, store.day, "routine:due")


def cents_now(store: Store, ob: Obligation) -> int:
    """What each instalment of `ob` is for as of today: a change of amount whose day has come
    counts even before the morning folds it in."""
    return ob.next_cents if ob.next_from != -1 and ob.next_from <= store.day else ob.cents


def pending_change(store: Store, ob: Obligation) -> tuple[int, int] | None:
    """(cents, day) of a change of amount announced for `ob` whose day has not yet come, or None."""
    return (ob.next_cents, ob.next_from) if ob.next_from > store.day else None


def _fold(store: Store, ob: Obligation, cause: str) -> None:
    """A change of amount whose day has come is the amount now (when no due was opened on
    that day, as for an instalment of nothing)."""
    if ob.next_from != -1 and ob.next_from <= store.day:
        store.set("obligations", ob.id, cause, cents=ob.next_cents, next_cents=0, next_from=-1)


def people_of(store: Store, account: str) -> list[str]:
    """A household's adults; an org's owner, if it has one; `[]` for anything else."""
    if store.has("households", account):
        return [p for p in store.get("households", account).members
                if not store.has("people", p) or store.get("people", p).age >= ADULT]
    if store.has("orgs", account) and store.get("orgs", account).owner:
        return [store.get("orgs", account).owner]
    return []


# A household's everyday spending is its own card spending (wave 2, A7): with lane B its weekly amount is paid to
# CARD under EVERYDAY, as a bank shows card purchases, and not to a shop that answers for it (`desks.install`). Each
# Saturday's total reads as a bank shows a week's card purchases (`card_memo`); when the account holds less, the
# household spent only what it held that week (a declined card) and nothing is carried (`collect`).
CARD = "outside:card"
CARD_NAME = "Card purchases"
EVERYDAY = "everyday spending by card"


def card_memo(day: int) -> str:
    """What a bank statement shows for a week's card purchases: `week to Sat 7 Mar`."""
    from townsim.town.clock import DAYS, MONTHS, on
    d = on(day)
    return f"week to {DAYS[d.weekday()][:3]} {d.day} {MONTHS[d.month - 1][:3]}"


def unstoppable(ob: Obligation) -> str | None:
    """Why the payer may not stop `ob`, or None: for everyday spending made card spending, that there is nothing to
    stop (wave 2, A7); else `UNSTOPPABLE`."""
    if ob.cannot_stop == "living" and ob.payee == CARD:
        return "that is the household's own card spending, not an agreement; there is nothing to stop."
    return UNSTOPPABLE.get(ob.cannot_stop)


def name_of(store: Store, account: str) -> str:
    """A household's or org's name; a household's savings `savings`; `outside:lettings` gives
    `Lettings`, and CARD `Card purchases`; with lane B, `outside:households` (a shop's takings from beyond the place)
    `Card takings`; anything else, its id."""
    if account == CARD:
        return CARD_NAME
    for table in ("households", "orgs"):
        if store.has(table, account):
            return store.get(table, account).name
    if account.startswith("savings:"):
        return "savings"
    if account == "outside:households":         # a shop's takings from beyond the place, as its bank shows them
        from townsim.town import lane_b
        if lane_b.installed(store):
            return "Card takings"
    if account.startswith("outside:"):
        rest = account.removeprefix("outside:")
        return rest[:1].upper() + rest[1:]
    return account


ADULT = 18                           # a child, under this age, is told nothing: their household's adults are


def weekly_cents(ob: Obligation) -> int:
    """What `ob` comes to in a week: its instalment, for one paid each week; a share of it for one
    paid every so many weeks (a fee every 4 weeks); 0 for one paid once or on other days."""
    if ob.every == 0 or ob.every % 7:
        return 0
    return ob.cents * 7 // ob.every


def how_paid(store: Store, ob: Obligation, out: bool) -> str:
    """How `ob` is paid, for a notice of a change to it, said to its payer (`out`) or payee: `It is
    taken from the household account each Monday, as now.` (`paid into`, for the payee)."""
    from townsim.town.clock import DAYS
    account = ob.payer if out else ob.payee
    name = "household" if store.has("households", account) else name_of(store, account)
    when = f"each {DAYS[ob.first % 7]}" if ob.every == 7 else "on its day"
    return f"It is {'taken from' if out else 'paid into'} the {name} account {when}, as now."


def notify(store: Store, pid: str, text: str, cause: str) -> list[str]:
    """Tell `pid` something in a notice; a child's notice goes to the adults of their household
    instead. The one way a notice is made. The ids of the notices made."""
    if store.has("people", pid) and store.get("people", pid).age < ADULT:
        ids = []
        for adult in people_of(store, store.get("people", pid).household):
            ids.append(store.new_id("n", cause))
            store.add("notices", Notice(ids[-1], store.day, adult, text), cause)
        return ids
    nid = store.new_id("n", cause)
    store.add("notices", Notice(nid, store.day, pid, text), cause)
    return [nid]


# Called with (store, account, notice ids, cause) for each notice made about an account
# (`product` records whose matter it is, once a product is launched).
ON_TELL: list = []


def _lane_b(store: Store) -> bool:
    from townsim.town import lane_b
    return lane_b.installed(store)


def bills_adult(store: Store, account: str) -> list[str]:
    """Who is told of a payment not taken: with lane B, the one adult who deals with the bills (a business's
    owner), as a bank writes to one account holder (wave 4, fix 2, F2-4); else all its people."""
    if not _lane_b(store) or not store.has("households", account):
        return people_of(store, account)
    from townsim.town.bills import holder
    who = holder(store, account)
    return [who] if who else people_of(store, account)


def _tell(store: Store, account: str, text: str, cause: str, to: list[str] | None = None) -> None:
    for person in people_of(store, account) if to is None else to:
        ids = notify(store, person, text, cause)
        for hook in ON_TELL:
            hook(store, account, ids, cause)


def _shown(text: str) -> str:
    from townsim.town.statement import memo   # the one way a memo is shown (statement reads this module)
    return memo(text)


# Called as `hook(store, obligation, cause)` when its payer leaves a service by `stop` (a
# subscription's fee: `product` ends the subscription).
ON_LEAVE: list = []

# Called as `hook(store, obligation, due)` when a due defaults (the outside landlord's notice
# to quit, registered by `ops_deals`).
ON_DEFAULT: list = []

FEE_ON = "late fee on "


def _payment(ob: Obligation, day: int, cents: int) -> str:
    """A due as a notice or record names it, in code's words first: `a payment of <$x> due
    <date> (<memo>)`, or for a late fee `a late fee of <$x> on a payment due <date> (<memo>)`."""
    if ob.penalty and ob.memo.startswith(FEE_ON):
        on = ob.memo[len(FEE_ON):]
        what, sep, when = on.rpartition(" due ")
        if sep:
            return f"a late fee of {money(cents)} on a payment due {when} ({_shown(what)})"
    return f"a payment of {money(cents)} due {date_text(day)} ({_shown(ob.memo)})"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


FEE_EVERY = 28                          # with lane B: one late fee per agreement every four weeks it is behind
FEE_SHARE, FEE_LEAST, FEE_MOST = 10, 500, 2500      # 10% of what is then overdue, $5 to $25


def fees_of(store: Store, ob_id: str) -> list[Obligation]:
    """The late fees charged on `ob_id` with lane B, in id order."""
    return store.where("obligations", of=ob_id)


def fee_cents(overdue: int) -> int:
    return min(FEE_MOST, max(FEE_LEAST, overdue * FEE_SHARE // 100))


def in_default(store: Store, ob_id: str) -> bool:
    """Whether something on `ob_id` has been overdue `DEFAULT_AFTER_DAYS` or more."""
    return any(store.day - d.day >= DEFAULT_AFTER_DAYS for d in owed_dues(store, ob_id))


def public_records(store: Store) -> list[Record]:
    """The public register as anyone reads it: with lane B a default is there only while the agreement is in default;
    once its arrears are paid, or it is taken up again and brought up to date, it is gone (wave 4, fix 2, F2-3)."""
    return [r for r in store.all("records") if not (r.kind == "default" and store.has("obligations", r.about)
                                                    and not in_default(store, r.about))]


def _age_lane_b(store: Store) -> None:
    """With lane B, in proportion (wave 4, fix 2, F2-4): each agreement behind keeps the day it first fell behind;
    from 7 days after it, and every four weeks while anything on it is overdue, one late fee of 10% of what is then
    overdue ($5 to $25), added to what is owed on it, where an organisation is owed and it is not a wage; no notice beyond the one of the day an instalment is missed (the
    organisation's letter carries the totals); a due overdue four weeks defaults, and the agreement is put on the
    public register once, in plain words. Fees and the register only for what is owed under an agreement with someone
    else (`ends == "both"`, kind 2); a payment at the payer's will (`ends == "payer"`, kind 1) is never in arrears
    (`collect`). None of it while time to pay is given (a `Hold`)."""
    held = {h.obligation for h in store.all("holds") if h.until >= store.day}
    for ob in store.all("obligations"):
        if ob.penalty or ob.ends == "payer":     # at the payer's will: nothing is owed on it (wave 4, fix 3)
            continue
        late = owed_dues(store, ob.id)
        if not late:
            if ob.behind >= 0:
                store.set("obligations", ob.id, f"routine:caught-up:{ob.id}", behind=-1)
            continue
        if ob.behind < 0:
            store.set("obligations", ob.id, f"routine:behind:{ob.id}", behind=min(d.day for d in late))
            ob = store.get("obligations", ob.id)
        if ob.id in held:
            continue
        age = store.day - ob.behind
        owed = ob.ends == "both"            # owed under an agreement with someone else (kind 2: `stop` breaches it)
        charges = owed and ob.kind != "wage" and store.has("orgs", ob.payee)    # an organisation's terms; not a wage
        if charges and age >= FEE_AFTER_DAYS and (age - FEE_AFTER_DAYS) % FEE_EVERY == 0:
            cause = f"routine:late-fee:{ob.id}:{store.day}"
            fee = create(store, kind="bill", payer=ob.payer, payee=ob.payee,
                         cents=fee_cents(sum(d.cents - d.paid for d in late)), first=store.day,
                         memo=f"{FEE_ON}{ob.memo}", ends="both", made_by="routine",
                         cause=cause, penalty=True)
            store.set("obligations", fee, cause, of=ob.id)
        for due in late:
            if due.status != "arrears" or store.day - due.day < DEFAULT_AFTER_DAYS:
                continue
            cause = f"routine:default:{due.id}"
            store.set("dues", due.id, cause, status="defaulted")
            if owed and not store.where("records", kind="default", about=ob.id):
                text = (f"Payments overdue more than four weeks: {name_of(store, ob.payer)} to "
                        f"{name_of(store, ob.payee)} ({_shown(ob.memo)}), since {date_text(due.day)}.")
                store.add("records", Record(store.new_id("rec", cause), store.day, "default", ob.id, text), cause)
            for hook in ON_DEFAULT:
                hook(store, ob, due)


def fee_waits(store: Store, fee: Obligation) -> bool:
    """With lane B, whether a late fee waits rather than being taken (wave 4, fix 2, F2-4): it is paid when the payer
    pays what they owe on its agreement, or taken with an instalment of it that the bank has taken today with nothing
    on it overdue (fees are collected after instalments); or once the agreement is over with nothing owed on it."""
    if not fee.of or not store.has("obligations", fee.of):
        return False
    ob = store.get("obligations", fee.of)
    if owed_dues(store, ob.id) or held_back(ob, store.day) or ob.status in ("stopped", "breached"):
        return True
    if ob.status == "finished":
        return False
    return not [d for d in store.where("dues", obligation=ob.id, day=store.day) if d.status == "paid"]


def age_arrears(store: Store) -> None:
    """Charge the late fee, send the two-weeks notice, and default, each once, on dues in arrears; none
    of it, while time to pay is given on the obligation (a `Hold`), on its dues. With lane B, `_age_lane_b`."""
    if _lane_b(store):
        return _age_lane_b(store)
    held = {h.obligation for h in store.all("holds") if h.until >= store.day}
    for due in store.where("dues", status="arrears"):
        if due.obligation in held:
            continue
        ob = store.get("obligations", due.obligation)
        age = store.day - due.day
        when = date_text(due.day)
        if age >= FEE_AFTER_DAYS and not due.fee_charged and not ob.penalty:
            cause = f"routine:late-fee:{due.id}"
            fee = create(store, kind="bill", payer=ob.payer, payee=ob.payee, cents=LATE_FEE_CENTS,
                         first=store.day, memo=f"{FEE_ON}{ob.memo} due {when}", ends="both",
                         made_by="routine", cause=cause, penalty=True)
            store.set("dues", due.id, cause, fee_charged=True)
            _tell(store, ob.payer, f"A late fee of {money(LATE_FEE_CENTS)} has been added to "
                                   f"{_payment(ob, due.day, due.cents - due.paid)}, which has not been paid.", cause)
        if age >= NOTICE_AFTER_DAYS and not due.notice_sent:
            cause = f"routine:notice:{due.id}"
            store.set("dues", due.id, cause, notice_sent=True)
            _tell(store, ob.payer, f"{_cap(_payment(ob, due.day, due.cents - due.paid))} is now two weeks overdue.",
                  cause)
        if age >= DEFAULT_AFTER_DAYS:
            cause = f"routine:default:{due.id}"
            store.set("dues", due.id, cause, status="defaulted")
            text = f"{name_of(store, ob.payer)} defaulted on {_payment(ob, due.day, due.cents - due.paid)}."
            store.add("records", Record(store.new_id("rec", cause), store.day, "default", ob.payer, text), cause)
            for hook in ON_DEFAULT:
                hook(store, ob, due)


def _tell_not_taken(store: Store, ob: Obligation, due: Due, remainder: int, cause: str) -> None:
    """Tell the payer a due went to arrears: why, for one they stopped; else what the account held."""
    if held_back(ob) and ob.stopped_on >= 0:
        text = (f"{_cap(_shown(ob.memo))}, {money(remainder)}, due {date_text(due.day)}, was not taken: "
                f"you stopped it on {date_text(ob.stopped_on)}. It is owed.")
    else:
        text = f"{_cap(_payment(ob, due.day, remainder))} could not be taken."
        if _not_taken_later(store, ob):
            text += " It is not taken later; the next is taken on its day."
        if not held_back(ob, due.day):
            text += f" The {name_of(store, ob.payer)} account held {money(store.balance(ob.payer))}."
            savings = f"savings:{ob.payer}"
            if store.ledger.has(savings):
                text += f" Its savings held {money(store.balance(savings))}."
    _tell(store, ob.payer, text, cause, to=bills_adult(store, ob.payer))     # one notice, to one adult (F2-4)


def _not_taken_later(store: Store, ob: Obligation) -> bool:
    """With lane B, a standing payment the payer set up at their own will (kind 1: `ends == "payer"`; to anyone, their
    savings included): an instalment it cannot take is simply not taken, never owed (wave 4, fix 3). A task's bill,
    also at the payer's will, goes to arrears as before: its task is stopped on it (`tasks.complete_due`)."""
    return ob.kind == "standing" and ob.ends == "payer" and _lane_b(store)


def _collect_order(store: Store, due: Due) -> tuple:
    ob = store.get("obligations", due.obligation)
    return (ob.kind != "wage", bool(ob.of), due.day, KIND_ORDER.index(ob.kind), id_key(due.id))   # fees last (F2-4)


def collect(store: Store) -> None:
    """Take every instalment owed up to today in full, or leave it owed. A due that goes to
    arrears for the first time is told to the payer's people, and so is one taken after it
    went to arrears. A breached obligation's dues are not taken: they go to arrears on their day.

    Wages go first so they land before anything is taken; then oldest first.
    """
    waiting = [d for status in ("due",) + OWED for d in store.where("dues", status=status) if d.day <= store.day]
    for due in sorted(waiting, key=lambda d: _collect_order(store, d)):
        ob = store.get("obligations", due.obligation)
        cause = f"routine:collect:{due.id}"
        remainder = due.cents - due.paid
        if remainder < 0:
            store.engine_errors.append(f"{due.id} has paid {due.paid} of {due.cents} cents")
        if after_its_end(ob, due.day):           # never: `stop` and `end` void such dues
            store.engine_errors.append(f"{due.id} on day {due.day} falls after its obligation {ob.id} "
                                       f"stopped or ended; nothing was taken")
            continue
        account = store.ledger.accounts[ob.payer]
        if ob.payee == CARD and remainder > 0 and account.balance < remainder and not account.allow_credit:
            _declined(store, ob, due, remainder, cause)
            continue
        if remainder > 0 and ob.penalty and fee_waits(store, ob):     # paid by hand, or with a taken instalment
            if due.status == "due":
                store.set("dues", due.id, cause, status="arrears")
            continue
        if remainder > 0 and (held_back(ob, due.day) or (account.balance < remainder and not account.allow_credit)):
            if due.status == "due" and _not_taken_later(store, ob) and due.paid == 0:
                store.set("dues", due.id, cause, status="void")      # at the payer's will: simply not taken (fix 3)
                _tell_not_taken(store, ob, due, remainder, cause)
                if ob.status == "active" and due.day == _last_instalment(ob):
                    store.set("obligations", ob.id, cause, status="finished")
            elif due.status == "due":
                store.set("dues", due.id, cause, status="arrears")
                _tell_not_taken(store, ob, due, remainder, cause)
            continue
        owed = due.status in OWED
        if remainder > 0:
            memo = card_memo(due.day) if ob.payee == CARD else ob.memo if ob.penalty else f"{ob.memo}, due {date_text(due.day)}"
            store.transfer(ob.payer, ob.payee, remainder, memo, cause)
            store.set("dues", due.id, cause, paid=due.cents)
        store.set("dues", due.id, cause, status="paid")
        if ob.status == "active" and due.day == _last_instalment(ob):
            store.set("obligations", ob.id, cause, status="finished")
        full = paid_in_full(store, ob.id)
        if owed and remainder > 0:           # one notice: what was taken, and that it is settled if it is
            _tell(store, ob.payer, f"{_cap(_payment(ob, due.day, remainder))} was taken on {date_text(store.day)}."
                                   + (f" {full}" if full else ""), cause)
        elif full:
            _tell(store, ob.payer, full, cause)


def _declined(store: Store, ob: Obligation, due: Due, remainder: int, cause: str) -> None:
    """A week's card spending when the account holds less than it (wave 2, B8): the household spends only what the
    account holds, the card is declined after that, and nothing is owed or carried; its adults are told in one line."""
    took = max(0, store.balance(ob.payer))
    if took > 0:
        store.transfer(ob.payer, ob.payee, took, card_memo(due.day), cause)
    spent = due.paid + took
    store.set("dues", due.id, cause, cents=spent, paid=spent, status="paid" if spent else "void")
    _tell(store, ob.payer, f"Card purchases in the {card_memo(due.day)} came to {money(spent)}: the account "
                           f"held no more, and the card was declined after that.", cause)


def after_its_end(ob: Obligation, day: int) -> bool:
    """Whether `day` lies after the last day of `ob`, or after the day it was stopped (left or
    stopped by its payer; a breach keeps its schedule)."""
    return (ob.last is not None and day > ob.last) or (ob.status == "stopped" and 0 <= ob.stopped_on < day)


def upcoming(store: Store, account: str, ahead: int = 7) -> list[Upcoming]:
    """What `account` pays or is paid from today to `today + ahead`, plus all arrears,
    soonest first, each with what remains. Changes nothing."""
    obs = {o.id: o for o in sorted(store.where("obligations", payer=account) + store.where("obligations", payee=account),
                                   key=lambda o: id_key(o.id))}
    end = store.day + ahead
    found: dict[tuple[str, int], int] = {}
    for ob in obs.values():
        for due in owed_dues(store, ob.id) + store.where("dues", obligation=ob.id, status="due"):
            if due.status in OWED or due.day <= end:
                found[(ob.id, due.day)] = due.cents - due.paid
        if ob.status in SCHEDULED:
            for day in range(store.day, end + 1):
                if falls_on(ob, day) and _find_due(store, ob.id, day) is None:
                    found[(ob.id, day)] = instalment_cents(ob, day)
    rows = []
    for (ob_id, day), cents in found.items():
        ob = obs[ob_id]
        out = ob.payer == account
        rows.append(Upcoming(day, ob_id, ob.payee if out else ob.payer, cents, ob.memo, out))
    rows.sort(key=lambda u: (u.day, KIND_ORDER.index(obs[u.obligation].kind), id_key(u.obligation)))
    return rows


def left_on(store: Store, ob: Obligation, day: int) -> int:
    """What is still to be taken on `ob`'s instalment of `day`: its open due less what was paid toward it ahead, or
    the instalment as it falls when no due is open (the one source for every view of what is still to be taken)."""
    due = _find_due(store, ob.id, day)
    if due is not None and due.status == "due":
        return due.cents - due.paid
    return instalment_cents(ob, day)


def _instalment_days(ob: Obligation, today: int) -> Iterator[int]:
    """The days from `today` on which an instalment of an active or breached obligation falls, in order."""
    if ob.status not in SCHEDULED:
        return
    if ob.every == 0:
        if ob.first >= today:
            yield ob.first
        return
    day = ob.first if today <= ob.first else ob.first + -(-(today - ob.first) // ob.every) * ob.every
    zero = _zero_from(ob)
    while (ob.last is None or day <= ob.last) and (zero is None or day < zero):
        if instalment_cents(ob, day) > 0:
            yield day
        day += ob.every


def next_instalment(store: Store, ob: Obligation) -> int | None:
    """The earliest instalment of `ob` from today on not yet fully paid: an open due, or
    else the first day it falls with no due opened yet."""
    open_days = [d.day for d in store.where("dues", obligation=ob.id, status="due")
                 if d.day >= store.day and d.paid < d.cents]
    best = min(open_days) if open_days else None
    for day in _instalment_days(ob, store.day):
        if best is not None and day >= best:
            break
        if _find_due(store, ob.id, day) is None:
            return day
    return best


AHEAD_DAYS = 7      # how far ahead a payment by hand can count toward an instalment


def owed_now(store: Store, ob: Obligation, ahead: int | None = None) -> int:
    """What is owed on `ob` now: its arrears, and what is left on its next instalment, whenever that falls (not after
    its `last`); with `ahead`, only when it falls within that many days. The most a request tied to it asks (wave 4,
    A3), and, `ahead` AHEAD_DAYS, the most accepting one pays (fix 1, I4)."""
    late = sum(d.cents - d.paid for d in owed_dues(store, ob.id))
    nxt = next_instalment(store, ob)
    if nxt is None or (ob.last is not None and nxt > ob.last) or (ahead is not None and nxt > store.day + ahead):
        return late
    return late + left_on(store, ob, nxt)


def pay(store: Store, payer: str, payee: str, cents: int, memo: str, cause: str,
        ref: str | None = None, match: bool | Literal["arrears"] = True, toward: str | None = None,
        ahead: int | None = AHEAD_DAYS) -> list[Match]:
    """Pay `cents` from `payer` to `payee` in one transfer and count it toward what the payer
    owes the payee: arrears oldest first, then the single next instalment. With `ref`, only
    that obligation. What is left over is an ordinary payment. With `match="arrears"` it
    counts toward arrears only, never toward an instalment not yet owed. With `match=False`
    it is only the transfer: no due is touched and nothing is returned. `ref` may only be
    given with `match=True`. With `toward`, an obligation's id, it counts toward that
    obligation alone though it is owed to `payee` from another account (a wage the payer's
    owner pays by hand from another account of theirs). Nothing is ever counted toward an
    instalment after an obligation's `last`. `ahead` is how far ahead the next instalment may fall (None: any day,
    for a request tied to it, `owed_now`). Changes nothing if it raises."""
    if match not in (True, False, "arrears"):
        raise ValueError(f"match must be True, False or 'arrears', got {match!r}")
    if ref is not None and match is not True:
        raise ValueError(f"ref {ref!r} names what to count toward, but match is {match!r}")
    if not _is_int(cents) or cents <= 0:
        raise ValueError(f"cents must be a positive int, got {cents!r}")
    for account in (payer, payee):
        if not store.ledger.has(account):
            raise ValueError(f"no ledger account {account!r}")
    if payer == payee:
        raise ValueError(f"payer and payee are both {payer!r}")
    account = store.ledger.accounts[payer]
    if account.balance < cents and not account.allow_credit:
        raise Overdraft(f"{payer} has {account.balance}, cannot pay {cents} to {payee} ({memo})")
    if not match:
        store.transfer(payer, payee, cents, memo, cause)
        return []
    obs = [o for o in store.where("obligations", payer=payer) if o.payee == payee]
    if toward is not None:
        if ref is not None or not store.has("obligations", toward) or store.get("obligations", toward).payee != payee:
            raise ValueError(f"{toward!r} is not an obligation owed to {payee}, or ref is given too")
        obs = [store.get("obligations", toward)]
    if ref is not None:
        obs = [o for o in obs if o.id == ref]
        if not obs:
            raise ValueError(f"{ref!r} is not an obligation from {payer} to {payee}")
    if (ref is not None or toward is not None) and _lane_b(store):    # its late fees after its instalments (F2-4)
        obs += [f for f in fees_of(store, obs[0].id) if f.payer == payer]
    plan = _plan(store, obs, cents, match, ahead)
    if plan:
        memo += " (counted toward " + "; ".join(f"{ob.memo} due {date_text(day)}" for ob, day, _ in plan) + ")"
    with store.transaction():
        store.transfer(payer, payee, cents, memo, cause)
        return _count(store, plan, cause)


def _plan(store: Store, obs: list[Obligation], cents: int,
          match: bool | Literal["arrears"], ahead: int | None = AHEAD_DAYS) -> list[tuple[Obligation, int, int]]:
    """(obligation, day, cents counted) for `cents` paid toward `obs`: arrears oldest first,
    then, unless `match` is `arrears`, the single next instalment, if it falls within `ahead`
    days of today (any day ahead for None: only `repay`, which shortens a schedule from its
    end). Never a day after an obligation's `last`. Changes nothing."""
    by_id = {o.id: o for o in obs}
    plan: list[tuple[Obligation, int, int]] = []
    left = cents
    arrears = [d for ob_id in by_id for d in owed_dues(store, ob_id)]
    fees_last = _lane_b(store)          # with lane B: instalments oldest first, then late fees (wave 4, fix 2, F2-4)
    arrears.sort(key=lambda d: (fees_last and bool(by_id[d.obligation].of), d.day,
                                KIND_ORDER.index(by_id[d.obligation].kind), id_key(d.obligation)))
    for due in arrears:
        take = min(left, due.cents - due.paid)
        if take > 0:
            plan.append((by_id[due.obligation], due.day, take))
            left -= take
    if left > 0 and match is True:
        nexts = [(day, KIND_ORDER.index(o.kind), id_key(o.id), o) for o in obs
                 if not o.of and (day := next_instalment(store, o)) is not None and (o.last is None or day <= o.last)
                 and (ahead is None or day <= store.day + ahead)]
        if nexts:
            day, _, _, ob = min(nexts, key=lambda n: n[:3])
            due = _find_due(store, ob.id, day)
            owed = instalment_cents(ob, day) if due is None else due.cents - due.paid
            plan.append((ob, day, min(left, owed)))
    return plan


def could_take(store: Store, payer: str, payee: str) -> list[Obligation]:
    """The obligations from `payer` to `payee` that a payment by hand naming none of them could count toward (`pay`):
    each with arrears, or with its next instalment within `AHEAD_DAYS` of today and not after its `last`; by id."""
    out = []
    for o in sorted(store.where("obligations", payer=payer), key=lambda o: id_key(o.id)):
        if o.payee != payee:
            continue
        nxt = next_instalment(store, o)
        if owed_dues(store, o.id) or (nxt is not None and (o.last is None or nxt <= o.last)
                                      and nxt <= store.day + AHEAD_DAYS):
            out.append(o)
    return out


def owed_sums(store: Store, ob: Obligation) -> set[int]:
    """What a payment by hand would settle on `ob` exactly: all its arrears, its next instalment (what is left on it)
    within `AHEAD_DAYS`, or both."""
    late = sum(d.cents - d.paid for d in owed_dues(store, ob.id))
    nxt = next_instalment(store, ob)
    ahead = left_on(store, ob, nxt) if nxt is not None and nxt <= store.day + AHEAD_DAYS and \
        (ob.last is None or nxt <= ob.last) else 0
    return {c for c in (late, ahead, late + ahead) if c > 0}


def _count(store: Store, plan: list[tuple[Obligation, int, int]], cause: str) -> list[Match]:
    """Mark each planned part as paid on its due, opening the due if need be."""
    matches = []
    for ob, day, take in plan:
        due = ensure_due(store, ob.id, day, cause)
        store.set("dues", due.id, cause, paid=due.paid + take)
        if due.paid >= due.cents:
            owed = due.status in OWED
            store.set("dues", due.id, cause, status="paid")
            now = store.get("obligations", ob.id)
            if now.status == "active" and due.day == _last_instalment(now):
                store.set("obligations", ob.id, cause, status="finished")
            elif now.status == "breached" and not _left_to_pay(store, now):
                store.set("obligations", ob.id, cause, status="finished")     # a breach paid off in full
            settled(store, ob.id, owed, cause)
        matches.append(Match(due.id, take))
    return matches


def paid_in_full(store: Store, ob_id: str) -> str:
    """`<Memo> is paid in full.` when `ob` is a loan, an agreement with an end or a repair bill
    (a bill for work done) that is finished with nothing still owed; else "". Never for a late
    fee, nor any other bill that falls once."""
    ob = store.get("obligations", ob_id)
    whole = ob.kind == "loan" or (ob.kind == "agreement" and ob.last is not None) or \
        (ob.kind == "bill" and ob.cannot_stop == "work" and not ob.penalty)
    if ob.status == "finished" and whole and not owed_dues(store, ob_id):
        return f"{_cap(_shown(ob.memo))} is paid in full."
    return ""


def settled(store: Store, ob_id: str, was_owed: bool, cause: str) -> None:
    """Tell the payer's people when a payment by hand or a repayment settles something of theirs
    (design 3.3): that it is paid in full (`paid_in_full`), or, when it cleared the last of what
    was overdue on it, `<memo> is up to date.` (What collection settles is told by `collect`.)"""
    ob = store.get("obligations", ob_id)
    full = paid_in_full(store, ob_id)
    if full:
        _tell(store, ob.payer, full, cause)
    elif was_owed and not owed_dues(store, ob_id) and not ob.penalty:
        _tell(store, ob.payer, f"{_cap(_shown(ob.memo))} is up to date.", cause)


def count_toward(store: Store, ob_id: str, cents: int, cause: str) -> list[Match]:
    """Count `cents` already paid by other means toward the obligation `ob_id`, as `pay`
    would count a payment toward it: arrears oldest first, then the single next instalment,
    nothing beyond. No money moves here; the caller has moved it, in a transfer with the
    same cause. Raises ValueError, changing nothing, for an unknown obligation or cents not
    a positive int."""
    if not isinstance(ob_id, str) or not store.has("obligations", ob_id):
        raise ValueError(f"no obligation {ob_id!r}")
    if not _is_int(cents) or cents <= 0:
        raise ValueError(f"cents must be a positive int, got {cents!r}")
    plan = _plan(store, [store.get("obligations", ob_id)], cents, True)
    with store.transaction():
        return _count(store, plan, cause)


def stop(store: Store, ob_id: str, by: str, cause: str) -> str:
    """End an active obligation for its payer `by`, recording the day (`stopped_on`).

    Returns `stopped` (the payer may end it), `left` (leaving a service) or `breach`
    (an agreement both made: it is breached and a record says so; it still falls due,
    but nothing is taken automatically, and its dues stand). On a stop or a leaving, a due
    dated today or earlier that is still owed stays owed (and is still collected); a due
    dated after today, opened ahead by a payment by hand, is void, as `end` leaves one, and
    what was counted toward it stays with the payee, both sides told. Raises ValueError,
    changing nothing, if `by` is not the payer, the obligation is not active, or it is one
    its payer may not stop (`cannot_stop`).
    """
    if not store.has("obligations", ob_id):
        raise ValueError(f"no obligation {ob_id!r}")
    ob = store.get("obligations", ob_id)
    if by != ob.payer:
        raise ValueError(f"{by!r} does not pay {ob_id}")
    if ob.status != "active":
        raise ValueError(f"{ob_id} is {ob.status}, not active")
    if ob.cannot_stop:
        raise ValueError(f"{ob_id} cannot be stopped: {unstoppable(ob)}")
    with store.transaction():
        store.set("obligations", ob_id, cause, stopped_on=store.day)
        if ob.ends == "both":           # owed under an agreement: the bank stops taking it; it still falls due
            store.set("obligations", ob_id, cause, status="breached", **({"resumes_on": -1} if ob.resumes_on >= 0 else {}))
            what = (f"the rent to {name_of(store, ob.payee)}" if ob.kind == "rent"
                    else f"an agreement with {name_of(store, ob.payee)}")
            text = f"{name_of(store, ob.payer)} stopped paying {what} ({_shown(ob.memo)})."
            if not _lane_b(store):          # a stop is nobody else's business (wave 4, fix 2, F2-3)
                store.add("records", Record(store.new_id("rec", cause), store.day, "breach", ob.payer, text), cause)
            return "breach"
        _void_after(store, ob, store.day, cause)
        store.set("obligations", ob_id, cause, status="stopped")
        if ob.ends == "payer":
            return "stopped"
        for hook in ON_LEAVE:
            hook(store, ob, cause)
        return "left"


def held_back(ob: Obligation, day: int | None = None) -> bool:
    """Whether the bank takes nothing for `ob` by itself (for its due of `day`): its payer stopped its payment (it is
    owed under an agreement, so it still falls due: wave 4, A2 corrected), or, set up again, the due falls before the
    day the bank takes it again from (`resumes_on`): that one is paid by hand."""
    return ob.status == "breached" or (day is not None and ob.resumes_on > day)


def restart(store: Store, ob_id: str, day: int, cause: str) -> int:
    """Set up again the bank's taking of `ob_id`, whose payment its payer stopped: from its first instalment on or
    after `day`, which is returned; from then it is active again. What fell due before stays owed, paid by hand. Raises
    ValueError, changing nothing, for one not stopped so or with no instalment from `day`."""
    ob = store.get("obligations", ob_id)
    if ob.status != "breached" or ob.stopped_on < 0:
        raise ValueError(f"{ob_id} is {ob.status}, not stopped by its payer")
    first = next(iter(_instalment_days(ob, day)), None)
    if first is None:
        raise ValueError(f"{ob_id} has no instalment from day {day}")
    store.set("obligations", ob_id, cause, resumes_on=first)
    if first <= store.day:
        resume_due(store)
    return first


def resume_due(store: Store) -> None:
    """Each obligation set up again whose day has come is active again: the bank takes it from that day."""
    for ob in store.where("obligations", status="breached"):
        if 0 <= ob.resumes_on <= store.day:
            store.set("obligations", ob.id, f"routine:resume:{ob.id}", status="active", stopped_on=-1)


def instalment_days(ob: Obligation, today: int, n: int) -> list[int]:
    """The first `n` days from `today` on which an instalment of an active or breached
    obligation falls, in order (fewer if it ends first)."""
    out: list[int] = []
    for day in _instalment_days(ob, today):
        if len(out) >= n:
            break
        out.append(day)
    return out


def end(store: Store, ob_id: str, last_day: int, cause: str) -> None:
    """End a weekly or other repeating obligation after `last_day`: no instalment falls after
    it. Dues already opened stand. A once-only obligation due after `last_day` is finished
    without falling. Any other once-only obligation, one no longer active or breached,
    or one already ending on or before `last_day` is left as it is. An obligation with
    nothing owed and no instalment left from today is finished. Raises ValueError, changing
    nothing, for an unknown id or a `last_day` before today."""
    if not isinstance(ob_id, str) or not store.has("obligations", ob_id):
        raise ValueError(f"no obligation {ob_id!r}")
    if not _is_int(last_day) or last_day < store.day:
        raise ValueError(f"last_day must be an int >= today ({store.day}), got {last_day!r}")
    ob = store.get("obligations", ob_id)
    if ob.every == 0 and ob.status in SCHEDULED and ob.first > last_day:
        with store.transaction():        # a single payment after the day never falls
            for due in store.where("dues", obligation=ob_id):
                if due.status != "void":
                    store.set("dues", due.id, cause, status="void")
                    if due.paid > 0:
                        _kept(store, ob, due, cause)
            store.set("obligations", ob_id, cause, status="finished")
        return
    if ob.every == 0 or ob.status not in SCHEDULED or (ob.last is not None and ob.last <= last_day):
        return
    with store.transaction():
        _void_after(store, ob, last_day, cause)
        if last_day < ob.first:          # no instalment ever falls
            store.set("obligations", ob_id, cause, status="finished")
            return
        before = _last_instalment(ob)
        store.set("obligations", ob_id, cause, last=last_day)
        if ob.final_cents and _last_instalment(store.get("obligations", ob_id)) != before:
            store.set("obligations", ob_id, cause, final_cents=0)     # the instalment that differed no longer falls
        if not _left_to_pay(store, store.get("obligations", ob_id)):
            store.set("obligations", ob_id, cause, status="finished")


def _void_after(store: Store, ob: Obligation, last_day: int, cause: str) -> None:
    """Void the dues of `ob` dated after `last_day` (opened early by a payment by hand); what
    was counted toward each stays with the payee, and both sides are told."""
    for due in store.where("dues", obligation=ob.id):
        if due.day > last_day and due.status != "void":
            store.set("dues", due.id, cause, status="void")
            if due.paid > 0:
                _kept(store, ob, due, cause)


def _kept(store: Store, ob: Obligation, due: Due, cause: str) -> None:
    """Tell both sides that what was paid ahead toward a due no longer falling stays paid."""
    what = f"{money(due.paid)} already paid toward {_shown(ob.memo)} due {date_text(due.day)}"
    _tell(store, ob.payer, f"{what} stays with {name_of(store, ob.payee)}.", cause)
    _tell(store, ob.payee, f"{what} is yours to keep.", cause)


def latest_paid(store: Store, ob_id: str) -> int | None:
    """The day of the latest due of `ob_id` that is fully paid, or None."""
    days = [d.day for d in store.where("dues", obligation=ob_id) if d.status != "void" and d.paid >= d.cents]
    return max(days) if days else None


def _left_to_pay(store: Store, ob: Obligation) -> bool:
    """Whether anything of `ob` is still owed or still to fall due: a due not yet paid, or an
    instalment from today with no due opened for it."""
    if any(d.status in ("due",) + OWED for d in store.where("dues", obligation=ob.id)):
        return True
    for day in _instalment_days(ob, store.day):      # dues opened ahead are few, so this ends soon
        if _find_due(store, ob.id, day) is None:
            return True
    return False


def outstanding(store: Store, ob: Obligation) -> int:
    """What is still owed on `ob`: what is unpaid on its dues not void or paid, and every
    instalment still to fall from today with no due opened for it. One that runs until ended
    owes only its first instalment not yet opened beyond its open dues, so it never owes
    nothing while it runs."""
    owed = sum(d.cents - d.paid for d in store.where("dues", obligation=ob.id) if d.status in ("due",) + OWED)
    if ob.status not in SCHEDULED:
        return owed
    for day in _instalment_days(ob, store.day):
        if _find_due(store, ob.id, day) is None:
            owed += instalment_cents(ob, day)
            if ob.last is None:          # one that runs until ended: its next instalment not yet opened
                break
    return owed


def _forward(store: Store, ob: Obligation, cents: int) -> tuple[list[tuple[Obligation, int, int]], int]:
    """(plan, cents left over) for `cents` paid ahead on an agreement: its arrears oldest first,
    then its instalments in order from today, each in full before the next, none void and none
    after `last`; one that runs until ended, only up to its next instalment with no due opened."""
    plan = _plan(store, [ob], cents, "arrears")
    left = cents - sum(take for _, _, take in plan)
    for day in _instalment_days(ob, store.day):
        if left <= 0:
            break
        due = _find_due(store, ob.id, day)
        if due is not None and due.status != "due":
            continue
        owe = instalment_cents(ob, day) if due is None else due.cents - due.paid
        take = min(left, owe)
        if take > 0:
            plan.append((ob, day, take))
            left -= take
        if ob.last is None and due is None:
            break
    return plan, left


def open_ended(ob: Obligation) -> bool:
    """Whether `ob` repeats with no last day: it runs until ended."""
    return ob.every > 0 and ob.last is None


def _repay_plan(store: Store, ob: Obligation, cents: int):
    """(plan, last, final_cents, cents left over) for `cents` repaid on `ob`, as `repay`
    describes; changes nothing. Whatever is left over cannot be counted toward anything."""
    last, final = ob.last, ob.final_cents
    if ob.status not in SCHEDULED:
        plan = _plan(store, [ob], cents, "arrears")
        plan += _open_dues(store, ob, cents - sum(take for _, _, take in plan))
        return plan, last, final, cents - sum(take for _, _, take in plan)
    if open_ended(ob):                   # arrears and the next instalment within the week, as by hand
        plan = _plan(store, [ob], cents, True)
        return plan, last, final, cents - sum(take for _, _, take in plan)
    if ob.kind == "agreement":           # paid ahead day by day, never from its end
        plan, left = _forward(store, ob, cents)
        return plan, last, final, left
    nxt = next_instalment(store, ob)
    plan = _plan(store, [ob], cents, True, None)
    left = cents - sum(take for _, _, take in plan)
    end_day = _last_instalment(ob) if ob.every > 0 and ob.last is not None else None
    while left > 0 and end_day is not None and nxt is not None and end_day > nxt \
            and _find_due(store, ob.id, end_day) is None:
        sum_ = final if final > 0 else ob.cents        # only the last instalment can differ
        if left < sum_:
            final, left = sum_ - left, 0
            break
        left -= sum_
        end_day -= ob.every
        last, final = end_day, 0
    return plan, last, final, left


def _open_dues(store: Store, ob: Obligation, cents: int) -> list[tuple[Obligation, int, int]]:
    """(obligation, day, cents) toward the dues of `ob` still open (`due`), oldest first."""
    plan = []
    for due in sorted(store.where("dues", obligation=ob.id, status="due"), key=lambda d: d.day):
        take = min(cents, due.cents - due.paid)
        if take > 0:
            plan.append((ob, due.day, take))
            cents -= take
    return plan


def repayable(store: Store, ob: Obligation) -> int:
    """The most `repay` can count on `ob` today: for one that runs until ended, its arrears
    and its next instalment within the week; for any other, all that is still owed."""
    return MAX_REPAY - _repay_plan(store, ob, MAX_REPAY)[3]


MAX_REPAY = 10 ** 12


def repay(store: Store, ob_id: str, cents: int, cause: str) -> list[Match]:
    """Pay `cents` on `ob_id` from its payer to its payee in one transfer, ahead of its days.
    A loan: toward its arrears oldest first, then its next instalment, then whole instalments
    taken off the end of its schedule (`last` moving one period earlier each time, the last at
    its own sum); a remainder smaller than the last instalment then remaining makes that one
    smaller (`final_cents`). An agreement with an end, which both sides may end early, is paid
    ahead instalment by instalment from today (`_forward`), so that what was paid ahead of an
    ending is on the dues it was for. One that runs until ended takes its arrears and at most
    its next instalment within the week, as a payment by hand would, and is never finished by
    a repayment. Any other obligation with nothing left to pay is finished. Nothing is counted
    toward a void due or a day after `last`. Returns what was counted toward dues. Raises
    ValueError, changing nothing, for an unknown obligation, cents not a positive int, or more
    than `repayable`; `Overdraft` if the payer cannot pay it."""
    if not isinstance(ob_id, str) or not store.has("obligations", ob_id):
        raise ValueError(f"no obligation {ob_id!r}")
    if not _is_int(cents) or cents <= 0:
        raise ValueError(f"cents must be a positive int, got {cents!r}")
    ob = store.get("obligations", ob_id)
    plan, last, final, left = _repay_plan(store, ob, cents)
    if left > 0:
        raise ValueError(f"{cents} is more than the {repayable(store, ob)} that can be repaid on {ob_id}")
    account = store.ledger.accounts[ob.payer]
    if account.balance < cents and not account.allow_credit:
        raise Overdraft(f"{ob.payer} has {account.balance}, cannot repay {cents} on {ob_id}")
    with store.transaction():
        store.transfer(ob.payer, ob.payee, cents, f"repayment of {ob.memo}", cause)
        matches = _count(store, plan, cause)
        if (last, final) != (ob.last, ob.final_cents):
            store.set("obligations", ob.id, cause, last=last, final_cents=final)
        ob = store.get("obligations", ob.id)
        if ob.status in SCHEDULED and not open_ended(ob) and outstanding(store, ob) == 0:
            store.set("obligations", ob.id, cause, status="finished")
            settled(store, ob.id, False, cause)
        return matches
