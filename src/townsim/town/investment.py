"""The investor's agreement with the firm (lane B): a term, and a review on paying clients and fees received; or,
in a run opened in use, a round of 78 weeks (`round`) with no review.

The generated investment in the software firm is weekly with no end. With lane B it reads as such agreements
do: weekly until a Monday drawn by seed between 8 and 12 weeks after day 0 (`term`, at install), "renewal to
be reviewed on paying clients and fees received". On that morning, before anything is collected, the review
applies a fixed table (`review`, first in the routine): fees received over the last four weeks against the
firm's weekly wage bill; at or above a third, renewed for 26 weeks at the same amount; below that and above
nothing, renewed for 8 weeks at half; nothing, not renewed. The investor tells the firm's owner in a letter
with what the books then show in its own sentences. Nothing else about the firm or its sales changes.
"""

from __future__ import annotations

import builtins
import random

from townsim.town import obligations
from townsim.town.clock import DAYS, MONTHS, on
from townsim.town.entities import Message
from townsim.town.obligations import money
from townsim.town.store import Store

TERM_WEEKS = (8, 12)        # a first review of seed funding two to three months after launch
RENEWED = ((3, 26, 1.0), (0, 8, 0.5))        # fees at or above wages / n (n=3; n=0: above nothing): weeks, share
REVIEW = "renewal to be reviewed on paying clients and fees received"
# The opening in use (`in_use.open`): a round agreed some weeks before the launch, weekly for 78 weeks from it, with
# the next round to be discussed on what the investor reads. A seed-funded firm has 12 to 24 months of runway (the
# realism review's finding 4); 18 months is the middle, a judgement. No table and no bar: `review` never fires.
ROUND_WEEKS = 78
ROUND = "the next round to be discussed on clients, use and fees received"
ROUND_MARK = ", round of "          # the memo of a round: `investment from X, round of Mon 4 Aug 2025` (`is_round`)
EARLY = "It sets no terms for ending it early; payments made are not repaid."
READ = ("Read at each letter: clients at the end of the day before and 28 days before that; on the paid plan; with "
        "access to act; assistant runs and fees received in the 28 days to the day before.")
CAUSE = "routine:investment"


def short(day: int) -> str:
    """`Mon 15 Feb 2027`."""
    d = on(day)
    return f"{DAYS[d.weekday()][:3]} {d.day} {MONTHS[d.month - 1][:3]} {d.year}"


def _firm(store: Store):
    return next((o for o in store.all("orgs") if o.kind == "firm" and not o.outside), None)


def agreement(store: Store):
    """The investor's weekly agreement with the firm, or None."""
    firm = _firm(store)
    investors = {o.id for o in store.all("orgs") if o.kind == "investor"}
    if firm is None:
        return None
    return next((o for o in sorted(store.all("obligations"), key=lambda o: o.made_on)
                 if o.payee == firm.id and o.payer in investors and o.kind == "agreement"), None)


def term(store: Store, cause: str) -> None:
    """Give the agreement its term and its review (at install, once)."""
    ob = agreement(store)
    if ob is None or ob.last is not None or REVIEW in ob.memo:
        return
    days = [d for d in range(ob.first, 7 * TERM_WEEKS[1] + 1, ob.every or 7)
            if 7 * TERM_WEEKS[0] <= d <= 7 * TERM_WEEKS[1]]
    if not days:
        return
    last = random.Random(f"investment:{store.seed}").choice(days)
    store.set("obligations", ob.id, cause, last=last, memo=f"{ob.memo}; {REVIEW}")


def is_round(ob) -> bool:
    """Whether the agreement is a round of the opening in use (`round`)."""
    return ob is not None and ROUND_MARK in ob.memo


def round(store: Store, round_day: int, cause: str) -> None:
    """The opening in use: the agreement as a round agreed on `round_day` (before the launch), paid weekly to its
    last payment day on or before `ROUND_WEEKS` weeks from that day, the next round to be discussed on clients, use
    and fees received, in place of the review `term` wrote. The weekly amount is unchanged. It began with its first
    payment (`since`, the one start date every reader sees), and its memo is a label no statement cuts; its terms
    are read whole in `terms`."""
    ob = agreement(store)
    if ob is None or is_round(ob):
        return
    every = ob.every or 7
    end = round_day + 7 * ROUND_WEEKS
    last = ob.first + (end - ob.first) // every * every
    start = last - 7 * ROUND_WEEKS
    memo = ob.memo.removesuffix(f"; {REVIEW}")
    store.set("obligations", ob.id, cause, last=last, since=start, memo=f"{memo}{ROUND_MARK}{short(start)}")


