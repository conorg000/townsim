"""What bank statements show before the opening morning (wave 4, B4b).

The books begin on day 0: every balance is a transfer from `statement.OPENING` that morning, and no transfer is dated
before it. A bank's statement does not begin there. For each account a statement is read from (each household's,
each savings account, and each business of the place that has one) the opening in use writes `PAST_WEEKS` weeks of
lines as records (`PastLines`), drawn from what the store holds at the opening:

- each instalment of an obligation in force (active or breached) that fell in those weeks, as `in_use.instalments`
  counts them back, on both of its sides, with the memo a collection writes (a week's card purchases as the bank
  shows them); a subscription's fees from the firm's own records of them (`pastfees`) in place of its fee agreement;
- each bill paid in those weeks (not one covered by credit), by whoever paid it, quoting its reference as a payment
  by hand does;
- the food bought, and each shop's takings and Monday deliveries, as the town shops today (`_bought`): each
  household's and each outside buyer's week by the one rule of demand, whole baskets at the shops it chooses (or
  out of town), each shop's standing order as its supplier fills it, on streams of their own (fix round 3, N6, N7);
- first of all, the balance brought forward on the first day, which is what the account held on the opening morning
  less everything after it, so that the lines add up to that balance. A household that would have been overdrawn
  at some point of them moved what it did not keep to its own savings, by hand (`_moves`); a savings account that could
  not have held its lines had a higher opening balance, set at lane B's install (`raise_savings`), as a main account
  that could not carry its first fortnight did (`raise_main`, fix round 3, N1), before the lines are sized.

Nothing `write` does moves money or changes a balance; a statement merges these lines in before the ledger's
(`statement.statement`)."""

from __future__ import annotations

import random

from townsim.town import clock
from townsim.town.entities import PastLines
from townsim.town.statement import OPENING, PAST_WEEKS, quoted
from townsim.town.store import Store

FOOD = "food"

# the order of a day's lines, as a day's transfers fall: collections, then deliveries, then shopping, then payments
_COLLECT, _DELIVER, _SHOP, _PAID = range(4)


def accounts(store: Store) -> list[str]:
    """The accounts statements are read from: each household's, its savings if it has them, each business's of the
    place with an account."""
    from townsim.town.acts import has_savings, savings_of
    out = []
    for h in store.all("households"):
        out.append(h.id)
        if has_savings(store, h.id):
            out.append(savings_of(h.id))
    out += [o.id for o in store.all("orgs") if not o.outside and store.ledger.has(o.id)]
    return out


def _opening(store: Store) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in store.ledger.transfers:
        if t.src == OPENING and t.t == 0:
            out[t.dst] = out.get(t.dst, 0) + t.cents
    return out


class _Lines:
    def __init__(self, keep: set[str]) -> None:
        self.keep = keep
        self.rows: dict[str, list[tuple]] = {a: [] for a in keep}
        self.n = 0

    def move(self, day: int, rank: int, payer: str, payee: str, cents: int, memo: str, by: str = "") -> None:
        if cents <= 0:
            return
        self.n += 1
        if payer in self.keep:
            self.rows[payer].append((day, rank, self.n, payee, -cents, memo, by))
        if payee in self.keep:
            self.rows[payee].append((day, rank, self.n, payer, cents, memo, by))


def _obligations(store: Store, out: _Lines, first: int) -> None:
    from townsim.town.clock import date_text
    from townsim.town.in_use import instalments
    from townsim.town.obligations import CARD, SCHEDULED, card_memo, due_cents
    for ob in store.all("obligations"):
        if ob.status not in SCHEDULED or ob.kind == "fee" or not ({ob.payer, ob.payee} & out.keep):
            continue
        by = ob.made_by if store.has("instances", ob.made_by or "") else ""
        for d in instalments(ob, first, -1):
            memo = card_memo(d) if ob.payee == CARD else f"{ob.memo}, due {date_text(d)}"
            out.move(d, _COLLECT, ob.payer, ob.payee, due_cents(store, ob, d, max(d, ob.first)), memo, by)


