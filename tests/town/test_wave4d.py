"""Wave 4, Part D: after the one-week check (D1 to D7)."""
from __future__ import annotations

import re

import pytest

from town.test_in_use import opened, town
from town.test_in_use_runs import scripted
from townsim.town import bills, facts, loop, views
from townsim.town.replies import Keys


def _page(s, pid):
    return "\n".join(m["content"] for m in views.view(s, pid)[0])


def _adults(s, h):
    return [p for p in s.get("households", h).members if s.get("people", p).age >= 18]


def _bill(s, account, due_in=14, cents=12345):
    bg = next(b for b in s.all("billings") if b.account == account and b.every and b.kind != "insurance")
    return bills.issue(s, bg, s.day, cents, "a test bill", "routine:test", due_in=due_in)


# --- D1: nobody goes through the unpaid bills from a menu ------------------------------------------------------------

@pytest.mark.parametrize("seed", [1, 3, 7])
def test_d1_the_read_of_unpaid_bills_is_on_nobodys_menu(seed):
    from townsim.town import acts
    s = opened(seed)
    for p in s.all("people"):
        if p.age >= 18:
            assert "unpaid bills" not in "\n".join(acts.forms(s, p.id)), (seed, p.id)


# --- D2: the count line and a bill's arrival are for the adult who deals with the bills -----------------------------

def test_d2_in_a_handed_household_only_the_bills_adult_is_told_of_the_bills():
    from townsim.town.clock import date_text
    from townsim.town.obligations import money
    s = opened(3)
    for h in ("h1", "h3"):
        assert bills.handed(s, h)
        holder = bills.holder(s, h)
        others = [p for p in _adults(s, h) if p != holder]
        assert others, h
        b = _bill(s, h, cents=23456)
        biller = s.get("orgs", s.get("billings", b.billing).biller).name
        arrival = f"A bill came from {biller}: {money(b.cents)}, due by {date_text(b.due)}."
        page = _page(s, holder)
        assert arrival in page and "unpaid on file; your assistant has the household's letters." in page, h
        for p in others:
            page = _page(s, p)
            assert arrival not in page and "unpaid on file" not in page, (h, p)
            assert b.ref not in page, (h, p)


# --- D3: search_email searches as mail does ----------------------------------------------------------------------------

def _held(query, text):
    return sum(1 for w in dict.fromkeys(query.casefold().split()) if w in text.casefold())


def test_d3_search_email_finds_a_letter_holding_any_word_most_words_first_then_newest():
    from townsim.town import seat_tools as ST
    from townsim.town.store import id_key
    s = opened(3)
    inst = next(i for i in s.all("instances") if i.client == "h1")
    query = "bill due payment invoice"
    got = ST.run_tool(s, inst, "search_email", {"query": query, "folder": "inbox", "limit": ST.SEARCH_MOST},
                      ST.Ctx(), 0).text
    pool = [x for x in ST.mail(s, inst, ST.READ_DAYS) if x.kind != "follow-up" and _held(query, x.text())]
    assert pool, "the household has bills in its mailbox"
    assert any(b.letter == x.id for x in pool for b in s.all("bills"))
    assert got.startswith(f"{len(pool)} found"), got[:200]
    want = sorted(pool, key=lambda x: (_held(query, x.text()), x.day, id_key(x.id)), reverse=True)
    at = [got.index(x.lines[0]) for x in want[:ST.SEARCH_MOST]]
    assert at == sorted(at), got[:400]


def test_d3_search_directory_and_records_take_any_word_most_words_first():
    from townsim.town import seat_tools as ST
    s = opened(3)
    inst = next(i for i in s.all("instances") if i.client == "h1")
    shop = next(o for o in s.all("orgs") if o.kind == "shop")
    query = f"{shop.name} zzqx"
    got = ST.run_tool(s, inst, "search_directory", {"query": query}, ST.Ctx(), 0).text
    assert shop.name in got.split("\n")[0], got
    rows = [r for r in s.all("records")]
    if rows:
        word = rows[0].text.split()[0]
        got = ST.run_tool(s, inst, "search_public_records", {"query": f"{word} zzqx"}, ST.Ctx(), 0).text
        assert got != "No records found.", got


