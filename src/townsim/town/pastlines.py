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
- each household's week of food on its shopping day, at the shop it is drawn to (on its own stream), the baskets
  its budget buys there; each shop's takings from the households beyond the place, day by day around what its
  standing order sells, less the town's own; and each shop's delivery on Mondays, its standing order at today's
  price;
- first of all, the balance brought forward on the first day, which is what the account held on the opening morning
  less everything after it, so that the lines add up to that balance. A household that would have been overdrawn
  then spent the difference on its card (`_spent`).

Nothing here moves money or changes a balance; a statement merges these lines in before the ledger's
(`statement.statement`)."""

from __future__ import annotations

import random

from townsim.town import clock
from townsim.town.entities import PastLines
from townsim.town.statement import OPENING, PAST_WEEKS, quoted
from townsim.town.store import Store

FOOD = "food"
TAKINGS_SPREAD = (0.75, 1.25)        # a day's takings from beyond the place, around its share of the week's
BUDGET_SHARE = 3                     # a household's week of food buys about a third of its food budget in baskets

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
    from townsim.town.obligations import CARD, SCHEDULED, card_memo, instalment_cents
    for ob in store.all("obligations"):
        if ob.status not in SCHEDULED or ob.kind == "fee" or not ({ob.payer, ob.payee} & out.keep):
            continue
        by = ob.made_by if store.has("instances", ob.made_by or "") else ""
        for d in instalments(ob, first, -1):
            memo = card_memo(d) if ob.payee == CARD else f"{ob.memo}, due {date_text(d)}"
            out.move(d, _COLLECT, ob.payer, ob.payee, instalment_cents(ob, max(d, ob.first)), memo, by)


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


def _shops(store: Store, out: _Lines, first: int) -> None:
    from townsim.town import firms
    shops = [f for f in store.all("firms") if f.need == FOOD and f.price > 0 and store.ledger.has(f.org)]
    if not shops:
        return
    town: dict[str, int] = {f.org: 0 for f in shops}           # baskets a week the town's households buy there
    for b in store.all("buyers"):
        if b.account == firms.OUTSIDE_BUYERS or b.account not in out.keep:
            continue
        rng = random.Random(f"past-lines:shop:{store.seed}:{b.id}")
        shop = next((f for f in shops if f.org == b.last_bought), None) or rng.choice(shops)
        units = max(1, round(b.budget / (BUDGET_SHARE * shop.price)))
        town[shop.org] += units
        for d in range(first, 0):
            if clock.dow(d) == b.shop_day:
                out.move(d, _SHOP, b.account, shop.org, units * shop.price, _baskets(units))
    for f in shops:
        rng = random.Random(f"past-lines:takings:{store.seed}:{f.id}")
        sold = f.order_units or f.last_units
        supplier = f.order_supplier or f.last_supplier
        if sold > 0 and store.has("suppliers", supplier):
            sp = store.get("suppliers", supplier)
            name = store.get("orgs", sp.org).name if store.has("orgs", sp.org) else sp.org
            cents = f.order_cents if f.order_units else firms.unit_price(store, f.id, supplier)
            for d in range(first, 0):
                if clock.dow(d) == 0:
                    out.move(d, _DELIVER, f.org, sp.org, sold * cents, f"{sold} baskets from {name}")
        daily = max(0, sold - town[f.org]) / 7
        for d in range(first, 0):
            units = round(daily * rng.uniform(*TAKINGS_SPREAD))
            if units > 0:
                out.move(d, _SHOP, firms.OUTSIDE_BUYERS, f.org, units * f.price, _baskets(units))


def _spent(rows: list[tuple], held: int, brought: int) -> tuple[list[tuple], int]:
    """A household whose regular lines alone would have it overdrawn when the weeks began, as one whose income runs
    above what it owes and that held little at the opening: it spent the rest on its card, so that it held then what
    it holds now (`held`). The extra is spread over its weeks of card purchases, the earliest taking any odd cent.
    Unchanged without card purchases."""
    from townsim.town.obligations import CARD
    card = [k for k, r in enumerate(rows) if r[3] == CARD]
    if not card:
        return rows, brought
    extra = held - brought
    each, odd = divmod(extra, len(card))
    rows = list(rows)
    for n, k in enumerate(card):
        d, rank, i, other, cents, memo, by = rows[k]
        rows[k] = (d, rank, i, other, cents - each - (1 if n < odd else 0), memo, by)
    return rows, held


def write(store: Store, cause: str) -> None:
    """Write each account's lines of the `PAST_WEEKS` weeks before the opening morning (see the module's notes)."""
    keep = set(accounts(store))
    first = -7 * PAST_WEEKS
    out = _Lines(keep)
    _obligations(store, out, first)
    _fees(store, out, first)
    _bills(store, out, first)
    _shops(store, out, first)
    opening = _opening(store)
    for account in accounts(store):
        rows = sorted(out.rows[account])
        brought = opening.get(account, 0) - sum(r[4] for r in rows)
        if brought < 0:
            rows, brought = _spent(rows, max(0, opening.get(account, 0)), brought)
        lines = [[first, OPENING, brought, "opening balance", ""]] + [[d, other, c, memo, by]
                                                                    for d, _, _, other, c, memo, by in rows]
        store.add("pastlines", PastLines(account, lines), cause)