def _fees(store: Store, out: _Lines, first: int) -> None:
    from townsim.town.clock import date_text
    for f in store.all("pastfees"):
        if not first <= f.day < 0 or not store.has("subscriptions", f.subscription):
            continue
        sub = store.get("subscriptions", f.subscription)
        firm = store.get("products", sub.product).org
        memo = store.get("obligations", sub.fee_ob).memo if store.has("obligations", sub.fee_ob) else "subscription"
        out.move(f.day, _COLLECT, sub.client, firm, f.cents, f"{memo}, due {date_text(f.day)}")


def _bills(store: Store, out: _Lines, first: int) -> None:
    for b in sorted(store.all("bills"), key=lambda b: (b.paid_on, b.ref)):
        if not first <= b.paid_on < 0 or b.paid_by in ("", "credit") or b.paid <= 0:
            continue
        bg = store.get("billings", b.billing)
        out.move(b.paid_on, _PAID, bg.account, bg.biller, b.paid, quoted(b.ref), b.paid_by)


def _baskets(n: int) -> str:
    return f"{n} basket{'' if n == 1 else 's'} of {FOOD}"


def _food_shops(store: Store) -> list:
    return [f for f in store.all("firms") if f.need == FOOD and f.price > 0 and store.ledger.has(f.org)]


def _usual(store: Store, b, shops: list):
    """(shop, baskets, cents) of a buyer's usual week of food: at the shop it last bought from, or one drawn on its own
    stream; the baskets it wants in a week (`econ.demand`), as many of them as cost no more than it will pay there
    (its willingness to pay against the shop's price, over the spread of occasions), within its food budget; and what
    they cost, to the cent (C1, fix round 2: what the household is seen to spend, not a share of its budget)."""
    import math
    from statistics import NormalDist
    from townsim.econ.demand import DemandRule, Household
    from townsim.town.firms import NEED, NEEDS
    rng = random.Random(f"past-lines:shop:{store.seed}:{b.id}")
    shop = next((f for f in shops if f.org == b.last_bought), None) or rng.choice(shops)
    spec = NEEDS[NEED]
    wants = Household(b.account, b.size, {}, {}, 0).expected_wants(spec)
    cap = b.wtp * spec.ref_price * (1 + DemandRule().quality_wtp * (shop.quality - 0.5))
    sd = spec.wtp_occasion_sd
    buys = 1 - NormalDist().cdf((math.log(shop.price / cap) + sd * sd / 2) / sd) if cap > 0 else 0.0
    cents = min(b.budget, round(wants * buys * shop.price))
    return shop, round(cents / shop.price), cents


def usual_food(store: Store, household: str) -> int:
    """What a household's usual week of food in the place's shops costs (C1 rework, R1); 0 with no shop or buyer."""
    shops = _food_shops(store)
    b = next((x for x in store.all("buyers") if x.account == household), None)
    if not shops or b is None:
        return 0
    return _usual(store, b, shops)[2]


class _Purse:
    """What `econ.demand.shop` pays from in `_bought`: no buyer short of money, each sale noted."""

    def __init__(self) -> None:
        self.sales: list[tuple[str, str, int]] = []

    def balance(self, econ_id: str) -> int:
        return 10**15

    def transfer(self, src: str, dst: str, cents: int, memo: str, cause: str) -> None:
        self.sales.append((src, dst, cents))


SETTLE = 4                           # weeks the shops trade before the eight, so their shelves are as on any week
SHORT = "the supplier had no more to send this week"
FILLED = (0.92, 1.08)                # a week's delivery around what the supplier sends on average


