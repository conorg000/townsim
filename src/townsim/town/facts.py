"""What a person knows of their own life, as facts read from their rows (design 2.8, 3.3).

`who` is the account of a person that opens their view, in the second person: who they
are, where and with whom they live and how the house is held, their work or business,
what their household owes and is owed, the people closest to them, and their beliefs,
interests, worries and voice. `business` is an owner's shop as its books and till show
it. `KNOWHOW` is how a trade works, the same words for everyone in it, with only figures
read from their own shop filled in. Nothing here says what anyone may or should do, and
nothing here changes the store.
"""

from __future__ import annotations

import dataclasses
import re
from bisect import bisect_left

from townsim.econ.firm import Firm
from townsim.town import firms, jobs, names, ties
from townsim.town.acts import TIE_RANKS, accounts_of, knows, name_of_who
from townsim.town.clock import DAYS, date_in, date_text, dow, week
from townsim.town.obligations import (CARD, LATE_FEE_CENTS, OWED, SCHEDULED, instalment_cents, last_cents, last_instalment,
                                      money, name_of, cents_now, next_instalment, owed_dues, pending_change, upcoming)
from townsim.town.store import Store, id_key

WHO_WORDS = 300
AHEAD = 6                          # "this week": today and the six days after
PEOPLE_SHOWN = 12

# The reader's side of a tie, in plain words.
RELATION = {"partner": "your partner", "parent": "your parent", "child": "your child",
            "sibling": "your sibling", "kin": "a relative", "friend": "a friend",
            "coworker": "works with you", "employer": "your employer", "employee": "works for you",
            "landlord": "your landlord", "tenant": "your tenant", "debtor": "owes you money",
            "creditor": "you owe them money", "banker": "the banker", "borrower": "has a loan from the bank"}
_RANK = TIE_RANKS
CARRY_PER_100 = round(100 * next(f.default for f in dataclasses.fields(Firm) if f.name == "carry_loss"))
# How a tie seen only from the other side reads from this one.
_OTHER_SIDE = {"partner": "partner", "parent": "child", "child": "parent", "sibling": "sibling", "kin": "kin",
               "friend": "friend", "coworker": "coworker", "employer": "employee", "employee": "employer",
               "landlord": "tenant", "tenant": "landlord", "creditor": "debtor", "debtor": "creditor"}
_ONE_SIDED = {"banker": "has a loan from the bank"}


def relation(store: Store, other: str, kind: str) -> str:
    """The words for a tie of `kind` to `other`: a sibling as a brother or a sister when their
    first name tells which; a former tie with the last day worked."""
    k = ties.base(kind)
    if k == "sibling":
        first = store.get("people", other).name.split()[0] if store.has("people", other) else ""
        return "your sister" if first in names.WOMEN else "your brother" if first in names.MEN else "your sibling"
    if k in ("former_employee", "former_employer"):
        day = when(int(kind.split(":", 1)[1]), store.day)
        return (f"used to work for you until {day}" if k == "former_employee"
                else f"you used to work for them until {day}")
    return RELATION.get(k, k)

KNOWHOW: dict[str, list[str]] = {
    "owner": [
        "Stock ordered before Monday arrives on Monday and is paid for on arrival; with no new order, "
        "last week's order comes again.",
        "Of what is left on the shelf at the end of a week, about {carry} in every 100 baskets go off; anything "
        "{shelf_weeks} weeks old is thrown away.",
        "One member of staff working a full {staff_week}-hour week can serve about {per_staff} baskets.",
        "The till's weekly report counts the baskets that could not be sold for want of stock and for want of staff.",
        "Suppliers sometimes send less than was ordered, and never more than the shop's account can pay for.",
    ],
    "banker": [
        "A loan from the bank is repaid in weekly instalments, taken from the borrower's account on their day.",
        f"An instalment the account cannot cover stays owed, and a late fee of {money(LATE_FEE_CENTS)} is added "
        "to it after a week.",
        "After two weeks the borrower is sent a notice that it is overdue.",
        "After four weeks it is recorded on the public register as a default, and it is still owed.",
    ],
    "landlord": [
        "Rent is taken from the tenant's account each week on its day.",
        "A change of rent takes effect four weeks after the tenant is told of it.",
        "The public register records rent four weeks overdue as a default, and an agreement stopped before "
        "its end as a breach.",
    ],
}


def _words(text: str) -> int:
    return len(text.split())