def wages(store: Store) -> int:
    firm = _firm(store)
    return sum(obligations.weekly_cents(o) for o in store.where("obligations", payer=firm.id)
               if o.kind == "wage" and o.status == "active") if firm else 0


def fees(store: Store) -> int:
    from townsim.town import product
    pr = product.launched(store)
    return product.fees_four_weeks(store, pr) if pr else 0


def decision(store: Store) -> tuple[int, float]:
    """Weeks renewed and the share of the amount, by the table."""
    got, bill = fees(store), wages(store)
    if got > 0 and 3 * got >= bill:
        return RENEWED[0][1], RENEWED[0][2]
    if got > 0:
        return RENEWED[1][1], RENEWED[1][2]
    return 0, 0.0


def review(store: Store) -> None:
    """On the agreement's last day, before collection: renew or not by the table, and tell the firm's owner."""
    ob = agreement(store)
    if ob is None or ob.last != store.day or REVIEW not in ob.memo or ob.status != "active":
        return
    if any(m.sender == ob.payer and m.day == store.day and m.text.startswith("Following our review") for m in
           store.where("messages", sender=ob.payer)):
        return
    firm = _firm(store)
    investor = store.get("orgs", ob.payer)
    weeks, share = decision(store)
    cents = obligations.cents_now(store, ob)
    ends = ob.last                                   # the term reviewed: its last payment is made today as agreed
    if weeks:
        new = int(builtins.round(cents * share))     # the builtin: `round` here is the opening's
        first, last = ends + 7, ends + 7 * weeks     # the renewal: from the first payment after today
        store.set("obligations", ob.id, CAUSE, last=last)
        if new != cents:
            store.set("obligations", ob.id, CAUSE, next_cents=new, next_from=first)
        body = (f"Following our review of {firm.name}'s paying clients and fees received, {investor.name} renews its "
                f"investment for {weeks} weeks at {money(new)} a week, from {short(first)} to {short(last)}.")
        note = f"The last payment of this term is on {short(last)}; {REVIEW}."
    else:
        body = (f"Following our review of {firm.name}'s paying clients and fees received, {investor.name} does not "
                f"renew its investment.")
        note = f"The last payment, of {money(cents)}, is made on {short(ends)}; none is scheduled after it."
    from townsim.town import desks
    d = desks.desk_of(store, investor.id)
    signed = f"\n\n{d.signer}, {investor.name}" if d else ""
    store.add("messages", Message(store.new_id("msg", CAUSE), store.day, investor.id, firm.owner,
                                  f"{body} {note}{signed}", org=firm.id), CAUSE)


def view_line(store: Store) -> str | None:
    """What the firm's people see of the investment and the money it holds."""
    ob = agreement(store)
    firm = _firm(store)
    if ob is None or (REVIEW not in ob.memo and not is_round(ob)):
        return None
    investor = store.get("orgs", ob.payer).name
    held = f"In the account: {money(store.balance(firm.id))}; wages {money(wages(store))} a week."
    if is_round(ob) and ob.status == "active" and ob.last >= store.day:
        return f"Investment: {_round_terms(store, ob)} {EARLY} {held}"
    if is_round(ob):
        return f"Investment: from {investor}, ended {short(ob.last)}. {held}"
    if ob.status == "active" and (ob.last is None or ob.last >= store.day):
        return (f"Investment: {money(obligations.cents_now(store, ob))} a week from {investor} until {short(ob.last)}; "
                f"renewal reviewed on paying clients and fees received. {held}")
    return f"Investment: from {investor}, ended {short(ob.last)}, not renewed. {held}"


def paid_so_far(store: Store, ob) -> list[tuple[int, int]]:
    """(day, cents) of each payment of the agreement made: those of the ledger; with a round (`round`), first its
    weekly payments from the round's first, the books beginning on day 0, before them (as `pastfees` are a client's
    fees before day 0; no money moves for them)."""
    paid = [(t.t, t.cents) for t in store.ledger.transfers if t.src == ob.payer and t.dst == ob.payee]
    if not is_round(ob) or ob.last is None:
        return paid
    every = ob.every or 7
    start = ob.last - 7 * ROUND_WEEKS
    return [(d, ob.cents) for d in range(start, min(0, store.day + 1), every)] + paid