def _bought(store: Store, shops: list, first: int) -> tuple[list, list]:
    """What the shops of the place sold and had delivered in the weeks before the opening, by the rules the town trades
    by today (fix round 3, N6 and N7), on streams of their own: (day, payer account, payee, cents, baskets) a line a
    day for each payer and payee, as a day's shopping is paid; and (day, shop, supplier, baskets delivered, ordered)
    for each Monday's delivery.

    Each buyer of the place (a household's first) and each beyond it shops on its shopping day, its week's wants by the
    one rule (`firms.shop_today`, `econ.demand.shop`) at today's shops, prices and standing, its habit carried from
    week to week from the shop it last bought at. Each shop serves as it does today (`econ.firm.Firm`): its standing
    order delivered each Monday as far as its supplier fills it (`econ.suppliers.Supplier.fill`), as much as its staff
    can serve in a week, its stock perishing on Sundays. Run from `SETTLE` weeks earlier, so that the first of the
    weeks finds stock on the shelves."""
    from townsim.econ.demand import NEEDS, DemandRule, Household, Offering, season_factor, shop
    from townsim.econ.firm import WeekCounters
    from townsim.town import firms
    spec = NEEDS[firms.NEED]
    offerings = [Offering(f.org, f.need, f.price, f.quality, f.visibility) for f in shops]
    tills, orders = {}, {}
    for f in shops:
        tills[f.org] = firms._firm(store, f)
        tills[f.org].cohorts, tills[f.org].week = [], WeekCounters()
        supplier = f.order_supplier or f.last_supplier
        if store.has("suppliers", supplier):
            orders[f.org] = (f, store.get("suppliers", supplier), f.order_units or f.last_units)
    seen: set[str] = set()
    buyers = []
    for b in sorted(store.all("buyers"), key=lambda b: (b.account, b.id)):
        if b.account == firms.OUTSIDE_BUYERS or (b.account not in seen and store.has("households", b.account)):
            seen.add(b.account)
            buyers.append(b)
    habit = {b.id: b.last_bought for b in buyers}
    sold: dict[tuple[int, str, str], list[int]] = {}
    delivered = []
    for d in range(first - 7 * SETTLE, 0):
        week = clock.week(d)
        if clock.dow(d) == 0:
            for org, (f, sp, units) in orders.items():
                rng = random.Random(f"past-lines:fill:{store.seed}:{week}:{f.id}")
                got = min(units, round(units * firms._supplier(sp).expected_fill() * rng.uniform(*FILLED)))
                tills[org].receive(week, got, 0)
                if d >= first and got > 0:
                    delivered.append((d, org, sp.org, got, units))
        today = [b for b in buyers if b.shop_day == clock.dow(d)]
        accounts = {}
        households = []
        for b in today:
            hid = firms._econ_id(b)
            accounts[hid] = b.account
            households.append(Household(hid, b.size, {firms.NEED: b.wtp}, {firms.NEED: b.budget}, 0,
                                        {firms.NEED: habit[b.id]} if habit[b.id] else {}))
        season = season_factor(spec, clock.season_week(d)) / season_factor(spec, week)
        purse = _Purse()
        if households:
            shop(purse, households, offerings, tills, spec, DemandRule(), week, season, f"past-lines:{store.seed}",
                 firms.SHOPPING)
        for b, hh in zip(today, households):
            habit[b.id] = hh.last_bought.get(firms.NEED, habit[b.id])
        for src, dst, cents in purse.sales if d >= first else ():
            got = sold.setdefault((d, accounts[src], dst), [0, 0])
            got[0] += cents
            got[1] += 1
        if clock.dow(d) == 6:
            for till in tills.values():
                till.perish(week)
                till.week = WeekCounters()
    return [(d, payer, payee, c, n) for (d, payer, payee), (c, n) in sorted(sold.items())], delivered


def _shops(store: Store, out: _Lines, first: int) -> None:
    from townsim.town import firms
    shops = _food_shops(store)
    if not shops:
        return
    sales, delivered = _bought(store, shops, first)
    for d, payer, payee, cents, units in sales:
        memo = _baskets(units) + (" out of town" if payee == firms.OUT_OF_TOWN else "")
        out.move(d, _SHOP, payer, payee, cents, memo)
    for d, org, supplier, got, units in delivered:
        f = next(x for x in shops if x.org == org)
        sid = f.order_supplier or f.last_supplier
        cents = f.order_cents if f.order_units else firms.unit_price(store, f.id, sid)
        name = store.get("orgs", supplier).name if store.has("orgs", supplier) else supplier
        memo = f"{got} basket{'' if got == 1 else 's'} from {name}" + (f", of {units} ordered: {SHORT}" if got < units
                                                                        else "")
        out.move(d, _DELIVER, org, supplier, got * cents, memo)


MOVE_ROUND = 10000                   # what someone moves to their savings by hand: whole hundreds of dollars
ONE_MOVE = 150000                    # up to $1,500 in one move; more in two