def _and(items: list[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def when(day: int, today: int = 0) -> str:
    """A day as written, with its year when it is not the year of `today` (`clock.date_in`)."""
    return date_in(day, today)


def _verb(word: str) -> str | None:
    """A verb as `he` has it, as `you` have it: `works` gives `work`, `fixes` `fix`, `is`
    `are`; None for a word that is not one."""
    if word == "is":
        return "are"
    if len(word) <= 3 or not word.endswith("s") or word.endswith("ss") or not word.isalpha() or not word.islower():
        return None
    if word.endswith("es") and word[:-2].endswith(("sh", "ch", "x", "z", "ss")):
        return word[:-2]
    return word[:-1]


def _second_person(line: str, clauses: bool = False) -> str:
    """A line about someone, as said to them: `works on the till at X` gives `You work on the
    till at X`, and a verb after `and` changes too; a line that does not start with a verb,
    such as `retired`, gives `You are retired`."""
    words = line.split(" ")
    first = _verb(words[0].lower() if words[0][:1].isupper() else words[0])
    if first is None:
        return "You are " + line
    out = [first]
    clause = False                      # with `clauses`, inside `which …` or `who …` the verbs are the clause's own
    for prev, w in zip(words, words[1:]):
        clause = clause or (clauses and prev.strip(",") in ("which", "who"))
        out.append((_verb(w) or w) if prev == "and" and not clause else w)
    return "You " + " ".join(out)


# --- the people a person knows --------------------------------------------------------


def _tie_kinds(store: Store, pid: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The kinds of the ties `pid` has to each person today, and of the family and friendship
    rows others hold to `pid` (`ties`)."""
    return ties.kinds(store, pid), ties.theirs(store, pid)


def ranks(store: Store, pid: str) -> dict[str, int]:
    """`acts.tie_rank` for every person `pid` knows, worked out in one pass."""
    return ties.kept(store, ("ranks", pid), lambda: _ranks(store, pid))


def _ranks(store: Store, pid: str) -> dict[str, int]:
    household = store.get("people", pid).household
    mine, _ = _tie_kinds(store, pid)
    out = {}
    for other in knows(store, pid):
        if store.get("people", other).household == household:
            out[other] = 0
        elif other in mine:
            out[other] = min(_RANK.get(ties.base(k), 5) for k in mine[other])
        else:
            out[other] = 5
    return out


def people_known(store: Store, pid: str) -> list[tuple[str, int, str]]:
    """Everyone `pid` knows as (id, rank, relation words), closest first, then by id."""
    return ties.kept(store, ("people_known", pid), lambda: _people_known(store, pid))


def _people_known(store: Store, pid: str) -> list[tuple[str, int, str]]:
    household = store.get("people", pid).household
    mine, theirs = _tie_kinds(store, pid)
    rank = ranks(store, pid)
    wrote = {m.sender for m in store.all("messages") if m.to == pid}
    written = {m.to for m in store.all("messages") if m.sender == pid}
    rows = []
    for other, r in sorted(rank.items(), key=lambda kv: (kv[1], id_key(kv[0]))):
        kinds = sorted(set(mine.get(other, [])), key=lambda k: (_RANK.get(ties.base(k), 5), k))
        said = [relation(store, other, k) for k in kinds]
        if not said:
            for k in sorted(set(theirs.get(other, [])), key=lambda k: (_RANK.get(k, 5), k)):
                said.append(_ONE_SIDED[k] if k in _ONE_SIDED else
                            relation(store, other, _OTHER_SIDE[k]) if k in _OTHER_SIDE else "knows you")
        if not said:
            if store.get("people", other).household == household:
                said = ["lives with you"]
            else:
                said = ["has written to you" if other in wrote else "you have written to them" if other in written
                        else "you have talked with them"]
        rows.append((other, r, ", ".join(dict.fromkeys(said))))
    return rows


def people_lines(store: Store, pid: str, n: int = PEOPLE_SHOWN) -> list[str]:
    """`<name>, <relation words>` for the `n` people closest to `pid`."""
    return [f"{store.get('people', o).name}, {words}" for o, _, words in people_known(store, pid)[:n]]


# --- who a person is ----------------------------------------------------------------------


def _active(store: Store, **where) -> list:
    return [o for o in store.where("obligations", **where) if o.status in SCHEDULED]


def _payday(ob) -> str:
    return DAYS[dow(ob.first)] + "s"


UNTIL_ENDED = "either side ends it"


def ends_on(ob) -> str:
    """The day the last instalment of `ob` falls, as written: never its raw `last` day; for
    one that runs until ended, `either side ends it` (read after `until`)."""
    day = last_instalment(ob)
    return UNTIL_ENDED if day is None else when(day)


def rents(store: Store, payer: str, payee: str | None = None) -> list:
    """The rents `payer` pays (to `payee`) that are in force: a let has one rent obligation for
    its life, re-priced when the rent changes (`obligations.pending_change` gives a change
    announced and not yet come)."""
    return [o for o in store.where("obligations", payer=payer)
            if o.kind == "rent" and o.status in SCHEDULED and (payee is None or o.payee == payee)]


def _home(store: Store, pid: str) -> list[str]:
    p = store.get("people", pid)
    h = store.get("households", p.household)
    place = ", ".join(x for x in (h.street, store.place) if x)
    where = (f" at {place}" if h.street else f" in {place}") if place else ""
    hname = h.name if "household" in h.name else f"{h.name} household"
    alone = "" if len(h.members) > 1 else " alone"
    lines = [f"You live{alone}{where}; your household is the {hname}."]
    rent = rents(store, h.id)
    mortgage = [o for o in _active(store, payer=h.id) if o.kind == "loan" and o.memo.startswith("mortgage")]
    if rent:
        lord = name_of_who(store, h.landlord) if h.landlord else name_of(store, rent[0].payee)
        line = (f"The house is rented from {lord} for {money(cents_now(store, rent[0]))} a week, paid on "
                f"{_payday(rent[0])}.")
        coming = pending_change(store, rent[0])
        if coming:
            line += f" The rent changes to {money(coming[0])} a week from {when(coming[1])}."
        lines.append(line)
    elif mortgage:
        m = mortgage[0]
        last = f", the last payment on {ends_on(m)}" if m.last is not None else ""
        lines.append(f"The house is yours, with a mortgage of {money(m.cents)} a week to "
                     f"{name_of(store, m.payee)}{last}.")
    elif h.street:
        lines.append("The house is yours outright.")
    day = next((b.shop_day for b in store.all("buyers") if b.account == h.id), None)
    if day is not None:
        lines.append(f"Your household buys its food on {DAYS[day]}s.")
    from townsim.town import bills
    deals = bills.deals_line(store, pid)            # with lane B: who deals with the household's bills (F1)
    if deals:
        lines.append(deals)
    return lines


def _does(store: Store, pid: str) -> str:
    """What someone does, said of them: their job line, or where they work, or ""."""
    line = job_line(store, pid)
    if line:
        return line if _verb(line.split(" ")[0]) else f"is {line}"
    held = jobs.held(store, person=pid)
    if held:
        return f"works at {store.get('orgs', held[0].org).name}"
    return "has no work at present" if store.where("jobs", person=pid) else ""


def _does_at_home(store: Store, pid: str) -> str:
    """What a housemate does, as their household says it: their job line; with lane B, someone of the firm that
    makes the product is said to run it or work at it, without what it makes."""
    line = _does(store, pid)
    if not store.all("traits"):
        return line
    for o in store.all("orgs"):
        if o.kind == "firm" and not o.outside and o.name in line and line.startswith(("runs ", "works at ")):
            return f"runs {o.name}" if line.startswith("runs ") else f"works at {o.name}"
    return line


_COUNT_WORDS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _count(n: int) -> str:
    return _COUNT_WORDS[n] if 0 <= n < len(_COUNT_WORDS) else str(n)


def _lets(store: Store, pid: str) -> int:
    """How many houses `pid` lets, themselves or through their household."""
    home = store.get("people", pid).household
    return len([h for h in store.all("households") if h.landlord in (pid, home) and h.id != home])


def job_line(store: Store, pid: str) -> str:
    """What `pid` does, said of them, as it is today. The line written when the place was made
    (`Person.job`) while it is still true: every organisation it names is one they work at or
    own today, or it names none and they hold no job. Otherwise a line read from the rows:
    the houses they let, what they run and where they work, joined by `and`; "" if none."""
    p = store.get("people", pid)
    line = p.job.strip()
    held = jobs.held(store, person=pid)
    owned = [o for o in store.all("orgs") if o.owner == pid and not o.outside]
    now = {store.get("orgs", j.org).name for j in held if store.has("orgs", j.org)} | {o.name for o in owned}
    named = [o.name for o in store.all("orgs") if o.name and o.name in line]
    if line and ((named and all(n in now for n in named)) or (not named and not held)):
        return line
    parts = []
    n = _lets(store, pid)
    if n:
        parts.append(f"lets {_count(n)} house" + ("" if n == 1 else "s"))
    parts += [f"runs {o.name}" for o in owned]
    parts += [f"works at {store.get('orgs', j.org).name}" for j in held
              if store.has("orgs", j.org) and store.get("orgs", j.org).owner != pid]
    return " and ".join(parts)


def _relation_counts(store: Store, pid: str) -> bool:
    """Whether `pid` is the one whose household's own debts are on their mind: living alone,
    the head of the household (its first member), or the head's partner."""
    members = store.get("households", store.get("people", pid).household).members
    return len(members) == 1 or members[0] == pid or any(
        t.person == members[0] and t.other == pid and t.kind == "partner" for t in store.all("ties"))


def _live(store: Store, **where: str) -> list:
    return [o for o in store.where("obligations", **where) if o.status in SCHEDULED]


def _side(store: Store, household: str, ob) -> str:
    """Who one household's side of an agreement is, in a sentence: the one of those who made it
    who lives there, or its one adult (`ties.agreed`), else `the <name> household`."""
    h = store.get("households", household)
    who = ties.agreed(store, ob, household)
    return store.get("people", who[0]).name.split()[0] if len(who) == 1 else \
        f"the {h.name.split(' household')[0]} household"


def _stopped_worry(store: Store, ob, account: str, line: str) -> str:
    """With lane B, a worry about a payment its payer stopped (a breach: it is owed but no longer taken) says so,
    with what of it is overdue; any other line as it is."""
    if not (_lane_b(store) and ob.status == "breached" and ob.stopped_on >= 0):
        return line
    from townsim.town.ops_core import stopped_note
    late, _ = arrears(store, ob.id)
    owed = f"{money(late)} of it is overdue" if late else "each instalment is still owed on its day"
    return f"{line.rstrip('.')}: {stopped_note(store, ob, account)}, so nothing is taken for it; {owed}."


def worries(store: Store, pid: str, n: int) -> list[str]:
    """The first `n` of what is on `pid`'s mind about money and work, each true of the rows
    today: more going out than coming in; debts between people and when they end; the
    household's loans; their shop's custom, loans and rent; their hours; finding work on
    benefit; a small pension; their rent or mortgage; the houses they let; the bank's loans;
    the software firm's funding; their job; the earner they depend on; else the bills."""
    from townsim.town import gen        # the measures of a week's money (gen reads this module)
    p = store.get("people", pid)
    home = p.household
    h = store.get("households", home)
    held = jobs.held(store, person=pid)
    found: list[str] = []
    inn, out = gen.weekly_in(store, home), gen.weekly_out(store, home)
    if inn < out:
        found.append(f"More goes out each week ({money(out)}) than comes in ({money(inn)}).")
    mine = _relation_counts(store, pid)
    for o in _live(store, payer=home):
        if o.kind == "agreement" and store.has("households", o.payee) and pid in ties.agreed(store, o, home):
            back = o.memo.removeprefix("paying back ").split()[0] if o.memo.startswith("paying back ") else ""
            found.append(_stopped_worry(store, o, home,
                                        f"Paying back {back}: {money(o.cents)} a week until {ends_on(o)}." if back else
                                        f"Paying {_side(store, o.payee, o)} {money(o.cents)} a week until {ends_on(o)}."))
    for o in _live(store, payee=home):
        if o.kind == "agreement" and store.has("households", o.payer) and pid in ties.agreed(store, o, home):
            found.append(_stopped_worry(store, o, home, f"Whether {_side(store, o.payer, o)} keeps up the "
                                                        f"{money(o.cents)} a week owed to you."))
    for o in _live(store, payer=home):
        if o.kind == "loan" and not o.memo.startswith("mortgage") and mine:
            found.append(_stopped_worry(store, o, home,
                                        f"The {o.memo} costs {money(o.cents)} a week until {ends_on(o)}."))
    food = [f for f in store.all("firms") if f.need == firms.NEED]
    smallest = min(food, key=lambda f: (f.last_units, id_key(f.id))).org if food else ""
    for org in [o for o in store.all("orgs") if o.owner == pid and not o.outside and store.where("firms", org=o.id)]:
        if org.id == smallest:
            found.append(f"Whether enough custom comes into {org.name}, the smallest of the {_count(len(food))} shops.")
        for o in _live(store, payer=org.id):
            if o.kind == "loan":
                found.append(f"The {o.memo} costs {org.name} {money(o.cents)} a week.")
            elif o.kind == "rent":
                found.append(f"Whether {org.name} takes enough to pay its rent and running costs "
                             f"of {money(o.cents)} a week.")
    shop_jobs = [j for j in held if store.where("firms", org=j.org) and store.get("orgs", j.org).owner != pid]
    if shop_jobs and shop_jobs[0].hours < 30:
        found.append(f"You only get {shop_jobs[0].hours:g} hours a week at {store.get('orgs', shop_jobs[0].org).name}.")
    benefit = jobs.benefit_held(store, pid)
    if not held and benefit:
        found.append(f"Finding work; your benefit is {money(store.get('obligations', benefit).cents)} a week.")
    pensioners = [q for q in h.members if store.get("people", q).kind == "retired"
                  or (store.get("people", q).kind == "landlord" and store.get("people", q).age >= jobs.PENSION_AGE)]
    pensions = [o for o in store.where("obligations", payee=home) if o.memo == "state pension"]
    if pid in pensioners and pensioners.index(pid) < len(pensions):
        mine_ob = pensions[pensioners.index(pid)]
        all_cents = sorted(o.cents for o in store.all("obligations") if o.memo == "state pension" and o.status in SCHEDULED)
        if mine_ob.status in SCHEDULED and mine_ob.cents <= all_cents[len(all_cents) // 2]:
            found.append(f"Getting by on your state pension of {money(mine_ob.cents)} a week.")
    if store.has("people", h.landlord) and h.landlord != pid:
        rent = rents(store, home)
        if rent:
            found.append(f"Your rent of {money(cents_now(store, rent[0]))} a week to "
                         f"{store.get('people', h.landlord).name}.")
    mortgage = [o for o in _live(store, payer=home) if o.memo.startswith("mortgage")]
    if mortgage and mine:
        found.append(f"Your mortgage of {money(mortgage[0].cents)} a week.")
    if p.kind == "landlord" and _lets(store, pid):
        found.append(f"Keeping the {_count(_lets(store, pid))} houses you let in good repair.")
    banks = [o for o in store.all("orgs") if o.kind == "bank"]
    if p.kind == "banker" and banks and any(j.org == banks[0].id for j in held):
        k = len([o for o in _live(store, payee=banks[0].id) if o.kind == "loan"])
        found.append(f"Whether the {k} loans on the books at {banks[0].name} are kept up.")
    if p.kind == "software":
        for firm in [o for o in store.all("orgs") if o.kind == "firm" and not o.outside]:
            if firm.owner == pid:
                inv = [o for o in _live(store, payee=firm.id) if store.has("orgs", o.payer)
                       and store.get("orgs", o.payer).kind == "investor"]
                if inv:
                    found.append(f"Whether {store.get('orgs', inv[0].payer).name} keeps paying {firm.name} "
                                 f"{money(inv[0].cents)} a week.")
            elif any(j.org == firm.id for j in held):
                found.append(f"Whether {firm.name} keeps its funding.")
    if p.kind == "outside_worker":
        outside = [j for j in held if store.get("orgs", j.org).outside]
        if outside:
            found.append(f"Keeping your job at {store.get('orgs', outside[0].org).name}.")
    if p.kind == "home":
        earners = [q for q in h.members if jobs.held(store, person=q)]
        if earners:
            found.append(f"Getting by on what {store.get('people', earners[0]).name.split()[0]} brings in.")
    if shop_jobs and not any(x.startswith("You only") for x in found):
        found.append(f"Keeping your hours at {store.get('orgs', shop_jobs[0].org).name}.")
    if not found:
        found.append("Keeping up with the bills.")
    return found[:n]


def _housemates(store: Store, pid: str, known: list[tuple[str, int, str]]) -> list[str]:
    """One line for each other member of the household: name, relation, what they do."""
    household = store.get("people", pid).household
    lines = []
    for other, _, words in known:
        if store.get("people", other).household != household:
            continue
        at_work = any(w in words for w in ("works for you", "your employer", "works with you"))
        does = ", ".join(x for x in ("" if at_work and jobs.held(store, person=other) else _does_at_home(store, other),
                                     _paid(store, other)) if x)
        kin = {"partner", "parent", "child", "sibling", "kin"} & set(ties.kinds(store, pid).get(other, ()))
        if _lane_b(store) and not kin:
            words = f"shares the house, {words}" if words else "shares the house"   # no relation: say why they are here
        lines.append(f"{store.get('people', other).name}, {words}" + (f", {does}." if does else "."))
    return lines


def _paid(store: Store, pid: str) -> str:
    """What someone is paid and by whom, from their jobs and their household's regular income:
    `paid $x a week by <employer>`, their benefit, their state pension; "" if nothing."""
    out = []
    for j in jobs.held(store, person=pid):
        ob = store.get("obligations", j.wage_ob) if store.has("obligations", j.wage_ob) else None
        if ob is not None and ob.status in SCHEDULED and store.has("orgs", j.org):
            out.append(f"paid {money(cents_now(store, ob))} a week by {store.get('orgs', j.org).name}")
    benefit = jobs.benefit_held(store, pid)
    if benefit:
        ob = store.get("obligations", benefit)
        if ob.first > store.day and _lane_b(store):
            out.append(f"to be paid jobseeker's benefit of {money(ob.cents)} a week by {name_of(store, ob.payer)} "
                       f"from {date_text(ob.first)}")
        else:
            out.append(f"paid jobseeker's benefit of {money(ob.cents)} a week by {name_of(store, ob.payer)}")
    pension = _pension_of(store, pid)
    if pension is not None:
        out.append(f"paid a state pension of {money(pension.cents)} a week by {name_of(store, pension.payer)}")
    return " and ".join(out)


def _pension_of(store: Store, pid: str):
    """The state pension paid into `pid`'s household that is theirs: the household's pensions in
    id order, one to each of its pensioners in turn; None if they have none."""
    h = store.get("households", store.get("people", pid).household)
    pensioners = [q for q in h.members if store.get("people", q).kind == "retired"
                  or (store.get("people", q).kind == "landlord" and store.get("people", q).age >= jobs.PENSION_AGE)]
    pensions = [o for o in store.where("obligations", payee=h.id) if o.memo == "state pension" and o.status in SCHEDULED]
    if pid not in pensioners or pensioners.index(pid) >= len(pensions):
        return None
    return pensions[pensioners.index(pid)]


def _work(store: Store, pid: str) -> list[str]:
    p = store.get("people", pid)
    home = p.household
    said = job_line(store, pid)
    held = jobs.held(store, person=pid)
    owned = [o for o in store.all("orgs") if o.owner == pid and not o.outside]
    told = False                                     # whether the job line has been said in a fuller line
    lines = []
    for j in held:
        org = store.get("orgs", j.org)
        ob = store.get("obligations", j.wage_ob) if store.has("obligations", j.wage_ob) else None
        paid = f", paid on {_payday(ob)}" if ob is not None else ""
        mine = org.owner == pid
        if not told and said and org.name in said:
            told = True
            runs = said.startswith("runs ") and _lane_b(store)       # "You run X" says it is theirs already
            head = _second_person(said, _lane_b(store)) + (", which you own" if mine and not runs else "")
            pay = f"drawing {money(j.weekly)} a week" if mine else f"for {money(j.weekly)} a week"
            lines.append(f"{head}: {j.hours:g} hours a week, {pay}{paid}.")
        elif mine:
            lines.append(f"You own {org.name} and work there {j.hours:g} hours a week, drawing {money(j.weekly)} "
                         f"a week{paid}.")
        else:
            lines.append(f"You work {j.hours:g} hours a week at {org.name} for {money(j.weekly)} a week{paid}.")
    if said and not told:
        lines.insert(0, _second_person(said, _lane_b(store)) + ".")
    for org in owned:
        if not any(j.org == org.id for j in held) and org.name not in said:
            lines.append(f"You own {org.name}.")
        staff = [store.get("people", j.person).name for j in jobs.held(store, org=org.id) if j.person != pid]
        if staff:
            lines.append(f"Also working at {org.name}: {_and(staff)}.")
    for other in store.all("households"):
        if other.landlord in (pid, home) and other.id != home:
            got = rents(store, other.id, home)
            what = f" for {money(cents_now(store, got[0]))} a week" if got else ""
            coming = pending_change(store, got[0]) if got else None
            if coming:
                what += f"; it changes to {money(coming[0])} from {when(coming[1])}"
            who = "You let" if other.landlord == pid else "Your household lets"
            lines.append(f"{who} {other.street or 'a house'} to the {other.name.split(' household')[0]} household{what}.")
    if not held:
        wages = {j.wage_ob for j in store.all("jobs")}
        others = {x for q in store.get("households", home).members if q != pid
                  for x in (jobs.benefit_held(store, q), getattr(_pension_of(store, q), "id", None)) if x}
        mine = {jobs.benefit_held(store, pid), getattr(_pension_of(store, pid), "id", None)}
        if store.where("jobs", person=pid):
            lines.append("You have no work at present.")
        for o in _active(store, payee=home):
            if o.kind != "wage" or o.id in wages or store.has("households", o.payer) or o.id in others:
                continue
            if o.id in mine:
                what = "a state pension" if o.memo == "state pension" else memo(o.memo)
                paid = o.id in last_paid(store)         # the past shows it paid: it is paid, not starting (wave 4, D4)
                if o.first > store.day and _lane_b(store) and not paid:     # not yet paid: when it starts
                    lines.append(f"Your {what.removeprefix('a ')} of {money(o.cents)} a week from "
                                 f"{name_of(store, o.payer)} starts on {date_text(o.first)}, then on {_payday(o)}.")
                    continue
                nxt = next_instalment(store, o) if _lane_b(store) else None
                lines.append(f"You are paid {what} of {money(o.cents)} a week by {name_of(store, o.payer)}, "
                             f"on {_payday(o)}" + (f"; next paid on {date_text(nxt)}." if nxt is not None else "."))
            else:
                lines.append(f"Your household is paid {memo(o.memo)}: {money(o.cents)} a week, on {_payday(o)}.")
    return lines


def _the(name: str, start: bool = False) -> str:
    """A household's name as said in a sentence: `the Stott household`."""
    if "household" in name.split():
        return ("The " if start else "the ") + name
    return name


def _last_sum(ob) -> str:
    """`, <$y>,` when the last instalment differs from the rest; else ""."""
    return f", {money(last_cents(ob))}," if last_cents(ob) != ob.cents else ""


def _debts(store: Store, pid: str) -> list[tuple[int, str]]:
    """(cents, line) for what the household owes and is owed with a last date, largest first;
    the mortgage and the rent are told with the house."""
    h = store.get("people", pid).household
    rows = []
    for o in _active(store, payer=h):
        if o.last is not None and o.kind != "rent" and not (o.kind == "loan" and o.memo.startswith("mortgage")):
            rows.append((o.cents, f"Your household owes {_the(name_of(store, o.payee))}: {memo(o.memo)}, "
                                  f"{money(o.cents)} a week, the last payment{_last_sum(o)} on {ends_on(o)}."))
    for o in _active(store, payee=h):
        if o.last is not None and o.kind != "rent":
            rows.append((o.cents, f"{_the(name_of(store, o.payer), True)} owes your household: "
                                  f"{memo(o.memo)}, {money(o.cents)} a week, the last payment{_last_sum(o)} on "
                                  f"{ends_on(o)}."))
    return sorted(rows, key=lambda r: -r[0])


def who(store: Store, pid: str) -> str:
    """The person in the second person, from their rows, in at most 300 words: what gives way
    is debts past the three largest by weekly sum (one line counts them), then their interests,
    then their friends, then their family in other houses (`PEOPLE YOU KNOW` has both), then
    their beliefs, worries and voice; and if that is still too long, the words past the 299th."""
    p = store.get("people", pid)
    known = people_known(store, pid)
    from townsim.town import duties
    head = [f"You are {p.name}, {p.age}."] + _home(store, pid) + _housemates(store, pid, known) + _work(store, pid) \
        + duties.line(store, pid)
    debts = [line for _, line in _debts(store, pid)]
    household = p.household
    kin = [f"{store.get('people', o).name}, {w}" for o, r, w in known
           if r == 1 and store.get("people", o).household != household]
    friends = [store.get("people", o).name for o, r, _ in known if r == 2]
    kin_line = [f"Family in other houses: {'; '.join(kin)}."] if kin else []
    friends_line = [f"Your friends: {_and(friends)}."] if friends else []
    beliefs = [f"What you think: {' '.join(p.beliefs)}"] if p.beliefs else []
    interests = [f"You are interested in {_and(p.interests)}."] if p.interests else []
    mind = worries(store, pid, len(p.worries))
    worry_line = [f"What worries you: {' '.join(mind)}"] if mind else []
    voice = [_second_person(p.voice) if _verb(p.voice.split(" ")[0].lower()) else p.voice] if p.voice.strip() else []
    from townsim.town import traits
    past = traits.lines(store, pid)

    def text() -> str:
        return "\n".join(head + debts + kin_line + friends_line + beliefs + past + interests + worry_line + voice)

    for give in ("debts", "interests", "friends", "kin", "beliefs", "worries", "voice"):
        if _words(text()) <= WHO_WORDS:
            break
        if give == "debts" and len(debts) > 3:
            more = len(debts) - 3
            debts = debts[:3] + [f"and {more} more debt{'' if more == 1 else 's'}."]
        elif give == "interests":
            interests = []
        elif give == "friends":
            friends_line = []
        elif give == "kin":
            kin_line = []
        elif give == "beliefs":
            beliefs = []
        elif give == "worries":
            worry_line = []
        elif give == "voice":
            voice = []
    out = text()
    if _words(out) > WHO_WORDS:                    # only the account of their own rows is left: cut it
        out = cut_words(out, WHO_WORDS - 1)
    return out


# --- what is owed, and the bank's book --------------------------------------------------------

OWED_LINES = 8
OWED_KEPT = 4                      # what is owed when it gives way
OWED_LEAST = 2                     # and when it gives way last of all
BOOK_LINES = 12
GOING_OUT = 10
COMING_IN = 6
from townsim.town.statement import (MEMO_CHARS, MEMO_WORDS, Counted, about, cut_words, earlier_text, label,  # noqa: E402,F401
                                    lowest_line, memo, other_and_memo, savings_line)
_OWED_KINDS = ("loan", "agreement", "standing")


def arrears(store: Store, ob_id: str) -> tuple[int, int | None]:
    """Cents still owed on dues past their day, and the day of the oldest."""
    dues = owed_dues(store, ob_id)
    return sum(d.cents - d.paid for d in dues), min((d.day for d in dues), default=None)


def until(ob) -> str:
    """`, until <date>`, or `, the last, on <date>, <$y>` when the last instalment differs; ""
    for an obligation with no last day."""
    if ob.last is None:
        return ""
    if last_cents(ob) != ob.cents:
        return f", the last, on {ends_on(ob)}, {money(last_cents(ob))}"
    return f", until {ends_on(ob)}"


def owed_lines(store: Store, account: str, most: int = OWED_LINES) -> list[str]:
    """What `account` owes and is owed that matters week to week: loans, agreements and
    standing payments in force, and anything at all with arrears; one line each, in id order,
    at most `most` and then a line counting the rest."""
    rows = []
    for ob in store.all("obligations"):
        if account not in (ob.payer, ob.payee):
            continue
        late, _ = arrears(store, ob.id)
        if not late and not (ob.kind in _OWED_KINDS and ob.status in SCHEDULED):
            continue
        party = f"to {name_of(store, ob.payee)}" if ob.payer == account else f"from {name_of(store, ob.payer)}"
        if ob.every == 0:
            how = f"once on {when(ob.first)} {party}"
        else:
            every = {1: "a day", 7: "a week", 28: "every 4 weeks"}.get(ob.every, f"every {ob.every} days")
            how = f"{every} {party}" + until(ob)
        rows.append(f"{ob.id}: {memo(ob.memo)}, {money(ob.cents)} {how}" + (f", {money(late)} overdue" if late else ""))
    if len(rows) > most:
        rows = rows[:most] + [Counted(f"({len(rows) - most} more not shown)")]
    return rows


LAST_PAID_DAYS = 35                # how far back the ledger is read for when each was last paid


def last_paid(store: Store) -> dict[str, tuple[int, int]]:
    """(day, cents) of the latest payment toward each obligation over the last five weeks, from
    the ledger: what was taken for one of its dues, or a payment by hand counted toward it.
    Kept while the store is unchanged."""
    return ties.kept(store, ("last_paid",), lambda: _last_paid(store))


def _last_paid(store: Store) -> dict[str, tuple[int, int]]:
    found: dict[str, tuple[int, int]] = {}
    between: dict[tuple[str, str], list] = {}
    since = store.day - LAST_PAID_DAYS
    for x in reversed(store.ledger.transfers):
        if x.t < since:
            break
        if x.cause.startswith("routine:collect:"):
            due = x.cause.removeprefix("routine:collect:")
            if store.has("dues", due):
                found.setdefault(store.get("dues", due).obligation, (x.t, x.cents))
            continue
        at = x.memo.find(" (counted toward ")
        if at == -1:
            continue
        if (x.src, x.dst) not in between:
            between[(x.src, x.dst)] = [o for o in store.where("obligations", payer=x.src) if o.payee == x.dst]
        tail = x.memo[at:]
        for ob in between[(x.src, x.dst)]:
            if f"{ob.memo} due " in tail:
                found.setdefault(ob.id, (x.t, x.cents))
    return _past_paid(store, since, found)


def _past_paid(store: Store, since: int, found: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
    """`found`, with the latest payment toward each obligation not in it from the lines its payer's statement shows
    before the opening (`statement.past_lines`), as far back as `since`: an instalment taken there is a payment as one
    taken since is (fix round 3, N8). Where the payer's lines show none (a payer beyond the place has no lines), the
    payee's are read: what either side's account shows paid is paid (fix round 4, N8a)."""
    from townsim.town.statement import past_lines
    for ob in store.all("obligations"):
        if ob.id in found:
            continue
        for account, other, sign in ((ob.payer, ob.payee, -1), (ob.payee, ob.payer, 1)):
            if not store.has("pastlines", account):
                continue
            lines = [x for x in past_lines(store, account) if x.day >= since and x.other == other
                     and x.cents * sign > 0 and x.memo.startswith(f"{ob.memo}, due ")]
            if lines:
                found[ob.id] = (lines[-1].day, abs(lines[-1].cents))
                break
    return found


def _sum(cents: int, usual: int) -> str:
    """`, <$x>` for a sum that is not the usual instalment; "" for one that is."""
    return "" if cents == usual else f", {money(cents)}"


def paid_last(store: Store, ob) -> str:
    """`last paid <date>` (and the sum, when it was not the usual one), or `nothing paid yet`."""
    got = last_paid(store).get(ob.id)
    if got is None:
        paid = [d for d in store.where("dues", obligation=ob.id, status="paid") if d.paid > 0]
        if paid:
            d = max(paid, key=lambda d: d.day)
            got = (d.day, d.paid)
    return f"last paid {date_text(got[0])}{_sum(got[1], cents_now(store, ob))}" if got else "nothing paid yet"


def next_due(store: Store, ob) -> str:
    """`next due <date>` (and the sum, when it is not the usual one; and a change of amount to
    come), or ""."""
    day = next_instalment(store, ob)
    if day is None:
        return ""
    due = next((d for d in store.where("dues", obligation=ob.id, status="due") if d.day == day), None)
    cents = instalment_cents(ob, day) if due is None else due.cents - due.paid
    coming = pending_change(store, ob)
    change = f" ({money(coming[0])} from {date_text(coming[1])})" if coming and coming[1] > day else ""
    return f"next due {date_text(day)}{_sum(cents, cents_now(store, ob))}{change}"


def side_of(store: Store, ob, account: str) -> str:
    """Who one side of `ob` is, for its other side to read: the person of that account who agreed
    it, with their household in brackets; else the account's name."""
    if store.has("households", account):
        made = [p for p in dict.fromkeys((ob.made_by, ob.party))
                if store.has("people", p) and store.get("people", p).household == account]
        if len(made) == 1:
            return f"{store.get('people', made[0]).name} ({name_of(store, account)})"
    return name_of(store, account)


def _end(ob) -> str:
    if ob.every == 0:
        return ""
    if ob.last is None:
        return " until stopped" if ob.ends == "payer" else " until either side ends it"
    if last_cents(ob) != ob.cents:
        return f" until {ends_on(ob)}, the last {money(last_cents(ob))}"
    return f" until {ends_on(ob)}"


def _lane_b(store: Store) -> bool:
    from townsim.town import lane_b
    return lane_b.installed(store)


def owed_rows(store: Store, account: str, out: bool, most: int = OWED_LINES, reader: str = "") -> list[str]:
    """What `account` owes (`out`) or is owed that matters week to week: rents, loans, agreements
    and standing payments in force, and anything at all with arrears; one line each, in id order,
    with the other side, what it is, when it was last paid, when it is next due and its end; at
    most `most`, then a line counting the rest. A standing payment or agreement to someone the
    account also pays on another line says so (`as well as <id>`). A standing payment to its own savings is not
    owed: it is with the account, among what goes out."""
    from townsim.town.acts import savings_of
    obs = [ob for ob in store.where("obligations", **({"payer": account} if out else {"payee": account}))
           if ob.payee != savings_of(account)]      # money put by is the account's own, not owed (wave 4, M6)
    rows = []
    for ob in obs:
        late, since = arrears(store, ob.id)
        held = ob.status == "breached" and ob.stopped_on >= 0 and _lane_b(store)     # its payment stopped (A2 corrected)
        if not late and not held and not (ob.kind in _OWED_KINDS + ("rent",) and ob.status in SCHEDULED):
            continue
        other = ob.payee if out else ob.payer
        party = f"to {side_of(store, ob, other)}" if out else f"from {side_of(store, ob, other)}"
        if ob.every == 0:
            how = f"{money(ob.cents)} once on {when(ob.first)}"
        else:
            how = f"{money(cents_now(store, ob))} " + {1: "a day", 7: "a week", 28: "every 4 weeks"}.get(ob.every, f"every {ob.every} days")
        also = [o.id for o in obs if out and o.id != ob.id and o.payee == ob.payee and o.status in SCHEDULED
                and ob.kind in ("standing", "agreement")]
        also_text = (f" (as well as {', '.join(also[:2])}" + (f" and {len(also) - 2} more" if len(also) > 2 else "")
                     + ")") if also else ""
        parts = [f"{ob.id}: {memo(ob.memo)}, {how} {party}{also_text}{_end(ob) if ob.status in SCHEDULED else ''}"]
        stopped = ob.stopped_on >= 0 and _lane_b(store)
        if stopped:                     # with lane B: who stopped it and when, and what that means
            from townsim.town.ops_core import stopped_note
            parts.append(stopped_note(store, ob, account) + (", so nothing is taken for it" if ob.status == "breached"
                                                              else ""))
        parts.append(paid_last(store, ob))
        if late:
            parts.append(f"{money(late)} overdue since {date_text(since)}")
        elif stopped:
            parts.append("nothing overdue")
        nxt = next_due(store, ob) if ob.status in SCHEDULED else ""
        if nxt:
            parts.append(nxt.replace("next due", "next owed", 1) if stopped and ob.status == "breached" else nxt)
        rows.append("; ".join(parts))
    if len(rows) > most:
        rows = rows[:most] + [Counted(f"({len(rows) - most} more not shown)")]
    if out:                             # with lane B: every unpaid bill first, as nothing pays it by itself (wave 2, B)
        from townsim.town import bills
        rows = bills.owed_lines(store, account, reader) + rows     # a household's: its bills' adult only (F1)
    return rows


def owed_sections(store: Store, pid: str, most: int = OWED_LINES) -> tuple[list[str], list[str]]:
    """The lines of `YOU OWE` and `OWED TO YOU` (`owed_rows`) for the accounts `pid` holds: the
    household's, then each business's, each under its own heading when they have a business."""
    accounts = accounts_of(store, pid)
    owe: list[str] = []
    owed: list[str] = []
    for account in accounts:
        head = ["Your household:" if account == accounts[0] else f"{name_of(store, account)}:"] \
            if len(accounts) > 1 else []
        for rows, into in ((owed_rows(store, account, True, most, pid), owe),
                           (owed_rows(store, account, False, most), owed)):
            if rows:
                into += head + rows
    return owe, owed


def bank_book(store: Store, pid: str) -> str:
    """`bank_book_rows` as text."""
    return "\n".join(bank_book_rows(store, pid))


def bank_book_rows(store: Store, pid: str) -> list[str]:
    """For a banker, the bank's book: its name, its account, and each loan owed to it that is
    in force, in id order (at most twelve, then a line counting the rest). None for anyone else."""
    if store.get("people", pid).kind != "banker":
        return []
    banks = [o for o in store.all("orgs") if o.kind == "bank"]
    bank = next((o for o in banks if o.contact == pid), banks[0] if banks else None)
    if bank is None:
        return []
    rows = []
    for ob in store.where("obligations", payee=bank.id):
        if ob.kind != "loan" or ob.status not in SCHEDULED:
            continue
        ends = until(ob)
        late, since = arrears(store, ob.id)
        overdue = f", {money(late)} overdue since {date_text(since)}" if late else ""
        rows.append(f"{ob.id}: {name_of(store, ob.payer)}, {memo(ob.memo)}, {money(ob.cents)} a week{ends}{overdue}")
    if len(rows) > BOOK_LINES:
        rows = rows[:BOOK_LINES] + [Counted(f"({len(rows) - BOOK_LINES} more not shown)")]
    fees: dict[str, int] = {}
    for ob in store.where("obligations", payee=bank.id):
        if ob.penalty:
            unpaid = sum(d.cents - d.paid for d in store.where("dues", obligation=ob.id) if d.status in ("due",) + OWED)
            if unpaid > 0:
                fees[ob.payer] = fees.get(ob.payer, 0) + unpaid
    late = [f"{name_of(store, who)}: late fees of {money(c)} unpaid" for who, c in fees.items()]
    if len(late) > BOOK_LINES:
        late = late[:BOOK_LINES] + [Counted(f"({len(late) - BOOK_LINES} more not shown)")]
    rows += late
    return [bank.name, f"Account: {money(store.balance(bank.id))}"] + rows


# --- an owner's business ------------------------------------------------------------------


def coming(store: Store, ups: list, most: int) -> list[str]:
    """The rows for upcoming payments `ups`, each memo cut to a label: what is overdue first,
    then soonest first, at most `most`, then a line counting the rest; `  nothing` for none."""
    rows = []
    for u in ups:
        late = any(d.status in OWED for d in store.where("dues", obligation=u.obligation, day=u.day))
        day = f"overdue since {date_text(u.day)}" if late else date_text(u.day)
        ob = store.get("obligations", u.obligation) if store.has("obligations", u.obligation) else None
        held = (f"; stopped on {date_text(ob.stopped_on)}, not taken" if ob is not None and ob.status == "breached"
                and ob.stopped_on >= 0 and _lane_b(store) and not 0 <= ob.resumes_on <= u.day else "")   # F2-2
        ref = "" if u.other == CARD else f" ({u.obligation}{held})"      # card spending: no agreement, no id (B8)
        cents = f"about {about(u.cents)}" if u.other == CARD else money(u.cents)   # a week's shopping, foreseen (M5)
        rows.append((not late, u.day, f"  {day}  {cents}  {name_of(store, u.other)}  {memo(u.memo)}{ref}"))
    rows.sort(key=lambda r: r[:2])
    out = [r[2] for r in rows[:most]]
    if len(rows) > most:
        out.append(Counted(f"  ({len(rows) - most} more not shown)"))
    return out or ["  nothing"]


def _coming(store: Store, account: str, most: int = GOING_OUT) -> list[str]:
    return coming(store, [u for u in upcoming(store, account, AHEAD) if u.out], most)


def transfer_rows(store: Store, lines: list, toward: bool = True, reader: str = "") -> list[str]:
    """The rows `statement_lines` shows for a statement's in-and-out `lines`, oldest first; without
    what each was counted toward when `toward` is false. Money someone else moved between their
    own accounts is told as theirs (`statement.other_and_memo`)."""
    return [f"  {date_text(x.day)}  {money(x.cents)}  "
            f"{other_and_memo(store, x if toward else x._replace(memo=_untoward(x.memo)), reader)}" for x in lines]


def _untoward(text: str) -> str:
    """A memo without the ` (counted toward ...)` code wrote after it."""
    at = [i for i in range(len(text)) if text.startswith(" (counted toward ", i) and text.count('"', 0, i) % 2 == 0]
    return text[:at[0]] if at and text.endswith(")") else text


from townsim.town.statement import same_day as _same_day  # noqa: E402


def statement_lines(store: Store, st) -> str:
    """`statement_rows` as text."""
    return "\n".join(statement_rows(store, st))


def statement_rows(store: Store, st, out_most: int = GOING_OUT, in_most: int = COMING_IN,
                   toward: bool = True, reader: str = "") -> list[str]:
    """A statement as `statement.statement_text` lays it out, with every memo cut to a label
    and at most ten payments going out and six coming in."""
    rows = [f"Balance: {money(st.balance)}", *savings_line(store, st.account), f"In and out since {date_text(st.since)}:"]
    if st.earlier and st.lines:
        rows.append(Counted(f"  ({earlier_text(store, st.earlier)})"))
    elif st.earlier:                                  # a count with nothing beneath it would say nothing
        week = max(st.since, st.day - 6)
        rows += [Counted(f"  ({st.earlier} line{'s' * (st.earlier != 1 or not _lane_b(store))} before "
                         f"{date_text(week)} not shown)"), "  nothing since"]
    rows += transfer_rows(store, st.lines, toward, reader)
    if not st.lines and not st.earlier:
        rows.append("  nothing")
    rows.append(f"Going out by {date_text(st.until)}:")
    rows += coming(store, st.out, out_most)
    rows.append(f"Expected in by {date_text(st.until)}:")
    rows += coming(store, st.coming_in, in_most)
    rows.append(lowest_line(st))
    return rows


def baskets(n: int) -> str:
    """`1 basket`, `2 baskets`."""
    return f"{n} basket" + ("" if n == 1 else "s")


def _till(label: str, t) -> str:
    return (f"{label}: sold {baskets(t.sold)}, could not sell {t.turned_stock} for want of stock and "
            f"{t.turned_capacity} for want of staff, threw away {t.spoiled}, took {money(t.takings)}")


def _shelf(store: Store, f) -> str:
    now = week(store.day)
    this = sum(u for u, w in zip(f.stock_units, f.stock_weeks) if w >= now)
    last = sum(u for u, w in zip(f.stock_units, f.stock_weeks) if w == now - 1)
    older = sum(f.stock_units) - this - last
    more = f", {older} older" if older else ""
    return f"On the shelf: {baskets(sum(f.stock_units))} ({this} from this week, {last} from last week{more})"


def _supplier_name(store: Store, sid: str) -> str:
    if not store.has("suppliers", sid):
        return sid
    return name_of_who(store, store.get("suppliers", sid).org)


def business(store: Store, pid: str, weeks: int = 2) -> str:
    """`business_rows` as text."""
    return "\n".join(business_rows(store, pid, weeks))


def business_rows(store: Store, pid: str, weeks: int = 2, out_most: int = GOING_OUT, extras: bool = True) -> list[str]:
    """Each organisation in the town that `pid` owns, as its books and till show it: for a
    shop its account, price, shelf, order, staff, its last `weeks` till weeks (at most two)
    and what goes out from its account this week. "" if they own none."""
    blocks = []
    for org in store.all("orgs"):
        if org.owner != pid or org.outside:
            continue
        lines = [org.name, f"Account: {money(store.balance(org.id))}"]
        shops = store.where("firms", org=org.id)
        for f in shops:
            lines.append(f"Price: {money(f.price)} a basket")
            lines.append(_shelf(store, f))
            if f.order_units > 0:
                lines.append(f"On order for Monday: {baskets(f.order_units)} from "
                             f"{_supplier_name(store, f.order_supplier)}")
            elif f.last_units > 0 and f.last_supplier:
                lines.append(f"Nothing ordered; last week's order was {baskets(f.last_units)} from "
                             f"{_supplier_name(store, f.last_supplier)}")
            else:
                lines.append("Nothing ordered")
            from townsim.town.firms import last_delivery
            got = last_delivery(store, f)
            if got:
                lines.append(got)
        staff = jobs.held(store, org=org.id)
        if staff:
            lines.append("Staff:")
            lines += [f"  {store.get('people', j.person).name}, {j.hours:g} hours, {money(j.weekly)} a week"
                      + extra_line(store, org.id, j.person) for j in staff]
        for f in shops:
            tills = sorted((t for t in store.all("tills") if t.firm == f.id), key=lambda t: -t.week)
            for label, t in list(zip(("Last week", "The week before"), tills))[:max(0, min(weeks, 2))]:
                lines.append(_till(label, t))
            if extras:
                lines += _shop_extras(store, org, f)
        lines.append(f"Going out by {date_text(store.day + AHEAD)}:")
        lines += _coming(store, org.id, out_most)
        coming_in = [u for u in upcoming(store, org.id, AHEAD) if not u.out]
        if coming_in:
            lines.append(f"Expected in by {date_text(store.day + AHEAD)}:")
            lines += coming(store, coming_in, COMING_IN if out_most >= GOING_OUT else max(1, out_most // 2))
        blocks += lines
    return blocks


def extra_accepted(store: Store, org: str, pid: str) -> tuple[float, int, list[str]]:
    """(hours, cents, request ids) of the extra hours at `org` that `pid` has accepted this week:
    offers of shifts accepted whose pay was agreed from this Monday on."""
    monday = store.day - dow(store.day)
    home = store.get("people", pid).household
    agreed = {(o.cents, o.first) for o in store.where("obligations", payer=org)
              if o.payee == home and o.kind == "wage" and o.memo.startswith("extra hours at ") and o.made_on >= monday}
    found = [rq for rq in store.where("requests", status="accepted")
             if rq.kind == "shifts" and rq.org == org and rq.to == pid and (rq.pay, rq.first) in agreed]
    return round(sum(rq.hours for rq in found), 2), sum(rq.pay for rq in found), [rq.id for rq in found]


def extra_line(store: Store, org: str, pid: str) -> str:
    """`; this week 6 extra hours accepted, $81.30 (rq4)` for a member of staff who has; else ""."""
    h, cents, ids = extra_accepted(store, org, pid)
    if not ids:
        return ""
    return f"; this week {h:g} extra hours accepted, {money(cents)} ({', '.join(ids)})"


def standing_order(store: Store, org: str) -> list[str]:
    """`Standing order: <n> baskets a week from <supplier> at <$x>, delivered Mondays; comes again
    each week until changed` for each shop of `org` with an order; nothing for one without."""
    out = []
    for f in store.where("firms", org=org):
        if f.order_units > 0 and store.has("suppliers", f.order_supplier):
            units, sid, cents = f.order_units, f.order_supplier, f.order_cents
        elif f.last_units > 0 and store.has("suppliers", f.last_supplier):
            units, sid = f.last_units, f.last_supplier
            cents = store.get("suppliers", sid).unit_cents
        else:
            continue
        out.append(f"Standing order: {baskets(units)} a week from {_supplier_name(store, sid)} at {money(cents)}, "
                   f"delivered Mondays; comes again each week until changed")
    return out


def _last_delivery(store: Store, f) -> str:
    cause = f"routine:delivery:{f.id}"
    for x in reversed(store.ledger.transfers):
        if x.cause == cause:
            got = int(x.memo.split()[0]) if x.memo.split()[0].isdigit() else 0
            each = f" at {money(x.cents // got)} a basket" if got else ""
            return f"Last delivery: {date_text(x.t)}, {baskets(got)}{each} from {name_of(store, x.dst)}"
    return ""


_SPENT_ON = {"stock": "stock", "wages": "wages", "rent": "rent and running costs", "loans": "loans", "other": "other"}


def _week_money(store: Store, org) -> str:
    """What the shop's account took and paid out last week (Monday to Sunday), from its own
    account: `Last week's money: took <$x>, paid out <$y> (stock <$a>, wages <$b>, rent and running costs
    <$c>, ...), <$x - $y> over` (or `short`), and what else came in that week; an opening balance
    is not money that came in."""
    monday = store.day - dow(store.day) - 7
    if monday < 0:
        return ""
    took = other_in = 0
    out = {"stock": 0, "wages": 0, "rent": 0, "loans": 0, "other": 0}
    for x in store.ledger.transfers[bisect_left(store.ledger.transfers, monday, key=lambda x: x.t):]:
        if x.t > monday + 6:
            break
        if x.cause == "routine:setup":
            continue
        if x.dst == org.id:
            if x.cause == firms.SHOPPING:
                took += x.cents
            else:
                other_in += x.cents
        elif x.src == org.id:
            out[_spent_on(store, x)] += x.cents
    spent = sum(out.values())
    paid = ", ".join(f"{_SPENT_ON[k]} {money(v)}" for k, v in out.items() if v)
    line = f"Last week's money: took {money(took)}, paid out {money(spent)}" + (f" ({paid})" if paid else "")
    line += f", {money(abs(took - spent))} {'over' if took >= spent else 'short'}"
    return line + (f"; {money(other_in)} more came in besides" if other_in else "")


def _spent_on(store: Store, x) -> str:
    if x.cause.startswith("routine:delivery:"):
        return "stock"
    if x.cause.startswith("routine:collect:"):
        due = x.cause.removeprefix("routine:collect:")
        if store.has("dues", due):
            kind = store.get("obligations", store.get("dues", due).obligation).kind
            return {"wage": "wages", "rent": "rent", "loan": "loans"}.get(kind, "other")
    return "other"


def _shop_extras(store: Store, org, f) -> list[str]:
    """What else an owner plainly knows of their shop: the last delivery, the suppliers' prices,
    last week's money, and the prices in the other shops' windows."""
    lines = [x for x in (_last_delivery(store, f), _week_money(store, org)) if x]
    prices = [f"{name_of_who(store, sp.org)} {money(sp.unit_cents)}" for sp in store.all("suppliers")]
    if prices:
        lines.append(f"Suppliers' prices a basket today: {'; '.join(prices)}")
    rivals = [f"{store.get('orgs', g.org).name} {money(g.price)}" for g in store.all("firms")
              if g.need == f.need and g.org != org.id and store.has("orgs", g.org)]
    if rivals:
        lines.append(f"Prices a basket in the other shops: {'; '.join(rivals)}")
    return lines


def till_weeks(store: Store, pid: str) -> int:
    """How many till weeks `business` shows for `pid` at most (two, or fewer when fewer closed)."""
    shops = [f for o in store.all("orgs") if o.owner == pid and not o.outside for f in store.where("firms", org=o.id)]
    return max((min(2, len([t for t in store.all("tills") if t.firm == f.id])) for f in shops), default=0)


# --- how a trade works ----------------------------------------------------------------------


def knowhow(store: Store, pid: str) -> list[str]:
    """`KNOWHOW` for `pid`'s kind, with the figures read from their own shop; none for a kind
    with no trade. A line that needs a figure their rows do not give is left out."""
    p = store.get("people", pid)
    lines = KNOWHOW.get(p.kind, [])
    shop = next((f for o in store.all("orgs") if o.owner == pid and not o.outside
                 for f in store.where("firms", org=o.id)), None)
    figures = {"staff_week": f"{firms.HOURS_PER_STAFF:g}", "carry": str(CARRY_PER_100)}
    if shop is not None:
        figures |= {"shelf_weeks": str(shop.shelf_weeks), "per_staff": str(shop.units_per_staff)}
    out = []
    for line in lines:
        try:
            out.append(line.format(**figures))
        except KeyError:
            continue
    return out


__all__ = ["KNOWHOW", "RELATION", "bank_book", "business", "knowhow", "owed_lines", "people_known", "people_lines",
           "ranks", "till_weeks", "when", "who"]


def _lane_b(store: Store) -> bool:
    from townsim.town import lane_b
    return lane_b.installed(store)
