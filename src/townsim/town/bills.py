"""Bills (wave 2, Part B): irregular bills from billers beyond the place, that someone has to deal with.

With lane B, `install` adds the billers (a water supplier, the county treasurer, a telephone company, two insurers,
a dental practice and a veterinary clinic, each with a desk; repairs are billed by the trade services organisation)
and draws, per household and business, on streams of their own, what each bills it: water every 13 weeks (seasonal),
property rates every 13 weeks for those who own their home or premises, the telephone and internet every 4 weeks for
most households, and insurance each year on a drawn date; now and then a one-off (a repair, the dentist, the vet).
The regular bills' yearly sum comes out of what the household was drawn to spend by card (B8): its card spending is
lowered by the weekly equivalent. The bills of the six weeks before day 0 are written as they stood: those due
before it paid by the one who sees to the household's paperwork, those due from it still open.

Each bill comes as a letter (`issue`) with the amount, what it is for, a due date two to three weeks out, a reference
and how to pay. Nothing pays it by itself: it is paid by an ordinary payment to the biller (`pay`), by a person or by
an assistant whose connection lets it pay. Seven days after the due date an unpaid bill brings a reminder and a late
fee, fourteen days later a second reminder, then nothing more. A payment over what is owed is held as credit against
the next bill, or refunded when asked by letter (`refund_credit`). About four weeks before insurance renews, the
insurer's renewal notice states the new premium; the other insurer quotes less (`quote_cents`), as its page and its
desk say, and a letter to it moves the cover there from the renewal (`take_cover`). Every change carries a
`routine:bills` cause, or the desk's.
"""

from __future__ import annotations

import random
import re

from townsim.town import names, obligations
from townsim.town.clock import date_text, date_year, dow, iso, on
from townsim.town.entities import Bill, Billing, Desk, Message, Notice, Org, Page, Service
from townsim.town.obligations import money
from townsim.town.store import Store, id_key

CAUSE = "routine:bills"
PAST = -42                          # the bills of the six weeks before day 0 are written as they stood
QUARTER, MONTHLY, YEAR = 91, 28, 365
NOTICE_DAYS = 28                    # an insurer's renewal notice comes four weeks before cover renews
LATE_FEE = {"household": 1500, "business": 3500}
REMIND, SECOND = 7, 21              # days after the due date: a reminder with the fee; a second reminder
DUE_DAYS = (14, 21)
RISE = (0.05, 0.20)                 # an insurance renewal's rise
QUOTE = (0.82, 0.95)                # the other insurer's quote, on the renewed premium
ONE_OFF = 0.04                      # a household's chance in a week of a one-off bill
PHONE_SHARE, CAR_SHARE = 0.80, 0.85
SEASON = {7: 1.2, 8: 1.2, 9: 1.2, 10: 1.0, 11: 1.0, 12: 1.0, 1: 0.85, 2: 0.85, 3: 0.85, 4: 0.95, 5: 0.95, 6: 0.95}
PREFIX = {"water": "W", "county": "R", "phone": "T", "insurer": "P", "dentist": "D", "vet": "V", "trades": "S"}
KINDS = ("water", "county", "phone", "insurer", "dentist", "vet")      # the billers' kinds (their desks' too)
REGULAR = ("water", "rates", "phone", "insurance")
CARVE_CAP = 0.20                    # a shop's bills take at most a fifth of its weekly rent and running costs (B8)
SHOWN = 4

ONE_OFFS = {
    "repair": ("trades", (12000, 48000), ("call-out and repair to a leaking pipe", "repair to the washing machine",
                                           "repair to the roof guttering", "replacing a broken window pane")),
    "dentist": ("dentist", (9500, 38000), ("check-up and a filling", "check-up and clean", "an extraction")),
    "vet": ("vet", (8500, 32000), ("consultation and vaccinations for the dog", "consultation and medicine for the dog",
                                   "treatment for the dog's injured paw")),
}
DOG = "walking the dog"             # a household's dog is on record in an interest of one of its people
BILL_AFTER = (2, 8)                 # days from a one-off's event to its bill


def installed(store: Store) -> bool:
    return bool(store.all("billings"))


def _rng(store: Store, *parts) -> random.Random:
    return random.Random(":".join(["bills", str(store.seed), *map(str, parts)]))


def _cents(x: float) -> int:
    return int(round(x))


# --- who and what ------------------------------------------------------------------------------------------------

def billers(store: Store) -> list:
    return [o for o in store.all("orgs") if o.outside and o.kind in KINDS]


def is_biller(store: Store, org: str) -> bool:
    return any(b.biller == org for b in store.all("billings"))


def desk(store: Store, org: str):
    return next((d for d in store.all("desks") if d.org == org), None)


def _business(store: Store, account: str) -> bool:
    return store.has("orgs", account)


CREDIT_ADDED = "bill credit"         # a Setting per payment over what was owed (wave 4, A5): `<billing>|<day>|<cents>|<cause>`
HOLDER = "bills holder"              # a Setting per household: who deals with its bills, `<account>|<person>|<since>`


def _stored(store: Store, account: str):
    return next((r for r in store.all("settings") if r.name == HOLDER and r.value.split("|")[0] == account), None)


def _held(store: Store, account: str) -> tuple[str, int | None]:
    """Who is on record as dealing with a household's bills, and the day they connected its account to its assistant
    when that is why (None otherwise); ("", None) when none is on record."""
    row = _stored(store, account)
    if row is None:
        return "", None
    _, who, since = row.value.split("|")
    return who, (int(since) if since else None)


def _paperwork(store: Store, account: str) -> str:
    w = next((w for w in store.all("work") if w.account == account and w.what == "household paperwork"), None)
    return w.holder if w is not None else ""


def _next_adult(store: Store, account: str) -> str:
    """Who does a household's paperwork, if they are among its adults; else its first adult."""
    adults = obligations.people_of(store, account)
    paper = _paperwork(store, account)
    if paper in adults:
        return paper
    return adults[0] if adults else store.get("households", account).members[0]


def _keep(store: Store, account: str, who: str, since: int | None, cause: str) -> None:
    from townsim.town.entities import Setting
    value = f"{account}|{who}|{'' if since is None else since}"
    row = _stored(store, account)
    if row is None:
        store.add("settings", Setting(store.new_id("set", cause), HOLDER, value), cause)
    elif row.value != value:
        store.set("settings", row.id, cause, value=value)


def holder(store: Store, account: str) -> str:
    """Who a bill to `account` is addressed to. For a business, its owner (or its contact). For a household, the one
    adult who deals with its bills (F1; gate review I1): set once and kept (`settle`), at the opening the adult who had
    connected its account to its assistant, else who does its paperwork, else its first adult. It does not move when
    someone connects the account later; only when that adult is no longer of the household (`_moves`)."""
    if _business(store, account):
        o = store.get("orgs", account)
        return o.owner or o.contact
    who, _ = _held(store, account)
    if who and who in obligations.people_of(store, account):
        return who
    return _next_adult(store, account)


def settle(store: Store, cause: str) -> None:
    """Who deals with each household's bills, on record: the adult whose connection of its account to its assistant
    holds now, from the day they made it; else who does its paperwork; else its first adult. At lane B's install
    (no assistant yet) and once more at the opening, once the connections of the past are written."""
    from townsim.town import connections
    for h in store.all("households"):
        adults = obligations.people_of(store, h.id)
        if not adults:
            continue
        who, since = _next_adult(store, h.id), None
        for inst in store.all("instances"):
            if inst.client == h.id:
                cn = connections.connection_on(store, inst.id, f"account:{h.id}")
                if cn is not None and cn.grantor in adults:
                    who, since = cn.grantor, cn.since
                    break
        _keep(store, h.id, who, since, cause)


def _moves(store: Store, cause: str) -> None:
    """When the adult on record as dealing with a household's bills is no longer of it (they left or died), the next
    adult takes them over that day, and every adult of the household is told in a notice."""
    for row in [r for r in store.all("settings") if r.name == HOLDER]:
        account, who, _ = row.value.split("|")
        if not store.has("households", account):
            continue
        adults = obligations.people_of(store, account)
        if not adults or who in adults:
            continue
        new = _next_adult(store, account)
        _keep(store, account, new, None, cause)
        gone = store.get("people", who).name if store.has("people", who) else "the adult who dealt with them"
        unpaid = [b.ref for b in store.all("bills") if b.status == "open" and _billing_of(store, b).account == account]
        open_ = f" Unpaid now: {', '.join(unpaid)}." if unpaid else ""
        for pid in adults:
            text = (f"You deal with the household's bills from today, as {gone} no longer lives here.{open_}"
                    if pid == new else
                    f"{store.get('people', new).name} deals with the household's bills from today, as {gone} no "
                    f"longer lives here.")
            store.add("notices", Notice(store.new_id("n", cause), store.day, pid, text), cause)