def _low(rows: list[tuple], held: int) -> int:
    """The lowest an account whose lines are `rows` and that holds `held` at the end of them held on any day of them,
    its balance brought forward included."""
    low = run = held - sum(r[4] for r in rows)
    for r in sorted(rows):
        run += r[4]
        low = min(low, run)
    return low


def _split(cents: int) -> list[int]:
    half = cents // 2 // MOVE_ROUND * MOVE_ROUND
    return [cents] if cents <= ONE_MOVE else [half, cents - half]


def _moves(store: Store, out: _Lines, opening: dict[str, int], first: int, cause: str) -> None:
    """C1 rework, R2: a household whose lines alone would have it overdrawn at some point of the weeks took in more
    over them than it holds now; what it did not keep it moved to its own savings by hand, the day its main wage came,
    in whole hundreds of dollars: in one move in the last week, or in two (the first in the fourth week) above
    `ONE_MOVE`, as little as keeps it from below $0. Its savings account is opened if it has none."""
    from townsim.town import desks
    from townsim.town.acts import savings_of
    from townsim.town.statement import MOVED
    for h in store.all("households"):
        rows = out.rows.get(h.id, [])
        held = opening.get(h.id, 0)
        if _low(rows, held) >= 0:
            continue
        savings = savings_of(h.id)
        wage = desks.wage_day(store, h.id)
        saver = next((o.made_by for o in store.where("obligations", payer=h.id)
                      if o.payee == savings and o.made_by), "")
        adults = [p for p in h.members if store.has("people", p) and store.get("people", p).age >= 18]
        by = saver if saver in adults else (adults[0] if adults else "")

        def moved(cents: int) -> list[tuple]:
            parts = _split(cents)
            weeks = [-1] if len(parts) == 1 else [-5, -1]
            return [(max(first, 7 * w + (wage - clock.dow(7 * w)) % 7), _PAID, out.n + 1 + k, savings, -part, MOVED, by)
                    for k, (w, part) in enumerate(zip(weeks, parts))]

        cents, short = 0, None
        for _ in range(20):                         # each round adds what it still lacks, so this ends in a few
            lack = -_low(rows + moved(cents), held)
            if lack <= 0 or (short is not None and lack >= short):
                break                               # done, or short after the last move, which no move mends
            short = lack
            cents += -(-lack // MOVE_ROUND) * MOVE_ROUND
        if not store.ledger.has(savings):
            store.open_account(savings, cause)
        out.keep.add(savings)
        out.rows.setdefault(savings, [])
        for day, rank, _, _, minus, memo, who in moved(cents):
            out.move(day, rank, h.id, savings, -minus, memo, who)


SAVED_WEEKS = (20, 150)              # a saver holds about this many weeks of its transfer (wave 4, C1, fix round 2)


def saved_weeks(store: Store, household: str) -> int:
    """How many weeks a household has put by into its savings: drawn within `SAVED_WEEKS` on its own stream; its
    transfer began that many weeks before its first instalment here (fix round 3, N5), and its savings hold at least
    that many weeks of it (`_raised`)."""
    return random.Random(f"savings-held:{store.seed}:{household}").randint(*SAVED_WEEKS)


FORTNIGHT = 14                       # the days a household's opening balance must carry it through (fix round 3, N1)
KEPT = (0.25, 1.0)                   # with at least this share of a week at its card level left at the lowest point


def fortnight_low(store: Store, household: str) -> int:
    """The lowest a household's main account comes to over the `FORTNIGHT` from today, as foreseen: what it pays and
    is paid on a schedule as the bank's forecast counts it (`statement.lowest`; a week of the card at its level), each
    bill already open falling due in it (on its day, or today if past it), and its usual week of food on its shopping
    day (`usual_food`)."""
    from townsim.town.obligations import upcoming
    day = store.day
    moves = [(max(u.day, day), int(u.out), -u.cents if u.out else u.cents)
             for u in upcoming(store, household, FORTNIGHT - 1) if u.out or u.day >= day]
    for b in store.all("bills"):
        if b.status == "open" and store.get("billings", b.billing).account == household and b.due < day + FORTNIGHT:
            moves.append((max(b.due, day), 1, -max(0, b.cents + b.fee - b.credit - b.paid)))
    food = usual_food(store, household)
    shop_day = next((b.shop_day for b in store.all("buyers") if b.account == household), None)
    moves += [(d, 1, -food) for d in range(day, day + FORTNIGHT) if food and clock.dow(d) == shop_day]
    balance = low = store.balance(household)
    for _, _, cents in sorted(moves, key=lambda m: m[:2]):
        balance += cents
        low = min(low, balance)
    return low


def raise_main(store: Store, cause: str) -> None:
    """Fix round 3, N1: with lane B, on day 0, no household opens into weeks it cannot meet: where its lowest point over
    the coming `FORTNIGHT` (`fortnight_low`) is under a share of a week at its card level drawn within `KEPT` on its own
    stream, its main opening balance is raised to that, in whole tens of dollars, as opening balances are set. Done
    before the weeks before the opening are sized, so that they add up to the balance raised."""
    from townsim.town import desks
    for h in store.all("households"):
        ob = desks.everyday(store, h.id)
        if ob is None:
            continue
        keep = round(ob.cents * random.Random(f"opening-kept:{store.seed}:{h.id}").uniform(*KEPT))
        lack = keep - fortnight_low(store, h.id)
        if lack > 0:
            store.transfer(OPENING, h.id, -(-lack // 1000) * 1000, "opening balance", cause)


def _raised(store: Store, account: str, rows: list[tuple], held: int, cause: str) -> None:
    """C1 rework, R2: a household that saves holds savings: where its savings hold less than its weekly transfer times
    a number of weeks within `SAVED_WEEKS` drawn on its own stream, they are raised to that; and a savings account that
    could not have held its lines (that would have been below zero at some point of the weeks) has more still, by
    whole hundreds of dollars until it never was. Raised as opening balances are set."""
    from townsim.town import desks
    from townsim.town.acts import savings_of
    from townsim.town.obligations import SCHEDULED
    household = account.removeprefix(savings_of(""))
    weekly = sum(o.cents for o in store.where("obligations", payer=household) if o.payee == account
                 and o.memo == desks.SAVINGS_MEMO and o.status in SCHEDULED)
    weeks = saved_weeks(store, household)
    more = max(0, -(-(weekly * weeks - held) // MOVE_ROUND) * MOVE_ROUND)
    low = _low(rows, held + more)
    if low < 0:
        more += -(low // MOVE_ROUND) * MOVE_ROUND
    if more:
        store.transfer(OPENING, account, more, "opening balance", cause)


def _all(store: Store, cause: str) -> tuple[_Lines, dict[str, int]]:
    first = -7 * PAST_WEEKS
    out = _Lines(set(accounts(store)))
    _obligations(store, out, first)
    _fees(store, out, first)
    _bills(store, out, first)
    _shops(store, out, first)
    opening = _opening(store)
    _moves(store, out, opening, first, cause)
    return out, opening


def raise_savings(store: Store, cause: str) -> None:
    """With lane B, at its install once each household's savings transfer is set (`desks.put_by`): each savings account
    of a household that saves and holds too little, or that could not have held its weeks before the opening, has its
    opening balance raised (`_raised`). The opening's subscriptions, written later, only take from a household over
    those weeks, so that what it moves to savings then is no more than this counts, and the opening moves no money."""
    from townsim.town.acts import is_savings
    out, opening = _all(store, cause)
    for account in accounts(store):
        if is_savings(account):
            _raised(store, account, sorted(out.rows[account]), opening.get(account, 0), cause)


def write(store: Store, cause: str) -> None:
    """Write each account's lines of the `PAST_WEEKS` weeks before the opening morning (see the module's notes)."""
    out, opening = _all(store, cause)
    for account in accounts(store):
        rows = sorted(out.rows[account])
        brought = opening.get(account, 0) - sum(r[4] for r in rows)
        lines = [[-7 * PAST_WEEKS, OPENING, brought, "opening balance", ""]] + [[d, other, c, memo, by]
                                                                              for d, _, _, other, c, memo, by in rows]
        store.add("pastlines", PastLines(account, lines), cause)