# --- D4: a benefit or pension long paid does not "start" ------------------------------------------------------------

@pytest.mark.parametrize("seed", [1, 3, 7])
def test_d4_a_pension_or_benefit_the_past_shows_paid_says_when_it_is_next_paid(seed):
    from townsim.town.clock import date_text
    s = opened(seed)
    paid = facts.last_paid(s)
    seen = 0
    for p in s.all("people"):
        for line in facts._work(s, p.id):
            if "starts on" in line:
                ob = next(o for o in s.all("obligations") if o.payee == p.household and o.kind == "wage"
                          and date_text(o.first) in line)
                assert ob.id not in paid, (seed, p.name, line)
            if " a week by " in line and ("pension" in line or "benefit" in line):
                seen += 1
                assert "; next paid on " in line, (seed, p.name, line)
            assert "Your a " not in line, line
    assert seen, seed


# --- D5: the opening week's stock is paid for -------------------------------------------------------------------------

@pytest.fixture(scope="module")
def month():
    out = {}
    for seed in (1, 3, 7):
        s = opened(seed)
        t0 = len(s.ledger.transfers)
        r = scripted()
        for _ in range(28):
            loop.run_day(s, r, Keys("t"))
        opening = [t for t in s.ledger.transfers[:t0] if t.t == 0 and t.cause.startswith("routine:delivery:")]
        out[seed] = (s, opening + s.ledger.transfers[t0:])      # the opening Monday's deliveries come at the opening
    return out


def test_d5_each_shops_opening_monday_delivery_is_paid_to_its_supplier(month):
    for seed, (s, live) in month.items():
        for f in s.all("firms"):
            paid = [t for t in live if t.t == 0 and t.cause == f"routine:delivery:{f.id}"]
            assert len(paid) == 1, (seed, f.id)
            sp = next(x for x in s.all("suppliers") if x.org == paid[0].dst)
            assert re.match(rf"\d+ baskets? from {re.escape(s.get('orgs', sp.org).name)}", paid[0].memo), paid[0].memo


def test_d5_a_shops_first_week_net_is_within_the_spread_of_its_next_three(month):
    """Net: everything into the shop's account less everything out, Monday to Sunday. The ordinary spread of weeks 2
    to 4 is their lowest to their highest, widened by that range on either side (and by at least a tenth of their mean
    takings, for a shop whose weeks happen to agree closely)."""
    for seed, (s, live) in month.items():
        for f in s.all("firms"):
            net = [sum(t.cents for t in live if t.dst == f.org and t.t // 7 == w)
                   - sum(t.cents for t in live if t.src == f.org and t.t // 7 == w) for w in range(4)]
            taken = [sum(t.cents for t in live if t.dst == f.org and t.t // 7 == w) for w in range(1, 4)]
            lo, hi = min(net[1:]), max(net[1:])
            wide = max(hi - lo, sum(taken) // 30)
            assert lo - wide <= net[0] <= hi + wide, (seed, f.org, net)


# --- D6: a household that earns well saves ----------------------------------------------------------------------------

@pytest.mark.parametrize("seed", list(range(1, 11)))
def test_d6_the_card_level_is_never_above_one_point_six_times_base_and_the_rest_is_saved(seed):
    """The card level is at most 1.6 times base; and what the room leaves beyond the slack is spent by card or saved,
    but for the card's rounding to the dollar hundred and the saving's to the five (or a saving under the least, not
    made), unless the card is at its floor."""
    from townsim.town import desks
    s = town(seed)
    for h in s.all("households"):
        b = desks.budget(s, h.id)
        assert b.card <= b.base * 1.6, (seed, h.id, b)
        if b.card > round(b.base * desks.CARD_FLOOR):
            assert b.room - b.slack - b.card - b.savings < 10_000 + desks.SAVING_LEAST, (seed, h.id, b)


def test_d6_the_household_on_three_thousand_a_week_saves_and_holds_savings():
    from townsim.town import desks
    from townsim.town.acts import savings_of
    s = opened(3)
    b = desks.budget(s, "h1")
    assert b.income > 300_000 and b.card <= b.base * 1.6 and b.savings >= 50_000, b
    assert s.balance(savings_of("h1")) > 0