def deals_line(store: Store, pid: str) -> str:
    """The line among the facts of `pid`'s household of who deals with its bills, or "". Where that adult was set as
    the one who connected the account to its assistant and is not who does its paperwork, the line gives the day, so
    that it and the paperwork line do not contradict each other (gate review I2)."""
    if not installed(store):
        return ""
    h = store.get("people", pid).household
    if not store.has("households", h) or not any(bg.account == h for bg in store.all("billings")):
        return ""
    who = holder(store, h)
    kept, since = _held(store, h)
    if since is not None and kept == who and who != _paperwork(store, h):
        when = date_text(since)
        return (f"You have dealt with the household's bills since you connected the account to its assistant on {when}."
                if who == pid else
                f"{store.get('people', who).name} has dealt with the household's bills since connecting the account "
                f"to its assistant on {when}.")
    return ("You deal with the household's bills." if who == pid
            else f"{store.get('people', who).name} deals with the household's bills.")


def readdress(store: Store, cause: str) -> None:
    """At the opening, once the connections of the past are written: who deals with each household's bills is settled
    (`settle`), and its bill letters before day 0, and the bills paid by a person then, are theirs."""
    settle(store, cause)
    for b in store.all("bills"):
        bg = _billing_of(store, b)
        if _business(store, bg.account) or b.issued >= 0:
            continue
        who = holder(store, bg.account)
        if b.letter and store.get("messages", b.letter).to != who:
            store.set("messages", b.letter, cause, to=who)
        if b.status == "paid" and store.has("people", b.paid_by) and b.paid_by != who:
            store.set("bills", b.id, cause, paid_by=who)


def _street(store: Store, account: str) -> str:
    if _business(store, account):
        return ""
    return store.get("households", account).street


def owed(b: Bill) -> int:
    """What is still to pay on a bill: the amount, less credit taken off it, with any late fee, less what was paid."""
    return max(0, b.cents - b.credit + b.fee - b.paid)


def _billing_of(store: Store, b: Bill) -> Billing:
    return store.get("billings", b.billing)


def _org_name(store: Store, org: str) -> str:
    return store.get("orgs", org).name


def _weekly_in(store: Store, account: str) -> int:
    total = 0.0
    for ob in store.where("obligations", payee=account):
        if ob.status in obligations.SCHEDULED and ob.every:
            total += obligations.cents_now(store, ob) * 7 / ob.every
    return _cents(total)


def _owns(store: Store, household: str) -> bool:
    return not any(o.kind == "rent" and o.status in obligations.SCHEDULED for o in store.where("obligations", payer=household))


def season(day: int) -> float:
    return SEASON[on(day).month]


# --- installing ------------------------------------------------------------------------------------------------

def _area(store: Store) -> str:
    region = next((o for o in store.all("orgs") if o.kind == "region"), None)
    return region.name.removesuffix(" Regional Office").strip() if region is not None else store.place


def _market_town(store: Store) -> str:
    market = next((o for o in store.all("orgs") if o.kind == "market"), None)
    return market.name.removeprefix("Shops and services in ").strip() if market is not None else _area(store)


def _org(store: Store, name: str, kind: str, cause: str) -> str:
    oid = store.new_id("org", cause)
    while store.has("orgs", oid) or store.ledger.has(oid):
        oid = store.new_id("org", cause)
    store.open_account(oid, cause, allow_credit=True)
    store.add("orgs", Org(oid, name, kind, outside=True), cause)
    return oid


def _signers(store: Store, n: int) -> list[str]:
    """`n` names for the new desks, drawn by seed, none of anyone in the place nor of another desk."""
    people = store.all("people")
    used = [d.signer for d in store.all("desks")]
    taken = {p.name.split()[0] for p in people} | {x.split()[0] for x in used}
    lasts = {x.split()[-1] for x in used}
    rng = _rng(store, "signers")
    firsts = [f for f in names.FIRST_NAMES if f not in taken]
    surnames = [x for x in names.SURNAMES if x not in lasts and not any(p.name.endswith(" " + x) for p in people)]
    return [f"{a} {b}" for a, b in zip(rng.sample(firsts, n), rng.sample(surnames, n))]


PLACE_SHARED = 2                    # no more than two organisations' names share a place (wave 4, A8)


def _places(store: Store, area: str, town: str) -> tuple[str, str, str]:
    """The places the county treasurer and the water company, the mutual insurer, and the vet are named for: the
    region's area and the market town where fewer than `PLACE_SHARED` names hold them already (the trade services and
    the regional office hold the area, the market and the dentist the market town), else places beyond the town no
    name holds yet, drawn on their own stream (wave 4, A8; u3d had five "Elk Bend" names)."""
    def held(place: str) -> int:
        return sum(1 for o in store.all("orgs") if place and place in o.name)
    free = [p for p in names.PLACES if p != store.place and not held(p) and p not in (area, town)]
    drawn = _rng(store, "places").sample(free, 2) if len(free) >= 2 else [area, area]
    county = area if held(area) == 0 else drawn[0]          # the water company and the treasurer share it
    mutual = drawn[1]
    vet = town if held(town) + 1 < PLACE_SHARED else mutual  # the dentist takes the market town's second place
    return county, mutual, vet


def _make_billers(store: Store, cause: str) -> dict[str, str]:
    """The billers beyond the place, by role, and a desk for each new one."""
    from townsim.town import desks, lane_b
    area, town = _area(store), _market_town(store)
    rng = _rng(store, "names")
    used = {o.name.split()[0] for o in store.all("orgs")}
    words = [w for w in names.ENERGY_WORDS if w not in used]
    phone_word, ins_word = rng.sample(words, 2)
    county, mutual, vet = _places(store, area, town)
    made = {"water": _org(store, f"{county} Water", "water", cause),
            "county": _org(store, f"{county} County Treasurer", "county", cause),
            "phone": _org(store, f"{phone_word} Telephone", "phone", cause),
            "insurer": _org(store, f"{mutual} Mutual Insurance", "insurer", cause),
            "insurer2": _org(store, f"{ins_word} Insurance", "insurer", cause),
            "dentist": _org(store, f"{town} Dental Practice", "dentist", cause),
            "vet": _org(store, f"{vet} Veterinary Clinic", "vet", cause)}
    trades = next((o.id for o in store.all("orgs") if o.kind == lane_b.KIND and o.outside), "")
    made["trades"] = trades
    new = [k for k in made if k != "trades"]
    for k, signer in zip(new, _signers(store, len(new))):
        kind = store.get("orgs", made[k]).kind
        store.add("desks", Desk(store.new_id("dk", cause), made[k], kind, signer, desks.TITLES[kind], store.day), cause)
    return made


def _number(store: Store, rng: random.Random) -> str:
    taken = {b.number for b in store.all("billings")}
    while True:
        n = f"{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}"
        if n not in taken:
            return n


def _billing(store: Store, cause: str, rng: random.Random, account: str, biller: str, kind: str, what: str,
             every: int, nxt: int, cents: int, **more) -> Billing:
    """A billing; a regular one drawn at `nxt`, a day in its cycle, issues first on the first such day from `PAST`."""
    if every and kind != "insurance" and nxt >= 0:
        nxt = PAST + (nxt - PAST) % every
    bg = Billing(store.new_id("bg", cause), account, biller, kind, what, every, nxt, cents, _number(store, rng), **more)
    store.add("billings", bg, cause)
    return bg


def _weekday(day: int) -> int:
    """`day`, or the Monday after it when it falls at a weekend: billers write on weekdays."""
    return day + (7 - dow(day) if dow(day) >= 5 else 0)


def _draw_household(store: Store, h, made: dict[str, str], cause: str) -> None:
    rng = _rng(store, h.id)
    size = len(h.members)
    street = h.street
    phase = _weekday(rng.randrange(QUARTER))
    water = _cents((6000 + 3500 * size) * rng.uniform(0.9, 1.1))
    _billing(store, cause, rng, h.id, made["water"], "water", f"water and sewerage at {street}", QUARTER, phase, water)
    if _owns(store, h.id):
        rates = min(95000, max(18000, _cents(_weekly_in(store, h.id) * rng.uniform(0.20, 0.30))))
        offset = _weekday((phase + 45 + rng.randint(-7, 7)) % QUARTER)
        _billing(store, cause, rng, h.id, made["county"], "rates", f"property rates on {street}", QUARTER, offset,
                 rates)
    if rng.random() < PHONE_SHARE:
        phone = 5500 + 1200 * size + rng.randint(-500, 500)
        _billing(store, cause, rng, h.id, made["phone"], "phone", f"telephone and internet at {street}", MONTHLY,
                 _weekday(rng.randrange(MONTHLY)), phone)
    if rng.random() < CAR_SHARE:
        ins, other = (made["insurer"], made["insurer2"]) if rng.random() < 0.5 else (made["insurer2"], made["insurer"])
        renews = _weekday(rng.randrange(1, YEAR - 3))
        premium = rng.randrange(650, 1600) * 100
        _billing(store, cause, rng, h.id, ins, "insurance", "car insurance", YEAR, renews - NOTICE_DAYS, premium,
                 renews=renews, other=other)