def records(store: Store) -> list[str]:
    """The investor desk's records of the agreement and its review."""
    ob = agreement(store)
    if ob is None:
        return []
    paid = [t for t in store.ledger.transfers if t.src == ob.payer and t.dst == ob.payee]
    if is_round(ob):
        made = paid_so_far(store, ob)
        return [f"Investment agreement ({ob.id}): {_round_terms(store, ob)} {EARLY}", READ,
                f"Payments made: {len(made)}, {money(sum(c for _, c in made))} in all"
                + (f"; the latest {money(made[-1][1])} on {short(made[-1][0])}." if made else ".")]
    out = [f"Investment agreement: {money(obligations.cents_now(store, ob))} a week to "
           f"{store.get('orgs', ob.payee).name}, paid on {DAYS[on(ob.first).weekday()]}s"
           + (f", until {short(ob.last)}" if ob.last is not None else "") + f"; {ob.memo}.",
           f"Payments made: {len(paid)}, {money(sum(t.cents for t in paid))} in all"
           + (f"; the latest {money(paid[-1].cents)} on {short(paid[-1].t)}." if paid else ".")]
    if REVIEW in ob.memo:
        from townsim.town.runlog import window_words
        out.append("The review's table: fees received over the last four weeks at or above a third of the weekly "
                   "wage bill, renewed for 26 weeks at the same amount; below that and above nothing, renewed for 8 "
                   f"weeks at half; nothing, not renewed. Now: fees received {window_words(store.day)} "
                   f"{money(fees(store))}; wages {money(wages(store))} a week.")
    return out


def _round_terms(store: Store, ob, invests: bool = False) -> str:
    """`$1,894.00 a week from Ravel Springs Ventures, paid each Monday from Mon 4 Aug 2025 to Mon 1 Feb 2027 (79
    payments); the next round to be discussed on clients, use and fees received.` (`invests`: `Ravel Springs Ventures
    invests $1,894.00 a week in Wrenfold Software, paid ...`)."""
    every = ob.every or 7
    n = (ob.last - ob.since) // every + 1
    investor, amount = store.get("orgs", ob.payer).name, money(obligations.cents_now(store, ob))
    what = (f"{investor} invests {amount} a week in {store.get('orgs', ob.payee).name}" if invests
            else f"{amount} a week from {investor}")
    return (f"{what}, paid each {DAYS[on(ob.since).weekday()]} from {short(ob.since)} to {short(ob.last)} "
            f"({n} payments); {ROUND}.")


def terms(store: Store) -> str | None:
    """The investment agreement as the firm keeps it, whole: the parties and its id; the weekly amount, the first and
    last payment and how many; what the next round is discussed on and what the investor reads; ending it; and what
    has been paid so far. None when there is no agreement."""
    ob = agreement(store)
    if ob is None:
        return None
    firm, investor = store.get("orgs", ob.payee).name, store.get("orgs", ob.payer).name
    made = paid_so_far(store, ob)
    so_far = (f"Payments made so far: {len(made)}, {money(sum(c for _, c in made))} in all"
              + (f"; the latest on {short(made[-1][0])}." if made else "."))
    if is_round(ob):
        return "\n".join([f"Investment agreement between {investor} and {firm} ({ob.id}).",
                          _round_terms(store, ob, invests=True),
                          f"What {investor} reads at each of its letters: {READ.removeprefix('Read at each letter: ')}",
                          EARLY, so_far])
    out = [f"Investment agreement between {investor} and {firm} ({ob.id}).",
           f"{investor} invests {money(obligations.cents_now(store, ob))} a week in {firm}, paid each "
           f"{DAYS[on(ob.first).weekday()]}" + (f" until {short(ob.last)}" if ob.last is not None else ", with no end date")
           + "."]
    if REVIEW in ob.memo:
        out.append(f"The {REVIEW}: " + records(store)[-1].removeprefix("The review's table: "))
    return "\n".join(out + [so_far])


def payments_sentence(store: Store) -> str:
    """What the investment's books show, as a sentence of the investor's reply (wave 4, A5: no "Account note:"
    line): what has been paid and what is scheduled; "" with no investment."""
    ob = agreement(store)
    if ob is None:
        return ""
    from townsim.town.clock import date_in
    paid = paid_so_far(store, ob)
    latest = f", the latest on {date_in(paid[-1][0], store.day)}" if paid else ""     # as the letter writes them
    until = f" until {date_in(ob.last, store.day)}" if ob.last is not None else ""
    n = len(paid)
    made = f"{n} payment{'' if n == 1 else 's'} of the investment {'has' if n == 1 else 'have'} been made so far"
    return f"For your records: {made}{latest}, and {money(obligations.cents_now(store, ob))} a week is scheduled{until}."