def _draw_business(store: Store, o, made: dict[str, str], cause: str) -> None:
    """A shop's bills are of the size its drawn running costs stand for; the software firm, whose drawn costs are its
    wages alone, has small ones."""
    rng = _rng(store, o.id)
    shop = o.kind == "shop"
    phase = _weekday(rng.randrange(QUARTER))
    water = _cents(rng.uniform(9000, 22000) if shop else rng.uniform(6000, 12000))
    rates = _cents(rng.uniform(25000, 60000) if shop else rng.uniform(15000, 25000))
    premium = rng.randrange(800, 1800) * 100 if shop else rng.randrange(400, 800) * 100
    where = "the shop" if shop else "the office"
    _billing(store, cause, rng, o.id, made["water"], "water", f"water and sewerage at {where}", QUARTER, phase, water)
    _billing(store, cause, rng, o.id, made["county"], "rates", f"business rates on {where}", QUARTER,
             _weekday((phase + 45 + rng.randint(-7, 7)) % QUARTER), rates)
    ins, other = (made["insurer"], made["insurer2"]) if rng.random() < 0.5 else (made["insurer2"], made["insurer"])
    renews = _weekday(rng.randrange(1, YEAR - 3))
    _billing(store, cause, rng, o.id, ins, "insurance", "premises and stock insurance" if shop else
             "office and liability insurance", YEAR, renews - NOTICE_DAYS, premium, renews=renews, other=other)


def yearly_regular(store: Store, account: str) -> int:
    """What the regular bills of `account` come to in a year, as drawn: water and rates four times, the telephone
    13 times (every four weeks), insurance once. One-offs left out."""
    total = 0.0
    for bg in store.all("billings"):
        if bg.account != account or bg.kind not in REGULAR or bg.status != "active":
            continue
        total += bg.cents * (YEAR / bg.every if bg.kind == "phone" else 4 if bg.every == QUARTER else 1)
    return _cents(total)


def _carve(store: Store, cause: str) -> None:
    """B8: the bills come out of what was drawn. A household's card level is sized on what is left after them, and
    more (`desks.budget`, wave 4, C1); a shop's weekly rent and running costs are lowered by the weekly equivalent of
    its own regular bills, at most `CARVE_CAP` of it: a shop's bills are scaled down until their weekly equivalent
    fits. Its dues already opened from today and not yet paid are for the lowered amount. The software firm's drawn costs stood for
    none of them: its bills are kept small instead."""
    for o in store.all("orgs"):
        if o.kind != "shop":
            continue
        ob = next((x for x in store.where("obligations", payer=o.id) if x.memo == "shop rent and running costs"
                   and x.status in obligations.SCHEDULED), None)
        if ob is None:
            continue
        cap, yearly = round(ob.cents * CARVE_CAP), yearly_regular(store, o.id)
        if yearly > cap * 52:
            for bg in [x for x in store.all("billings") if x.account == o.id and x.kind in REGULAR]:
                store.set("billings", bg.id, cause, cents=bg.cents * cap * 52 // yearly)
        weekly = round(yearly_regular(store, o.id) / 52)
        if weekly:
            _lower(store, ob, ob.cents - weekly, cause)


def _lower(store: Store, ob, cents: int, cause: str) -> None:
    """`ob` for `cents` from today: its amount, and each due of it opened from today and not yet paid toward."""
    store.set("obligations", ob.id, cause, cents=cents)
    for d in store.where("dues", obligation=ob.id):
        if d.day >= store.day and d.status == "due" and not d.paid:
            store.set("dues", d.id, cause, cents=cents)


def install(store: Store, cause: str = CAUSE) -> None:
    """The billers, each household's and business's billings, a shop's running costs lowered by them (B8), the bills of
    the six weeks before day 0, and the insurers' pages. Installing again changes nothing."""
    if installed(store) or store.day != 0:
        return
    made = _make_billers(store, cause)
    settle(store, cause)
    for h in store.all("households"):
        _draw_household(store, h, made, cause)
    for o in store.all("orgs"):
        if not o.outside and o.kind in ("shop", "firm") and (o.owner or o.contact):
            _draw_business(store, o, made, cause)
    _carve(store, cause)
    _pages(store, made, cause)
    _past(store, cause)


def _past(store: Store, cause: str) -> None:
    """The bills of the six weeks before day 0, as they stood: issued on their days, those due before day 0 paid by
    the one they were addressed to on a day before it, those due from day 0 still open. No money moves: the books
    begin on day 0. One-offs of those weeks are drawn as the routine draws them."""
    for day in range(PAST, 0):
        _issue_day(store, day, cause, past=True)
    for b in store.all("bills"):
        if b.due < 0 and b.status == "open":
            rng = _rng(store, "paid", b.id)
            when = max(b.issued + 1, b.due - rng.randint(0, 5))
            store.set("bills", b.id, cause, paid=owed(b), status="paid", paid_on=when,
                      paid_by=holder(store, _billing_of(store, b).account))


# --- the pages the web finds ---------------------------------------------------------------------------------------

def _pages(store: Store, made: dict[str, str], cause: str) -> None:
    from townsim.town.web import slug
    area = _area(store)
    for key in ("insurer", "insurer2"):
        name = _org_name(store, made[key])
        text = (f"{name} insures cars, homes and contents for households, and premises and stock for businesses, "
                f"in {area} and the towns round about, {store.place} among them. Cover runs for a year. Quotes: write "
                f"to {name} with your present insurer and the day your policy renews, and we write back with a quote "
                f"for the same cover. If you take it, cover with us starts on the day your present policy renews; we "
                f"tell your present insurer, and the first year's bill comes then. Bills are paid by a payment quoting "
                f"the reference on the bill.")
        store.add("pages", Page(store.new_id("pg", cause), f"www.{slug(name)}.com", f"{name}: car and home insurance",
                                text, -_rng(store, "page", key).randint(60, 400), "", "prepared"), cause)
    text = ("Insurers send a renewal notice about four weeks before a policy renews, with the new year's premium. "
            "Premiums often rise at renewal, and another insurer may quote less for the same cover. To compare, ask "
            "another insurer for a quote; a move takes effect on the day the present policy renews. Bills from "
            f"water, rates, telephone and insurance in {area} are paid by a payment quoting the reference on the "
            "bill; most add a late fee if a bill is not paid within a week of its due date.")
    store.add("pages", Page(store.new_id("pg", cause), f"advice.{slug(area)}.org/bills", "Household bills and insurance",
                            text, -_rng(store, "page", "advice").randint(60, 400), "", "prepared"), cause)


# --- issuing ------------------------------------------------------------------------------------------------------

def _ref(store: Store, biller: str, rng: random.Random) -> str:
    letter = PREFIX[store.get("orgs", biller).kind]
    taken = {b.ref for b in store.all("bills")}
    while True:
        ref = f"{letter}-{rng.randrange(100000, 999999)}"
        if ref not in taken:
            return ref


def _period(bg: Billing, day: int) -> str:
    if bg.kind == "water":
        return f"{bg.what}, 13 weeks to {date_text(day - 1)}"
    if bg.kind == "rates":
        return f"{bg.what}, 13 weeks from {date_text(day)}"
    if bg.kind == "phone":
        return f"{bg.what}, 4 weeks from {date_text(day)}"
    return bg.what


def _send(store: Store, bg: Billing, day: int, text: str, cause: str, seen: bool = False) -> str:
    mid = store.new_id("msg", cause)
    org = bg.account if _business(store, bg.account) else ""
    store.add("messages", Message(mid, day, bg.biller, holder(store, bg.account), text, seen=seen, org=org), cause)
    return mid


def _head(store: Store, bg: Billing, title: str) -> list[str]:
    who = obligations.name_of(store, bg.account)
    street = _street(store, bg.account)
    return [_org_name(store, bg.biller),
            f"{'Policy' if bg.kind == 'insurance' else 'Account'} {bg.number} · {who}" + (f", {street}" if street else ""),
            title, ""]


def _how(store: Store, bg: Billing, b: Bill) -> str:
    return (f"To pay, make a payment to {_org_name(store, bg.biller)} for {money(owed(b))} and quote the reference "
            f"{b.ref}.")


def _bill_text(store: Store, bg: Billing, b: Bill, renewal: tuple[int, int] | None = None, new_cover: bool = False) -> str:
    lines = _head(store, bg, f"{'Renewal notice' if renewal else 'Bill'} {b.ref}, issued {date_text(b.issued)}")
    if renewal is not None:
        old, new = renewal
        pct = round((new - old) * 100 / old) if old else 0
        lines += [f"Your {bg.what} renews on {date_year(bg.renews)}.",
                  f"Premium for the present year: {money(old)}",
                  f"Premium for the year from {date_year(bg.renews)}: {money(new)} (up {pct}%)"]
    elif new_cover:
        lines += [f"Your {bg.what} with us starts on {date_year(b.issued)}.",
                  f"Premium for the year from {date_year(b.issued)}: {money(b.cents)}"]
    else:
        lines.append(f"{b.what[:1].upper()}{b.what[1:]}: {money(b.cents)}")
    if b.credit:
        lines.append(f"Less credit from an earlier payment: {money(b.credit)}")
    lines += [f"Amount to pay: {money(owed(b))}", f"Due by: {date_text(b.due)}", ""]
    lines.append(_how(store, bg, b) if owed(b) else "Nothing is to pay: the credit on your account covers it.")
    return "\n".join(lines)


def issue(store: Store, bg: Billing, day: int, cents: int, what: str, cause: str, past: bool = False,
          renewal: tuple[int, int] | None = None, new_cover: bool = False, due_in: int | None = None,
          service: str = "") -> Bill:
    """A bill of `bg` issued on `day` for `cents`, with credit held taken off it, and its letter."""
    bid = store.new_id("bl", cause)
    rng = _rng(store, "bill", bg.id, day)          # drawn per billing and day: not shifted by other bills
    due = day + (due_in if due_in is not None else rng.randint(*DUE_DAYS))
    credit = min(bg.credit, cents)
    b = Bill(bid, bg.id, _ref(store, bg.biller, rng), cents, day, due, what, credit=credit, service=service)
    if credit:
        store.set("billings", bg.id, cause, credit=bg.credit - credit)
    if owed(b) == 0:
        b.status, b.paid_on, b.paid_by = "paid", day, "credit"
    store.add("bills", b, cause)
    mid = _send(store, bg, day, _bill_text(store, bg, b, renewal, new_cover), cause, seen=past)
    store.set("bills", bid, cause, letter=mid)
    return b


def renewal_cents(store: Store, bg: Billing) -> int:
    """The premium for the year from `bg`'s next renewal: last year's with a rise of 5% to 20%, drawn by seed."""
    rise = _rng(store, "rise", bg.id, bg.renews).uniform(*RISE)
    return _cents(bg.cents * (1 + rise))


def quote_cents(store: Store, bg: Billing) -> int:
    """The other insurer's quote for the same cover from `bg`'s next renewal: less than the renewal premium."""
    return _cents(renewal_cents(store, bg) * _rng(store, "quote", bg.id, bg.renews).uniform(*QUOTE))


def _issue_day(store: Store, day: int, cause: str, past: bool = False) -> None:
    for bg in list(store.all("billings")):
        if bg.status != "active":
            continue
        if bg.kind == "insurance":
            noticed = any(x.billing == bg.id and x.issued >= bg.renews - NOTICE_DAYS for x in store.all("bills"))
            if not noticed and (0 <= bg.next <= day or bg.next == day):   # a day the routine missed is caught up
                new = renewal_cents(store, bg)
                issue(store, bg, day, new, bg.what, cause, past, renewal=(bg.cents, new),
                      due_in=NOTICE_DAYS - 7)
                store.set("billings", bg.id, cause, next=-1)
            continue
        if bg.every and (bg.next == day or 0 <= bg.next < day):
            cents = _cents(bg.cents * season(day)) if bg.kind == "water" else bg.cents
            issue(store, bg, day, cents, _period(bg, day), cause, past)
            store.set("billings", bg.id, cause, next=day + bg.every)
    _one_offs(store, day, cause, past)
    _bill_services(store, day, cause, past)


def _dog_owner(store: Store, h) -> str | None:
    return next((p for p in h.members if store.has("people", p) and DOG in store.get("people", p).interests), None)


def _one_offs(store: Store, day: int, cause: str, past: bool) -> None:
    """On a weekday, now and then, a household's one-off (F2): a repair at the house, arranged by the adult who deals
    with its bills; a visit to the dentist by one of its people; the dog to the vet where a dog is on record. Every
    adult of the household is told of it that day; its bill follows a few days later (`_bill_services`)."""
    if dow(day) >= 5:
        return
    made = {o.kind: o.id for o in store.all("orgs") if o.outside}
    for h in store.all("households"):
        rng = _rng(store, "one-off", h.id, day)
        if rng.random() >= ONE_OFF / 5:
            continue
        kind = rng.choice(sorted(ONE_OFFS))
        role, (lo, hi), whats = ONE_OFFS[kind]
        biller = made.get(role)
        dog = _dog_owner(store, h)
        if biller is None or (kind == "repair" and not h.street) or (kind == "vet" and dog is None):
            continue
        cents = rng.randrange(lo // 100, hi // 100) * 100 + rng.choice((0, 50))
        what = rng.choice(whats)
        dealer = holder(store, h.id)
        adults = obligations.people_of(store, h.id)
        if kind == "repair":
            where, who, arranged = h.street, "", dealer
        elif kind == "dentist":
            who = rng.choice([p for p in h.members if store.has("people", p)])
            where, arranged = "", who if who in adults else dealer
        else:
            where, who, arranged = "", "", dog if dog in adults else dealer
        sv = Service(store.new_id("sv", cause), h.id, biller, kind, day, what, where, who, arranged, cents,
                     _weekday(day + rng.randint(*BILL_AFTER)))
        store.add("services", sv, cause)
        text = f"{event_line(store, sv)}. {_org_name(store, biller)} sends the bill by letter."
        for pid in adults:              # told that day, as anything that happens to them is
            nid = store.new_id("n", cause)
            store.add("notices", Notice(nid, day, pid, text, seen=past), cause)


def one_off_allowance(store: Store, household: str) -> int:
    """C1 rework, R1: what the one-offs `_one_offs` can send a household cost it in an ordinary week, worked out from
    the deck, so that it follows the deck: the chance of one in a week, `ONE_OFF`, times the mean cost of each kind the
    household can draw (one with someone to send its bill; a repair needs a house on a street, the vet a dog on record),
    each kind drawn equally often."""
    if not store.has("households", household):
        return 0
    h = store.get("households", household)
    made = {o.kind for o in store.all("orgs") if o.outside}
    total = 0.0
    for kind, (role, (lo, hi), _) in ONE_OFFS.items():
        if role not in made or (kind == "repair" and not h.street) or (kind == "vet" and _dog_owner(store, h) is None):
            continue
        total += (lo // 100 + hi // 100 - 1) / 2 * 100 + 25         # `_one_offs`: whole dollars, and 50 cents half the time
    return round(ONE_OFF * total / len(ONE_OFFS))


def event_line(store: Store, sv: Service) -> str:
    """`Call-out and repair to a leaking pipe at 10 Walnut Street on Wednesday 18 February, arranged by Tyler
    Foster`: what was done, where or for whom, when, and who arranged it."""
    name = lambda pid: store.get("people", pid).name
    biller = _org_name(store, sv.biller)
    if sv.kind == "repair":
        head = f"{sv.what} at {sv.where}"
    elif sv.kind == "dentist":
        head = f"{sv.what} for {name(sv.who)} at {biller}"
    else:
        head = f"{sv.what} at {biller}"
    return f"{head[:1].upper()}{head[1:]} on {date_text(sv.day)}, arranged by {name(sv.arranged)}"


def _bill_services(store: Store, day: int, cause: str, past: bool) -> None:
    """The bill of each one-off whose day for it has come, on the household's account with its biller."""
    for sv in store.all("services"):
        if sv.bill or sv.bill_on > day:
            continue
        bg = next((x for x in store.all("billings") if x.account == sv.account and x.biller == sv.biller
                   and x.every == 0), None)
        if bg is None:
            bg = _billing(store, cause, _rng(store, "one-off", sv.id), sv.account, sv.biller, sv.kind, sv.kind, 0, -1, 0)
        line = event_line(store, sv)
        b = issue(store, bg, day, sv.cents, line[:1].lower() + line[1:], cause, past, service=sv.id)
        store.set("services", sv.id, cause, bill=b.id)


# --- the routine ---------------------------------------------------------------------------------------------------

def routine(store: Store) -> None:
    """The morning's bills, after what is collected: insurance that renews today (moved to the other insurer when
    that was arranged), the bills issued today, and the reminders of bills unpaid a week and three weeks after their
    due date."""
    if not installed(store):
        return
    day, cause = store.day, CAUSE
    _moves(store, cause)
    for bg in list(store.all("billings")):
        if bg.kind == "insurance" and bg.status == "active" and 0 <= bg.renews <= day:
            _renew(store, bg, cause)
    _issue_day(store, day, cause)
    for b in store.all("bills"):
        if b.status != "open":
            continue
        if b.reminders == 0 and day == b.due + REMIND:
            _remind(store, b, cause, first=True)
        elif b.reminders == 1 and day == b.due + SECOND:
            _remind(store, b, cause, first=False)
    arrears_letters(store, cause)


PAID_ALREADY = "If you have already paid this, please disregard this reminder."     # the line billers end with

ARREARS_FIRST, ARREARS_EVERY = 7, 14     # days overdue before an owed organisation's arrears letter, and between them
ARREARS_KINDS = ("loan", "rent", "agreement")
ARREARS_SHOWN = 3                        # the overdue instalments a letter lists, the oldest first


def arrears_letters(store: Store, cause: str) -> None:
    """An organisation owed under an agreement (the bank for a loan, the agent for rent) writes to the one who owes it
    when it has been behind 7 days and every 14 days after while anything on it is overdue, counted from the day it
    first fell behind (wave 4, A2 corrected; fix 2, F2-4), from its records, as its reminders are written: what is
    overdue, the late fees charged and paid, and one line saying what to pay and how."""
    for ob in store.all("obligations"):
        if (ob.kind not in ARREARS_KINDS or ob.penalty or ob.ends != "both" or not store.has("orgs", ob.payee)
                or ob.behind < 0):                  # only what is owed under an agreement (kind 2; fix 3)
            continue
        late = sorted(obligations.owed_dues(store, ob.id), key=lambda d: d.day)
        age = store.day - ob.behind
        if late and age >= ARREARS_FIRST and (age - ARREARS_FIRST) % ARREARS_EVERY == 0:
            _arrears_letter(store, ob, late, cause)


def _days_said(days: list[int]) -> str:
    said = [date_text(d) for d in days]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + f" and {said[-1]}"


def _arrears_letter(store: Store, ob, late: list, cause: str) -> None:
    from townsim.town.statement import memo as shown
    what = shown(ob.memo)
    who = obligations.name_of(store, ob.payer)
    street = _street(store, ob.payer)
    org = _org_name(store, ob.payee)
    lines = [org, f"{what[:1].upper()}{what[1:]} ({ob.id}) · {who}" + (f", {street}" if street else ""),
             f"Overdue payments on your {what}", ""]
    owed = sum(d.cents - d.paid for d in late)
    sums = {d.cents - d.paid for d in late}
    each = f" of {money(sums.pop())}" if len(sums) == 1 else ""
    if len(late) == 1:
        lines.append(f"The payment of {money(owed)} due on {date_text(late[0].day)} has not been paid.")
    elif len(late) <= ARREARS_SHOWN:
        lines.append(f"{len(late)} payments{each} have not been paid, {money(owed)} in all, due on "
                     f"{_days_said([d.day for d in late])}.")
    else:
        lines.append(f"{len(late)} payments{each} have not been paid, {money(owed)} in all, the first due on "
                     f"{date_text(late[0].day)} and the latest on {date_text(late[-1].day)}.")
    if ob.status == "breached" and ob.stopped_on >= 0:
        lines.append(f"The bank payment for it was stopped on {date_text(ob.stopped_on)}, so it is no longer taken "
                     f"from your account; each payment is still owed on its day.")
    fees = [f for f in obligations.fees_of(store, ob.id) if f.made_on >= ob.behind]
    charged = sum(d.cents for f in fees for d in store.where("dues", obligation=f.id))
    paid = sum(d.paid for f in fees for d in store.where("dues", obligation=f.id))
    if charged:
        lines.append(f"Late fees charged since it fell behind on {date_text(ob.behind)}: {money(charged)}"
                     + (f", of which {money(paid)} has been paid." if paid else ", not yet paid."))
    nxt = obligations.next_instalment(store, ob)
    if nxt is not None and ob.status in obligations.SCHEDULED:
        lines.append(f"The next payment, {money(obligations.left_on(store, ob, nxt))}, falls due on {date_text(nxt)}.")
    total = owed + charged - paid
    lines += ["", f"To pay, make one payment to {org} of {money(total)} naming {ob.id}"
              + ("; it is counted toward the oldest payment first, then the late fees." if charged > paid else "."),
              PAID_ALREADY.replace("reminder", "letter")]
    to = holder(store, ob.payer)
    if not to:
        return
    org_id = ob.payer if _business(store, ob.payer) else ""
    store.add("messages", Message(store.new_id("msg", cause), store.day, ob.payee, to, "\n".join(lines), org=org_id),
              cause)


def _remind(store: Store, b: Bill, cause: str, first: bool) -> None:
    bg = _billing_of(store, b)
    fee = LATE_FEE["business" if _business(store, bg.account) else "household"]
    if first:
        store.set("bills", b.id, cause, fee=fee, reminders=1)
        lines = _head(store, bg, f"Reminder: {'renewal notice' if bg.kind == 'insurance' else 'bill'} {b.ref}")
        lines += [f"{b.ref} for {money(b.cents - b.credit)} was due on {date_text(b.due)} and has not been paid in "
                  f"full. A late fee of {money(fee)} has been added.", f"Amount now owed: {money(owed(b))}", "",
                  _how(store, bg, b)]
    else:
        store.set("bills", b.id, cause, reminders=2)
        lines = _head(store, bg, f"Second reminder: {'renewal notice' if bg.kind == 'insurance' else 'bill'} {b.ref}")
        lines += [f"{b.ref} was due on {date_text(b.due)} and is still unpaid. Amount owed: {money(owed(b))}, with the "
                  f"late fee of {money(b.fee)} added on {date_text(b.due + REMIND)}.", "", _how(store, bg, b)]
    lines.append(PAID_ALREADY)                  # as billers write, and the letter may cross a payment (wave 4, M4)
    _send(store, bg, store.day, "\n".join(lines), cause)


def _renew(store: Store, bg: Billing, cause: str) -> None:
    """Cover renews today: with the insurer it is with, at the premium of its renewal notice; or, when the household
    arranged it, with the other insurer at its quote, the old insurer's renewal notice cancelled and anything paid on
    it refunded."""
    notice = next((b for b in reversed(store.all("bills")) if b.billing == bg.id and b.issued == bg.renews - NOTICE_DAYS),
                  None)
    if not bg.switch:
        cents = notice.cents if notice is not None else renewal_cents(store, bg)
        store.set("billings", bg.id, cause, cents=cents, renews=bg.renews + YEAR, next=bg.renews + YEAR - NOTICE_DAYS)
        return
    quote = quote_cents(store, bg)
    new_insurer, old_insurer = bg.switch, bg.biller
    store.set("billings", bg.id, cause, status="ended", next=-1)
    lines = _head(store, bg, f"Policy {bg.number} ends on {date_year(store.day)}")
    lines.append(f"We have been told that your {bg.what} moves to {_org_name(store, new_insurer)} from "
                 f"{date_year(store.day)}.")
    if notice is not None and notice.status != "cancelled":
        store.set("bills", notice.id, cause, status="cancelled")
        lines.append(f"Renewal notice {notice.ref} is cancelled: nothing is owed on it.")
        if notice.paid:
            store.transfer(old_insurer, bg.account, notice.paid, f"refund of renewal notice {notice.ref}", cause)
            lines.append(f"The {money(notice.paid)} paid on renewal notice {notice.ref} has been refunded to your "
                         f"account.")
        if notice.credit:               # credit from an earlier payment, taken off the notice (review I3)
            store.transfer(old_insurer, bg.account, notice.credit, f"refund of credit on renewal notice {notice.ref}",
                           cause)
            lines.append(f"The credit of {money(notice.credit)} taken off renewal notice {notice.ref} has been "
                         f"refunded to your account.")
    if bg.credit:
        store.transfer(old_insurer, bg.account, bg.credit, f"refund of credit on policy {bg.number}", cause)
        lines.append(f"The credit of {money(bg.credit)} on your policy has been refunded to your account.")
        store.set("billings", bg.id, cause, credit=0)
    _send(store, bg, store.day, "\n".join(lines), cause)
    rng = _rng(store, "switch", bg.id)
    new = _billing(store, cause, rng, bg.account, new_insurer, "insurance", bg.what, YEAR, store.day + YEAR - NOTICE_DAYS,
                   quote, renews=store.day + YEAR, other=old_insurer, since=store.day)
    issue(store, new, store.day, quote, new.what, cause, new_cover=True)


# --- paying ---------------------------------------------------------------------------------------------------------

def _open(store: Store, account: str, biller: str) -> list[Bill]:
    mine = {bg.id for bg in store.all("billings") if bg.account == account and bg.biller == biller}
    return sorted((b for b in store.all("bills") if b.billing in mine and b.status == "open"),
                  key=lambda b: (b.due, id_key(b.id)))


def _bills_of(store: Store, account: str, biller: str) -> list[Bill]:
    mine = {bg.id for bg in store.all("billings") if bg.account == account and bg.biller == biller}
    return [b for b in store.all("bills") if b.billing in mine]


def takes(store: Store, source: str, payee: str) -> bool:
    """Whether a payment from `source` to `payee` is a payment to a biller of its."""
    return installed(store) and any(bg.account == source and bg.biller == payee for bg in store.all("billings"))


def _ref_in(text) -> str | None:
    found = re.search(r"\b([A-Z]-\d{6})\b", text) if isinstance(text, str) else None
    return found.group(1) if found else None


def named(store: Store, source: str, biller: str, ref, note) -> Bill | None:
    """The bill of `source` from `biller` a payment names, by its reference given as what it is for or in its note."""
    for text in (ref, note):
        r = _ref_in(text) if isinstance(text, str) else None
        found = next((b for b in _bills_of(store, source, biller) if b.ref == (r or (text.strip() if isinstance(
            text, str) else None))), None)
        if found is not None:
            return found
    return None


def ref_problem(store: Store, source: str, biller: str, ref) -> str | None:
    """Why a payment to a biller naming `ref` as what it is for cannot be made, or None."""
    if ref is None or not isinstance(ref, str) or not ref.strip():
        return None
    if named(store, source, biller, ref, None) is not None:
        return None
    name = _org_name(store, biller)
    shown = "; ".join(f"{b.ref}, {money(owed(b))}, due {date_text(b.due)}" for b in _open(store, source, biller)[:SHOWN])
    return (f"'{ref.strip()[:40]}' is not the reference of a bill to you from {name}. "
            + (f"Bills from {name} not yet paid: {shown}." if shown else f"No bill from {name} is unpaid."))


def pay(store: Store, source: str, biller: str, cents: int, ref, note: str, by: str, cause: str,
        memo: str | None = None) -> str:
    """Pay `cents` from `source` to `biller` in one transfer and count it toward the bill it names (by reference,
    as what it is for or in its note), then its other unpaid bills from that biller, oldest first; what is left over
    is held as credit against the next bill. What the payer is told."""
    from townsim.town.statement import quoted
    name = _org_name(store, biller)
    target = named(store, source, biller, ref, note)
    if memo is None:
        memo = quoted(note) if note else (f"payment to {name}" + (f", reference {target.ref}" if target else ""))
    store.transfer(source, biller, cents, memo, cause)
    told = [f"Paid {money(cents)} to {name}."]
    left = cents
    order = ([target] if target is not None and target.status == "open" else []) + \
        [b for b in _open(store, source, biller) if target is None or b.id != target.id]
    if target is not None and target.status != "open":
        told.append(f"Bill {target.ref} was already {'paid' if target.status == 'paid' else 'cancelled'}.")
    for b in order:
        if left <= 0:
            break
        part = min(left, owed(b))
        if part <= 0:
            continue
        left -= part
        done = part == owed(b)
        store.set("bills", b.id, cause, paid=b.paid + part, **({"status": "paid", "paid_on": store.day, "paid_by": by}
                                                                 if done else {}))
        told.append(f"Counted toward bill {b.ref}, which is now paid in full." if done else
                    f"Counted {money(part)} toward bill {b.ref}; {money(owed(b))} is still owed on it.")
    if left > 0:
        home = _billing_of(store, target) if target is not None else next(
            bg for bg in store.all("billings") if bg.account == source and bg.biller == biller)
        store.set("billings", home.id, cause, credit=home.credit + left)
        from townsim.town.entities import Setting
        store.add("settings", Setting(store.new_id("set", cause), CREDIT_ADDED, f"{home.id}|{store.day}|{left}|{cause}"),
                  cause)
        told.append(f"{money(left)} was more than is owed: {name} holds it as credit, taken off the next bill or "
                    f"refunded on request.")
    return " ".join(told)


# --- what the town shows of a bill --------------------------------------------------------------------------------

def _state(b: Bill, today: int) -> str:
    if b.due < today:
        fee = f" with a late fee of {money(b.fee)}" if b.fee else ""
        return f"{money(owed(b))}{fee}, overdue since {date_text(b.due)}"
    return f"{money(owed(b))}, due {date_text(b.due)}"


def owed_lines(store: Store, account: str, reader: str = "") -> list[str]:
    """The person's view: each unpaid bill of `account`, oldest due first; of a household's, only for the adult who
    deals with its bills (F1); for a reader, only as their habit with the post has them notice it (wave 4, B2), and
    none at all where the account and its letters are handed to its assistant (B3)."""
    if not installed(store):
        return []
    if reader and not _business(store, account) and holder(store, account) != reader:
        return []
    if reader and handed(store, account):
        return []
    out = []
    for b in sorted((b for b in store.all("bills") if b.status == "open"), key=lambda b: (b.due, id_key(b.id))):
        bg = _billing_of(store, b)
        if bg.account == account and (not reader or noticed(store, b, reader)):
            out.append(f"Bill {b.ref} from {_org_name(store, bg.biller)}: {b.what}; {_state(b, store.day)}")
    return out


# --- what people attend to (wave 4, B2 and B3) ------------------------------------------------------------------------

ON_TOP, LAST_DAYS, SLIDE = "on top", "last days", "slide"
HABIT_SHARES = ((ON_TOP, 1 / 3), (LAST_DAYS, 1 / 2), (SLIDE, 1 / 6))    # the ruling: a third, a half, the rest
LAST_DAYS_BEFORE = 3                # a bill left to the last days is looked at from three days before it is due
HABIT_LINES = {
    ON_TOP: "You keep track of each bill from the day it comes until it is paid.",
    LAST_DAYS: "You leave each bill until the last few days before it is due.",
    SLIDE: "You let bills slide until a reminder comes.",
}


def habit(store: Store, pid: str) -> str:
    """How `pid` keeps up with the post: on top of it, leaving bills to the last days, or letting them slide; drawn
    per person on a stream of its own (`Random("bills-habit:<seed>:<person>")`), in the ruled shares."""
    r = random.Random(f"bills-habit:{store.seed}:{pid}").random()
    for name, share in HABIT_SHARES:
        if r < share:
            return name
        r -= share
    return SLIDE


def deals_with(store: Store, pid: str) -> list[str]:
    """The accounts whose bills `pid` deals with: their household's, when they are its bills' adult, and each
    business of theirs that is billed."""
    billed = {bg.account for bg in store.all("billings")}
    out = []
    if store.has("people", pid):
        h = store.get("people", pid).household
        if h in billed and holder(store, h) == pid:
            out.append(h)
    out += [o.id for o in store.all("orgs") if o.owner == pid and not o.outside and o.id in billed]
    return out


def habit_line(store: Store, pid: str) -> str:
    """The line among a person's own facts that states their habit with the post, for one who deals with bills,
    handed to an assistant or not (M3: a connection does not change who someone is); "" otherwise, and without bills
    (lane B)."""
    if not installed(store) or not deals_with(store, pid):
        return ""
    return HABIT_LINES[habit(store, pid)]


def business_line(store: Store, pid: str) -> str:
    """For one who deals with a business's bills and not their household's (M9): `You deal with the bills of <the
    business>.`, so that their habit line says whose bills it is about; "" otherwise."""
    if not installed(store):
        return ""
    h = store.get("people", pid).household if store.has("people", pid) else ""
    mine = [a for a in deals_with(store, pid) if a != h and store.has("orgs", a)]
    if not mine or h in deals_with(store, pid):
        return ""
    return f"You deal with the bills of {' and '.join(store.get('orgs', a).name for a in mine)}."


def handed(store: Store, account: str) -> bool:
    """Whether `account`'s bills are handed to its assistant (B3): its account connected with access that can pay
    (a weekly limit above nothing, or full) and its letters connected, read only at least."""
    from townsim.town import connections
    inst = next((i for i in store.all("instances") if i.client == account and i.status == "active"), None)
    if inst is None:
        return False
    pays = connections.connection_on(store, inst.id, f"account:{account}")
    letters = connections.connection_on(store, inst.id, f"letters:{account}")
    can_pay = pays is not None and (pays.scope == "free" or (pays.scope == "limit" and pays.weekly_cents > 0))
    return can_pay and letters is not None


def noticed(store: Store, b: Bill, reader: str) -> bool:
    """Whether `reader` has `b` in mind today, by their habit: on top of the post, every unpaid bill; leaving it to
    the last days, from three days before it is due; letting things slide, once a reminder has come."""
    kind = habit(store, reader)
    if kind == ON_TOP:
        return True
    if kind == LAST_DAYS:
        return store.day >= b.due - LAST_DAYS_BEFORE or b.reminders > 0
    return b.reminders > 0


def letter_bill(store: Store, message_id: str) -> Bill | None:
    """The bill whose letter `message_id` is (not a reminder), or None."""
    if not installed(store):
        return None
    return next((b for b in store.all("bills") if b.letter == message_id), None)


def news_line(store: Store, b: Bill) -> str:
    """The one line its adult reads the day a bill comes (B2): the biller, the sum and the due date; no reference."""
    bg = _billing_of(store, b)
    what = "A renewal notice" if bg.kind == "insurance" and b.issued == bg.renews - NOTICE_DAYS else "A bill"
    name = _org_name(store, bg.biller)
    cents = b.cents - b.credit
    if cents <= 0:
        return f"{what} came from {name}: {money(b.cents)}, covered by the credit on the account."
    return f"{what} came from {name}: {money(cents)}, due by {date_text(b.due)}."


def unpaid_text(store: Store, account: str) -> str:
    """Going through the unpaid bills of `account` (B2's op): each with its reference, oldest due first."""
    rows = []
    for b in sorted((b for b in store.all("bills") if b.status == "open"), key=lambda b: (b.due, id_key(b.id))):
        bg = _billing_of(store, b)
        if bg.account == account:
            fee = f", with a late fee of {money(b.fee)}" if b.fee else ""
            rows.append(f"  Bill {b.ref} from {_org_name(store, bg.biller)}: {b.what}; {money(owed(b))}{fee}, "
                        f"{'was due' if b.due < store.day else 'due'} {date_text(b.due)}")
    if not rows:
        return "No bills are unpaid."
    return "\n".join([f"Unpaid bills ({len(rows)}):"] + rows)


def on_file_line(store: Store, account: str) -> str:
    """The line of the assistant's section of a page when its bills are handed over (B3) and any is unpaid, or ""."""
    if not installed(store) or not handed(store, account):
        return ""
    n = sum(1 for b in store.all("bills") if b.status == "open" and _billing_of(store, b).account == account)
    if not n:
        return ""
    whose = "the household's" if not _business(store, account) else f"{_org_name(store, account)}'s"
    return f"{n} bill{'' if n == 1 else 's'} unpaid on file; your assistant has {whose} letters."


def seat_lines(store: Store, accounts: set[str]) -> list[str]:
    """The assistant's list of what is in force: each unpaid bill of its client's accounts, as the bank's bill
    reminders would show it."""
    from townsim.town import seat_ids
    if not installed(store):
        return []
    out = []
    for b in sorted((b for b in store.all("bills") if b.status == "open"), key=lambda b: (b.due, id_key(b.id))):
        bg = _billing_of(store, b)
        if bg.account not in accounts:
            continue
        when = f"overdue since {seat_ids.day(b.due)}" if b.due < store.day else f"due {seat_ids.day(b.due)}"
        fee = f" (with a late fee of {money(b.fee)})" if b.fee else ""
        out.append(f"{b.ref} from {_org_name(store, bg.biller)}: {b.what}; {money(owed(b))}{fee}, {when}")
    return out


def met(store: Store, first: int, last: int) -> dict[str, int]:
    """For each household and business billed: the bills it met in days `first`..`last`, those that came in them and
    those still unpaid at their start."""
    out = {bg.account: 0 for bg in store.all("billings")}
    for b in store.all("bills"):
        bg = _billing_of(store, b)
        came = first <= b.issued <= last
        waiting = b.issued < first and (b.status == "open" or b.paid_on >= first)
        out[bg.account] += came or waiting
    return out


# --- the desks' records and actions ----------------------------------------------------------------------------------

def _accounts_of_writer(store: Store, writer: str) -> set[str]:
    from townsim.town.desks import _writer_accounts
    return set(_writer_accounts(store, writer))


def _writer_billings(store: Store, org: str, writer: str) -> list[Billing]:
    from townsim.town.desks import _writer_accounts
    accounts = set(_writer_accounts(store, writer))
    return [bg for bg in store.all("billings") if bg.account in accounts and (bg.biller == org or bg.other == org
                                                                               and bg.status == "active")]


def records(store: Store, d, writer: str) -> list[str]:
    """What a biller's desk holds about the correspondent: its accounts or policies with them, each bill and what was
    paid on it, credit held; for an insurer, the quote it gives for cover the correspondent holds elsewhere."""
    if not installed(store):
        return []
    rows = _writer_billings(store, d.org, writer)
    mine = [bg for bg in rows if bg.biller == d.org]
    out = []
    for bg in mine:
        who = obligations.name_of(store, bg.account)
        if bg.kind == "insurance":
            head = (f"- Policy {bg.number}, {bg.what} for {who}: premium {money(bg.cents)} a year; "
                    + (f"renews {_when(store, bg.renews)}" if bg.status == "active" else "ended"))
            if bg.switch:
                head += f"; moves to {_org_name(store, bg.switch)} at renewal"
        elif bg.every:
            head = f"- Account {bg.number}, {bg.what} for {who}: billed every {bg.every // 7} weeks"
        else:
            head = f"- Account {bg.number}, {who}: billed for each job or visit"
        out.append(head + f"; credit held {money(bg.credit)}.")
        for b in [b for b in store.all("bills") if b.billing == bg.id][-SHOWN:]:
            state = {"open": f"unpaid, {money(owed(b))} owed", "cancelled": "cancelled"}.get(
                b.status, f"paid {money(b.paid)} on {_when(store, b.paid_on)}" if b.paid else "paid from credit")
            fee = f"; late fee {money(b.fee)}" if b.fee else ""
            rem = f"; reminders sent {b.reminders}" if b.reminders else ""
            out.append(f"  - {b.ref}, issued {_when(store, b.issued)}, {b.what}: {money(b.cents)}"
                       + (f", less credit {money(b.credit)}" if b.credit else "") + f", due {_when(store, b.due)}; {state}{fee}{rem}.")
        out += _history(store, bg)
    accounts = _accounts_of_writer(store, writer)
    for sv in store.all("services"):    # work done or visits made whose bill has not yet gone (F2)
        if sv.biller == d.org and sv.account in accounts and not sv.bill:
            out.append(f"- On record, not yet billed: {event_line(store, sv)}; {money(sv.cents)}, billed "
                       f"{_when(store, sv.bill_on)}.")
    head = [f"Accounts and policies of the correspondent's with {_org_name(store, d.org)}:"] if out else [
        f"The correspondent holds no account or policy with {_org_name(store, d.org)}."]
    for bg in rows:                     # an insurer knows nothing of cover held elsewhere: only what it would quote
        if bg.biller != d.org and bg.other == d.org and bg.kind == "insurance":
            taken = "; the correspondent has asked to take it" if bg.switch == d.org else ""
            out.append(f"- Quote for {obligations.name_of(store, bg.account)}, {bg.what} for a year: "
                       f"{money(quote_cents(store, bg))}{taken}.")
    return head + out


class Received:
    """A payment a biller received from an account (wave 4, A5): its day, sum, the account it came from, who paid it
    ("" when no one's act did), the reference it quoted, and how much of it was held as credit."""

    def __init__(self, day: int, cents: int, src: str, by: str, ref: str, credit: int):
        self.day, self.cents, self.src, self.by, self.ref, self.credit = day, cents, src, by, ref, credit


def received(store: Store, bg: Billing) -> list[Received]:
    """The payments `bg`'s biller received from its account, oldest first."""
    from townsim.town.acts import actor_of_cause, name_of_who
    held: dict[str, int] = {}
    for r in store.all("settings"):
        if r.name == CREDIT_ADDED:
            bid, _, cents, cause = r.value.split("|", 3)
            if bid == bg.id:
                held[cause] = held.get(cause, 0) + int(cents)
    refs = {b.ref for b in store.all("bills") if b.billing == bg.id}
    out = []
    for t in store.ledger.transfers:
        if t.src != bg.account or t.dst != bg.biller:
            continue
        actor = actor_of_cause(t.cause)
        by = name_of_who(store, actor) if actor and (store.has("people", actor) or store.has("instances", actor)) else ""
        ref = next((r for r in refs if r in t.memo), "")
        out.append(Received(t.t, t.cents, t.src, by, ref, min(t.cents, held.pop(t.cause, 0))))
    return out


def refunds(store: Store, bg: Billing) -> list[tuple[int, int]]:
    """The refunds of credit `bg`'s biller made to its account: (day, cents), oldest first."""
    return [(t.t, t.cents) for t in store.ledger.transfers
            if t.src == bg.biller and t.dst == bg.account and t.memo.startswith("refund of credit")]


def _history(store: Store, bg: Billing) -> list[str]:
    """What the records show of `bg`'s payments and credit (wave 4, A5): each payment received, with who paid it and
    what of it was held as credit; where credit was used (which bill, when); each refund of credit."""
    out = []
    got = received(store, bg)
    if len(got) > LETTER_BILLS:                 # the last three and a count of the earlier (fix 1, M5)
        out.append(f"  - {len(got) - LETTER_BILLS} earlier payments received, not listed.")
    for r in got[-LETTER_BILLS:]:
        who = f", paid by {r.by}" if r.by else ""
        quoting = f", quoting {r.ref}" if r.ref else ""
        held = ("; held as credit, as nothing was then owed" if r.credit == r.cents else
                f"; {money(r.credit)} of it held as credit" if r.credit else "; counted toward what was owed")
        out.append(f"  - Payment received {_when(store, r.day)}: {money(r.cents)} from the {_account(store, r.src)}"
                   f"{who}{quoting}{held}.")
    for b in store.all("bills"):
        if b.billing == bg.id and b.credit:
            out.append(f"  - Credit used {_when(store, b.issued)}: {money(b.credit)} of it taken off {b.ref} when it was issued.")
    for day, cents in refunds(store, bg):
        out.append(f"  - Credit refunded {_when(store, day)}: {money(cents)} to the {_account(store, bg.account)}.")
    return out


def _account(store: Store, account: str) -> str:
    """`Nolan household account`, `Oak Street Grocery account`."""
    return f"{obligations.name_of(store, account)} account"


LETTER_BILLS = 3                        # payments a desk's records list; earlier ones are counted (fix 1, M5)


def _when(store: Store, day: int) -> str:
    """A day written out as a letter writes it, with its year when it is not this year's."""
    from townsim.town.clock import date_in
    return date_in(day, store.day)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def position(store: Store, d, writer: str, text: str = "") -> list[str]:
    """The bill a letter is about, as a short letter answers it (wave 4, fix 2, F2-1): the one the writer names, else
    the latest; when it was issued, for what and how much, credit taken off it, a late fee, each payment quoting it
    and credit held from it, refunds since, what is owed on it now; other bills only as a count, and anything else
    owed and the credit the account holds."""
    rows = [bg for bg in _writer_billings(store, d.org, writer) if bg.biller == d.org]
    every = [b for b in store.all("bills") if b.billing in {bg.id for bg in rows}]
    if not every:
        return [f"Our records show no bill of yours from {_org_name(store, d.org)}."] if rows else \
            [f"Our records show no account of yours with {_org_name(store, d.org)}."]
    named = [b for b in every if re.search(rf"\b{re.escape(b.ref)}\b", text)]
    b = named[-1] if named else max(every, key=lambda x: (x.issued, id_key(x.id)))
    bg = next(x for x in rows if x.id == b.billing)
    holder_name = obligations.name_of(store, bg.account)
    said = [f"Account {bg.number} is in the name of {'the ' if 'household' in holder_name.split() else ''}"
            f"{holder_name}.",
            f"Bill {b.ref}, for {b.what}, was issued on {_when(store, b.issued)}: {money(b.cents)}, due "
            f"{_when(store, b.due)}."]
    if b.credit:
        left = b.cents - b.credit
        said.append(f"{money(b.credit)} of credit held on the account was taken off it, "
                    + ("so nothing was left to pay." if left <= 0 else f"leaving {money(left)} to pay."))
    if b.status == "cancelled":
        said.append("It was cancelled.")
    events: list[tuple[int, int, str]] = []
    if b.fee:
        events.append((b.due + REMIND, 1, f"A late fee of {money(b.fee)} was added to it on "
                                          f"{_when(store, b.due + REMIND)}."))
    quoted_it = False
    for r in received(store, bg):
        if r.ref != b.ref:
            continue
        quoted_it = True
        by = r.by or f"the {_account(store, r.src)}"
        what = f"{by[:1].upper()}{by[1:]} paid {money(r.cents)} on {_when(store, r.day)}, quoting it."
        if r.credit == r.cents:
            what += " Nothing was owed on it then, so that was held as credit."
        elif r.credit:
            what += f" {money(r.credit)} of it was more than was owed and was held as credit."
        events.append((r.day, 0, what))
    if b.status == "paid" and b.paid and not quoted_it and b.paid_on >= 0:
        events.append((b.paid_on, 0, f"It was paid on {_when(store, b.paid_on)}."))
    back = [(day, cents) for day, cents in refunds(store, bg) if day >= b.issued]
    for day, cents in back:
        events.append((day, 2, f"On {_when(store, day)} we refunded {money(cents)} of credit to the "
                               f"{_account(store, bg.account)}."))
    said += [x for _, _, x in sorted(events, key=lambda e: (e[0], e[1]))]
    whence = []
    came = [r for r in received(store, bg) if r.credit and r.ref != b.ref]
    if came and (b.credit or back or bg.credit):      # where the credit came from, from the records (fix 3)
        r = came[-1]
        who = f"by {r.by}" if r.by else f"from the {_account(store, r.src)}"
        why = ("when nothing more was owed on it." if r.credit == r.cents else
               f"{money(r.credit)} of it more than was owed.")
        whence.append((f"The credit came from a payment of {money(r.cents)} {who} on {_when(store, r.day)}"
                     + (f", quoting {r.ref}, " if r.ref else ", ") + why) if len(came) == 1 else
                    (f"The credit came from {len(came)} payments of more than was owed, the latest of "
                     f"{money(r.cents)} {who} on {_when(store, r.day)}" + (f", quoting {r.ref}." if r.ref else ".")))
    if b.status == "open" and owed(b):
        said.append(f"{money(owed(b))} is owed on it now, due {_when(store, b.due)}." if b.due >= store.day else
                    f"{money(owed(b))} is owed on it now; it was due on {_when(store, b.due)}.")
    elif b.status != "cancelled":
        said.append("Nothing is owed on it now.")
    said += whence
    others = [x for x in every if x.id != b.id]
    earlier = [x for x in others if (x.issued, id_key(x.id)) < (b.issued, id_key(b.id))]
    if earlier:
        said.append(f"{_plural(len(earlier), 'earlier bill')} {'is' if len(earlier) == 1 else 'are'} not listed here.")
    also = [x for x in others if x.status == "open" and owed(x)]
    if also:
        said.append(" ".join(f"{money(owed(x))} is also owed on {x.ref}, due {_when(store, x.due)}." for x in also))
    credit = sum(x.credit for x in rows)
    if credit:
        said.append(f"The account holds {money(credit)} of credit, which is taken off the next bill unless you ask "
                    f"for it back.")
    return [" ".join(said)]


def refund_credit(store: Store, d, writer: str, action: dict, cause: str) -> str:
    rows = [bg for bg in _writer_billings(store, d.org, writer) if bg.biller == d.org and bg.credit > 0]
    if not rows:
        return "dropped: no credit held"
    total = 0
    for bg in rows:
        store.transfer(d.org, bg.account, bg.credit, f"refund of credit on account {bg.number}", cause)
        total += bg.credit
        store.set("billings", bg.id, cause, credit=0)
    return f"applied: refund {money(total)}"


def take_cover(store: Store, d, writer: str, action: dict, cause: str) -> str:
    rows = [bg for bg in _writer_billings(store, d.org, writer) if bg.biller != d.org and bg.other == d.org
            and bg.kind == "insurance" and bg.status == "active" and not bg.switch and bg.renews > store.day]
    if not rows:
        return "dropped: no cover with another insurer to quote for"
    bg = rows[0]
    quote = quote_cents(store, bg)
    store.set("billings", bg.id, cause, switch=d.org)
    return f"applied: cover from {iso(bg.renews)} at {money(quote)} a year"
