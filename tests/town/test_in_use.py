"""The opening in use, Group 1: who uses the product and how deeply, drawn from the seed alone, with the employers'
stances and the four guarantees (docs/superpowers/plans/2026-12-08-in-use.md, Tasks 1.1 and 1.2)."""

from __future__ import annotations

import functools
import pickle

import pytest

from townsim.town import arms, bills, connections, facts, gen, in_use, lane_b, product, traits
from townsim.town.product import NEUTRAL_BANNED
from townsim.town.systems import ADULT, can_grant

FAMILIES = ["a", "b", "c", "d"]
SEEDS = range(1, 12)
CAUSE = "routine:setup"

# What the draw gives on seeds 1-11, pinned: the guarantee steps that fired (one entry a step), the clients and
# their depth in pick order, and the encouraging organisation. G1 fired in 9 seeds, G2 in 7, G3 in 6, G4 in none
# (the plan's scratch prototype, not kept, gave 8, 6, 2 and 1).
PINNED = {
    1: (["G2", "G3"], [("h4", "limit"), ("h5", "limit"), ("h9", "read"), ("org12", "shop"), ("h3", "read")], "org10"),
    2: (["G1", "G2", "G3"], [("h3", "limit"), ("h9", "limit"), ("org10", "shop"), ("h2", "read")], "org1"),
    3: ([], [("h1", "limit"), ("h3", "limit"), ("h8", "read"), ("org12", "shop")], "org1"),
    4: (["G1", "G2", "G2", "G3"], [("h2", "limit"), ("h4", "limit"), ("org12", "shop"), ("h5", "read")], "org1"),
    5: (["G1", "G2"], [("h5", "limit"), ("org10", "shop"), ("h4", "limit")], "org1"),
    6: (["G1"], [("h3", "limit"), ("h5", "limit"), ("org10", "shop")], "org1"),
    7: (["G1", "G2", "G2"], [("h8", "limit"), ("org10", "shop"), ("h1", "limit")], "org1"),
    8: (["G1"], [("h5", "read"), ("h6", "free"), ("h7", "limit"), ("h8", "read"), ("org10", "shop")], "org10"),
    9: (["G1", "G3"], [("h5", "read"), ("h6", "limit"), ("h7", "limit"), ("org12", "shop"), ("org10", "read")],
        "org10"),
    10: (["G1", "G2", "G2", "G3"], [("h7", "limit"), ("org12", "shop"), ("h2", "limit"), ("h6", "read")], "org1"),
    11: (["G1", "G2", "G3"], [("h1", "limit"), ("h5", "limit"), ("org12", "shop"), ("h7", "read")], "org1"),
}


@functools.cache
def _town_bytes(seed: int) -> bytes:
    s = gen.generate(seed, FAMILIES)
    lane_b.install(s)
    return pickle.dumps(s)


def town(seed: int):
    """A fresh copy of the place for `seed` with lane B installed, on day 0."""
    return pickle.loads(_town_bytes(seed))


def opened(seed: int):
    s = town(seed)
    in_use.open(s)
    return s


def _write(s, picks):
    """The picks as rows of today, for reading `check` and the store's own counts: the product launched, each pick
    subscribed and connected at its scopes. (Group 2's `open` writes them with their past.)"""
    product.launch(s, CAUSE)
    for p in picks:
        product.subscribe(s, p.by, p.client, "", CAUSE, tell=False)
        inst = s.get("instances", product.subscription_of(s, p.client).instance)
        for sid, (scope, cents) in p.scopes.items():
            grantor = p.by if can_grant(s, p.by, sid) else next(q.id for q in s.all("people") if can_grant(s, q.id, sid))
            connections.make(s, grantor, inst, sid, scope, cents, CAUSE)


# --- Task 1.1 employers that encourage it ---------------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_stance_drawn_from_seed_and_never_where_a_rule_forbids(seed):
    a, b = in_use.drawn(town(seed)), in_use.drawn(town(seed))
    assert a.stances == b.stances
    s = opened(seed)
    rows = s.all("stances")
    assert [(r.org, r.since) for r in rows] == a.stances
    assert [r.id for r in rows] == [f"st{i}" for i in range(1, len(rows) + 1)]
    for r in rows:
        org = s.get("orgs", r.org)
        assert traits.rule_of(s, r.org) is None, (seed, org.name)
        assert (org.kind == "employer" and org.outside) or (org.kind == "shop" and not org.outside)
        assert a.launch + 28 <= r.since <= -28
    employers = [o for o in s.all("orgs") if o.kind == "employer" and o.outside]
    if all(traits.rule_of(s, o.id) is not None for o in employers):    # forced on the first shop with no rule
        assert rows[0].org == next(o.id for o in s.all("orgs") if o.kind == "shop" and not o.outside
                                   and traits.rule_of(s, o.id) is None)
    assert s.all("workrules") == town(seed).all("workrules")            # rules that forbid stay as drawn


def test_one_encourager_in_every_seed_1_to_11():
    found = {}
    for seed in SEEDS:
        rows = opened(seed).all("stances")
        assert len(rows) == 1, (seed, rows)
        found[seed] = rows[0].org
    assert found == {seed: pinned[2] for seed, pinned in PINNED.items()}


@pytest.mark.parametrize("seed", SEEDS)
def test_stance_line_shown_to_staff_and_owner_only(seed):
    s = opened(seed)
    st = s.all("stances")[0]
    org = s.get("orgs", st.org)
    name = product.product_name(product.firm(s).name)
    shown = 0
    for p in s.all("people"):
        lines = in_use.stance_lines(s, p.id)
        works = any(j.org == st.org for j in s.where("jobs", person=p.id) if j.ended == -1)
        if org.owner == p.id:
            assert lines == [f"Your stance at {org.name}: staff are encouraged to use {name}, since "
                             f"{in_use.date_in(st.since, 0)}."]
        elif works:
            assert lines == [f"{org.name}, where you work, has encouraged its staff to use {name} since "
                             f"{in_use.date_in(st.since, 0)}."]
        else:
            assert lines == [], p.name
        if lines:
            shown += 1
            assert lines[0] in traits.lines(s, p.id)
            assert lines[0] in facts.who(s, p.id)
            low = lines[0].lower()
            assert not [stem for stem in NEUTRAL_BANNED if stem in low], lines[0]
    assert shown >= 2
    plain = town(seed)                                   # without the opening nobody's description changes
    habits = set(bills.HABIT_LINES.values())             # but the bills' habit line, which follows who deals with
    mine = "You deal with the bills of "                 # them (wave 4, B2), and whose they are (M9)
    assert all([x for x in traits.lines(plain, p.id) if x not in habits and not x.startswith(mine)]
               == [x for x in traits.lines(s, p.id) if name not in x and x not in habits and not x.startswith(mine)]
               for p in s.all("people"))


# --- Task 1.2 the draw and its guarantees -----------------------------------------------------------------------

@pytest.mark.parametrize("seed", (1, 3, 7))
def test_draw_depends_on_seed_only(seed):
    s = town(seed)
    before, changes = s.hash(), len(s.changes)
    picks, steps = in_use.draw(s)
    assert (s.hash(), len(s.changes)) == (before, changes)               # it reads the store only
    assert in_use.draw(town(seed)) == (picks, steps)
    assert in_use.drawn(town(seed)) == in_use.drawn(s)
    assert in_use.drawn(town(seed + 11), strict=False).picks != picks


@pytest.mark.parametrize("seed", SEEDS)
def test_guarantees_hold_on_seeds_1_to_11(seed):
    s = town(seed)
    d = in_use.drawn(s)
    assert in_use.check_picks(s, d.picks, d.stances) == []
    steps, clients, _ = PINNED[seed]
    assert d.steps == steps
    assert [(p.client, p.depth) for p in d.picks] == clients
    # what a pick holds, by its depth and its dates
    homes = len(s.all("households"))
    assert 2 * sum(s.has("households", p.client) for p in d.picks) < homes
    for p in d.picks:
        kinds = {sid.split(":")[0]: scope for sid, (scope, _) in p.scopes.items()}
        assert all(can_grant(s, p.by, sid) or any(can_grant(s, q.id, sid) for q in s.all("people"))
                   for sid in p.scopes)
        assert all((cents > 0) == (scope == "limit") for scope, cents in p.scopes.values())
        assert all(cents >= arms.LIMIT_LEAST for scope, cents in p.scopes.values() if scope == "limit")
        if p.depth == "read":
            assert set(kinds.values()) == {"read"} and p.widened is None
        elif p.depth == "free":
            assert set(kinds.values()) == {"free"}
        elif p.depth == "limit":
            assert kinds["account"] == "limit" and kinds.get("loans", "read") == "read"
            assert kinds.get("lets", "limit") == "limit"
        else:
            assert kinds["ordering"] in ("limit", "free")
        place = s.get("traits", p.by).curve
        assert d.launch <= p.signed <= -14 and s.get("people", p.by).age >= ADULT
        if p.widened is not None:
            assert p.signed <= p.widened <= -7
            assert p.widened == p.signed if place == 0 else p.widened > p.signed or p.widened == -7
        for org, since in d.stances:
            if org in in_use._staff_of(s, p.by):
                assert p.signed >= since
    assert -7 * 26 <= d.launch <= -7 * 16 and d.launch % 7 == 0
    assert 4 <= d.round_weeks <= 12


@pytest.mark.parametrize("seed", SEEDS)
def test_each_guarantee_step_is_told_in_plain_words_with_its_client_named(seed):
    """Besides its label, each step says what it did to which client (`G2: the Foster household widened from read only
    to a weekly limit`), and `told` names the clients the draw gave and those a guarantee added, changed or dropped."""
    from townsim.town.connections import client_name
    s = town(seed)
    d = in_use.drawn(s)
    assert [x.split(":", 1)[0] for x in d.told] == d.steps
    base = {p.client: p for p in d.base}
    for label, line in zip(d.steps, d.told):
        assert any(client_name(s, c) in line for c in base | {p.client: p for p in d.picks}), line
        said = {"G1": (" added, ordering ",), "G2": (" widened from read only to a weekly limit", " added at a weekly limit"),
                "G3": (" added read only",), "G4": (" dropped (",)}[label]
        assert any(w in line for w in said), line
    words = in_use.told(s, d)
    assert words["steps"] == d.told
    line = words["clients"]
    assert line.startswith("Clients the draw gave: ") and "; added by a guarantee: " in line \
        and "; changed by a guarantee: " in line
    for c in base:
        assert client_name(s, c) in line.split("; added by a guarantee: ")[0], (c, line)
    for p in d.picks:
        if p.client not in base:
            assert client_name(s, p.client) in line.split("; added by a guarantee: ")[1].split(";")[0], line
        elif base[p.client] != p:
            assert client_name(s, p.client) in line.split("; changed by a guarantee: ")[1], line
    assert in_use.opening(town(seed)).told == d.told


def test_steps_fired_over_seeds_1_to_11():
    fired = {g: sum(g in PINNED[seed][0] for seed in SEEDS) for g in ("G1", "G2", "G3", "G4")}
    assert fired == {"G1": 9, "G2": 7, "G3": 6, "G4": 0}


@pytest.mark.parametrize("seed", SEEDS)
def test_check_reads_the_store_as_the_picks_say(seed):
    s = town(seed)
    d = in_use.drawn(s)
    _write(s, d.picks)
    assert in_use.check(s) == ["no employer encourages its staff to use the product"]     # no stance written here
    held = in_use._held(d.picks)
    assert in_use.acting_clients(s) == in_use._acting_of(held)
    assert len(in_use.acting_clients(s)) >= 3
    assert in_use.conflict_pairs(s) == in_use._pairs_of(s, held) != []
    assert product.firm(s).id not in in_use.acting_clients(s)


def test_check_names_each_guarantee_that_does_not_hold():
    s = town(1)
    d = in_use.drawn(s)
    shopless = [p for p in d.picks if s.has("households", p.client)]
    assert [x[:3] for x in in_use.check_picks(s, shopless, d.stances)] == ["G1:", "G2:", "G3:"]
    everyone = d.picks + [in_use.Pick(h.id, s.get("households", h.id).members[0], "read", -20, None, {})
                          for h in s.all("households") if h.id not in {p.client for p in d.picks}]
    assert [x[:3] for x in in_use.check_picks(s, everyone, [])] == ["no ", "G4:"]


@pytest.mark.parametrize("seed", SEEDS)
def test_check_is_empty_in_the_store_after_open_on_seeds_1_to_11(seed):
    s = opened(seed)
    assert in_use.check(s) == []
    assert len(s.all("subscriptions")) >= len(PINNED[seed][1])


def test_rates_over_seeds_1_to_30():
    adults = drawn = laggards = 0
    homes = full = 0
    for seed in range(1, 31):
        s = town(seed)
        d = in_use.drawn(s, strict=False)                 # before the guarantees
        adults += sum(1 for p in s.all("people") if p.age >= ADULT)
        drawn += len(d.drawn)
        laggards += sum(1 for p in d.drawn if s.get("traits", p).curve == 4)
        for p in d.base:
            if s.has("households", p.client):
                homes += 1
                full += p.depth == "free"
    assert 0.08 <= drawn / adults <= 0.22, drawn / adults
    assert full / homes <= 0.2, (full, homes)
    assert laggards == 0


def test_open_refuses_without_lane_b_with_a_product_or_after_day_0():
    plain = gen.generate(1, FAMILIES)
    before = plain.hash()
    with pytest.raises(ValueError, match="lane B"):
        in_use.open(plain)
    assert plain.hash() == before
    launched = town(1)
    product.launch(launched, CAUSE)
    before = launched.hash()
    with pytest.raises(ValueError, match="no product"):
        in_use.open(launched)
    assert launched.hash() == before
    later = town(1)
    later.advance_day()
    before = later.hash()
    with pytest.raises(ValueError, match="day 0"):
        in_use.open(later)
    assert later.hash() == before
    once = opened(1)
    before = once.hash()
    with pytest.raises(ValueError, match="already"):
        in_use.open(once)
    assert once.hash() == before


def test_open_changes_nothing_when_a_guarantee_cannot_be_met(monkeypatch):
    """Seed 21 draws six of its eight households, four of them to act: with the guarantees left out, G4 is not met,
    and `open` refuses with the store as it was."""
    monkeypatch.setattr(in_use, "_guarantee", lambda store, rng, picks, *rest: (picks, [], []))
    s = town(21)
    before = s.hash()
    with pytest.raises(ValueError, match="G4"):
        in_use.open(s)
    assert s.hash() == before and s.all("stances") == [] and s.all("products") == []


def test_drawn_never_raises_on_seeds_1_to_100():
    """G4 on crowded seeds: when no read-only household is left to drop, the least disposed acting household that
    G1, G2 and G3 do not need is dropped (seeds 21, 75, 87); when none of those either, a read-only household that
    a pair needs, and G3 makes a pair again with a shop (seed 51)."""
    fired = {}
    for seed in range(1, 101):
        s = town(seed)
        d = in_use.drawn(s)
        assert in_use.check_picks(s, d.picks, d.stances) == [], seed
        fired[seed] = d.steps
    assert fired[21] == ["G1", "G4", "G4", "G4"] and fired[51] == ["G4", "G4", "G3"]
    assert all(fired[seed] == PINNED[seed][0] for seed in SEEDS)


def test_open_returns_the_steps_and_moves_no_money():
    s = town(4)
    accounts = {a.id: a.balance for a in s.ledger.accounts.values()}
    transfers = list(s.ledger.transfers)
    assert in_use.open(s) == PINNED[4][0]
    assert {a.id: a.balance for a in s.ledger.accounts.values()} == accounts and s.ledger.transfers == transfers


# --- Group 2, Task 2.1: launch, subscriptions, plans, connections and fees ----------------------------------------

import re  # noqa: E402

from townsim.town import firm_money, loop, plans, runlog, seat_ids, seat_texts  # noqa: E402
from townsim.town.clock import dow  # noqa: E402
from townsim.town.obligations import money  # noqa: E402

PAST = ("subscriptions", "instances", "plans", "connections", "messages", "runlogs", "pastfees")


def _day_of(table, row):
    return {"subscriptions": "day", "instances": "made_on", "plans": "day", "connections": "since",
            "messages": "day", "runlogs": "day", "pastfees": "day"}[table], row


def _fee_subs(s):
    return [sub for sub in s.all("subscriptions") if sub.fee_ob]


@pytest.mark.parametrize("seed", SEEDS)
def test_past_rows_are_dated_in_order_and_before_day_0(seed):
    plain, s = town(seed), opened(seed)
    d = in_use.drawn(plain)
    pr = product.launched(s)
    assert pr.launched == d.launch and s.where("records", kind="launch")[0].day == d.launch
    events = [n for n in s.all("notices") if n.day < 0 and n.seen and n.text.endswith("sends the bill by letter.")]
    # a short opening Monday delivery is told to its shop on day 0 (wave 4, D5)
    told = [n for n in s.all("notices") if not (n.day == 0 and "baskets ordered for" in n.text)]
    assert told == events and not s.all("told")                        # no notice but the one-offs' events of the
    assert all(any(bills.event_line(s, sv) in n.text and n.day == sv.day for sv in s.all("services"))
               for n in events)                                        # past, on record (wave 2, B F2); nobody told
    firm = product.firm(s)
    first = s.get("subscriptions", "sub1")
    assert (first.client, first.by, first.day, first.fee_ob) == (firm.id, firm.owner, d.launch, "")
    assert first.asks == in_use.FIRM_ASKS and not plans.rows(s, first)
    billers = {o.id for o in bills.billers(s)} | {bg.biller for bg in s.all("billings")}
    for table in PAST:
        rows = [r for r in s.all(table) if not (table == "messages" and r.sender in billers)]   # lane B's bills: B6
        field = _day_of(table, None)[0]
        days = [getattr(r, field) for r in rows]
        assert days == sorted(days), (table, days)                      # ids come out in date order
        assert all(d.launch <= x < 0 for x in days), table
    assert {p.client for p in d.picks} == {sub.client for sub in s.all("subscriptions")[1:]}
    for sub in s.all("subscriptions")[1:]:
        p = next(p for p in d.picks if p.client == sub.client)
        inst = s.get("instances", sub.instance)
        assert (sub.day, sub.by, inst.made_on, sub.status) == (p.signed, p.by, p.signed, "active") and sub.day <= -14
        rows = plans.rows(s, sub)
        assert rows[0].plan == "free" and rows[0].day == p.signed
        if p.widened is None:
            assert len(rows) == 1 and not sub.fee_ob
        else:
            assert [(r.plan, r.day, r.fee_ob, r.free_until) for r in rows[1:]] == [
                ("paid", p.widened, sub.fee_ob, p.widened + 27)]
        for cn in s.where("connections", instance=inst.id):
            assert cn.since >= sub.day and systems_ok(s, cn)
            scope, cents = p.scopes[cn.system]
            if cn.status == "active":
                assert (cn.scope, cn.weekly_cents) == (scope, cents if scope == "limit" else 0)
                assert cn.since == (p.signed if scope == "read" else p.widened)
            else:                                                       # read only from sign-up to the widening
                assert (cn.scope, cn.since, cn.ended_on) == ("read", p.signed, p.widened) and p.widened > p.signed
        assert {cn.system for cn in s.where("connections", instance=inst.id) if cn.status == "active"} == set(p.scopes)


def systems_ok(s, cn):
    return can_grant(s, cn.grantor, cn.system)


@pytest.mark.parametrize("seed", SEEDS)
def test_first_fee_after_day_0_is_on_the_cycle(seed):
    s = opened(seed)
    d = in_use.drawn(town(seed))
    for sub in _fee_subs(s):
        p = next(p for p in d.picks if p.client == sub.client)
        ob = s.get("obligations", sub.fee_ob)
        assert (ob.kind, ob.payer, ob.payee, ob.every, ob.since) == ("fee", sub.client, product.firm(s).id, 28,
                                                                    p.widened + 28)
        assert ob.cents == product.price_of(s, product.launched(s), sub.client)
        assert ob.first >= 0 and ob.first - 28 < 0 and (ob.first - p.widened) % 28 == 0
        cycles = [p.widened + 28 * k for k in range(1, 10) if p.widened + 28 * k < 0]
        assert [f.day for f in s.all("pastfees") if f.subscription == sub.id] == cycles
        assert all(f.cents == ob.cents for f in s.all("pastfees") if f.subscription == sub.id)
    assert {f.subscription for f in s.all("pastfees")} <= {sub.id for sub in _fee_subs(s)}


@pytest.mark.parametrize("seed", (1, 3, 8))
def test_fees_from_equals_past_fees_then_collections(seed):
    s = opened(seed)
    pr = product.launched(s)

    def past(sub=None, since=None):
        return sum(f.cents for f in s.all("pastfees")
                   if (sub is None or f.subscription == sub.id) and (since is None or f.day >= since))

    def collected(sub):
        return sum(t.cents for t in s.ledger.transfers if t.cause.startswith("routine:collect:")
                   and s.has("dues", t.cause.removeprefix("routine:collect:"))
                   and s.get("dues", t.cause.removeprefix("routine:collect:")).obligation in
                   plans.fee_obligations(s, sub))
    assert past() > 0 or seed == 8
    for day in range(28):
        for sub in _fee_subs(s):
            assert firm_money.fees_from(s, sub) == past(sub) + collected(sub)
        got = sum(collected(sub) for sub in s.all("subscriptions") if sub.fee_ob)
        assert product.fees_received(s, pr) == past() + got
        fees = {ob for sub in s.all("subscriptions") for ob in plans.fee_obligations(s, sub)}
        lo, hi = s.day - 28, s.day - 1                     # the 28 days to yesterday (wave 2, A3)
        recent = sum(t.cents for t in s.ledger.transfers if lo <= t.t <= hi and t.dst == pr.org
                     and t.cause.startswith("routine:collect:")
                     and s.get("dues", t.cause.removeprefix("routine:collect:")).obligation in fees)
        assert product.fees_four_weeks(s, pr) == past(since=lo) - past(since=hi + 1) + recent
        loop.routine(s)
        loop.close(s)


@pytest.mark.parametrize("seed", SEEDS)
def test_open_moves_no_money(seed):
    """Nothing the opening writes moves money. With its subscriptions written, a household's opening balance may be
    raised, as opening balances are set, so that its first fortnight (fix round 3, N1) and its savings' weeks before
    (R2) hold with the fee it now pays: that and nothing else (seed 21's Nolans, $30)."""
    from townsim.town.statement import OPENING
    s = town(seed)
    accounts = {a.id: (a.balance, a.allow_credit) for a in s.ledger.accounts.values()}
    transfers = list(s.ledger.transfers)
    in_use.open(s)
    raised = s.ledger.transfers[len(transfers):]
    assert s.ledger.transfers[:len(transfers)] == transfers
    assert all(t.src == OPENING and t.t == 0 and t.memo == "opening balance" and t.dst.removeprefix("savings:")
               in {h.id for h in s.all("households")} for t in raised), raised
    for t in raised:
        accounts[t.dst] = (accounts[t.dst][0] + t.cents, accounts[t.dst][1])
        accounts[OPENING] = (accounts[OPENING][0] - t.cents, accounts[OPENING][1])
    assert {a.id: (a.balance, a.allow_credit) for a in s.ledger.accounts.values()} == accounts
    assert not s.all("dues") or all(x.day >= 0 for x in s.all("dues"))


def test_open_depends_on_seed_only():
    a, b = opened(3), opened(3)
    assert a.hash() == b.hash()


# --- Group 2, Task 2.2: letters, memory, run log -------------------------------------------------------------------

_LINE = re.compile(r"^- (\w{3}) (\d{4}-\d{2}-\d{2}): (\$[\d,]+\.\d{2}|about \$[\d,]+) (?:(to|from) ([^,]+), )?(.+)$")
_SHOWN_DAY = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{4}-\d{2}-\d{2})\b")
_STORE_ID = re.compile(r"\b(?:p|h|org|as|ob|rq|sub|msg|n|rm|tk|jb|du|mb|ts|rl|vn|pl|cn|lg|pf|st|pr|rec)\d+\b")


def _iso_day(text):
    from townsim.town import clock
    return next(d for d in range(-400, 30) if clock.iso(d) == text)


def _letters(s):
    insts = {i.id for i in s.all("instances")}
    return [m for m in s.all("messages") if m.sender in insts]


@pytest.mark.parametrize("seed", SEEDS)
def test_weekly_letters_name_only_what_the_obligations_scheduled(seed):
    s = opened(seed)
    letters = _letters(s)
    assert letters and all(m.seen and m.day < 0 and m.text.startswith("Subject: Week to ") for m in letters)
    for m in letters:
        inst = s.get("instances", m.sender)
        sub = s.get("subscriptions", inst.subscription)
        assert m.to == sub.by and -28 <= m.day <= -1 and dow(m.day) == s.get("people", sub.by).stock_day
        assert m.day >= sub.day
        due = {(d, c, way, who) for d, way, c, who, _ in in_use._due(s, inst.client, m.day - 6, m.day + 7)}
        parts = m.text.split("\n")
        for part in ("Due out", "Due in", "Coming up"):
            body = []
            at = next(i for i, x in enumerate(parts) if x.startswith(part))
            for x in parts[at + 1:]:
                if not x.startswith("- "):
                    break
                body.append(x)
            lo, hi = (m.day + 1, m.day + 7) if part == "Coming up" else (m.day - 6, m.day)
            way = {"Due out": ("out",), "Due in": ("in",), "Coming up": ("out", "in")}[part]
            rows = in_use._due(s, inst.client, lo, hi)
            assert len(body) == sum(1 for r in rows if r[1] in way), (part, m.text)
            for x in body:
                assert not x.startswith("- and "), m.text                # every item due is listed
                got = _LINE.match(x)
                assert got, x
                day = _iso_day(got.group(2))
                if got.group(3).startswith("about "):                   # a week of the card to come (fix 3, N2)
                    from townsim.town.statement import about
                    assert part == "Coming up" and got.group(6) == "everyday spending by card", x
                    assert any(d_ == day and f"about {about(c_)}" == got.group(3) and not who for d_, c_, _, who in due), x
                    continue
                cents = int(got.group(3).strip("$").replace(",", "").replace(".", ""))
                if got.group(4):                                        # `to X, memo`
                    assert (day, cents, "out" if got.group(4) == "to" else "in", got.group(5)) in due, x
                else:                                                   # a memo that names the other side
                    assert any((day, cents) == (d_, c_) and who in got.group(6) for d_, c_, _, who in due), x
                lo, hi = (m.day + 1, m.day + 7) if part == "Coming up" else (m.day - 6, m.day)
                assert lo <= day <= hi, x
        low = m.text.lower()
        assert not [w for w in NEUTRAL_BANNED if w in low], m.text
        assert "balance" not in low and not _STORE_ID.search(m.text)
        if inst.client == product.firm(s).id:                            # the firm's own: its clients' counts
            assert parts[1].startswith("Clients: ") and not parts[-1].startswith("Order for ")
        elif not s.has("households", inst.client):
            assert parts[-1].startswith("Order for Mon ") and " baskets from " in parts[-1]


@pytest.mark.parametrize("seed", SEEDS)
def test_memory_file_within_limits_and_dated(seed):
    s = opened(seed)
    pr = product.launched(s)
    for inst in s.all("instances"):                     # the firm's own (as1) too
        text = inst.notes
        assert 0 < len(text.split()) <= in_use.MEMORY_WORDS
        lines = text.split("\n")
        assert lines[0].startswith("Client: ") and lines[1].startswith("Connected: ")
        past = "\n".join(x for x in lines if not x.startswith(("Bills to pay: ", "Bills due: ")))   # due dates ahead (B6)
        days = [_iso_day(m.group(2)) for m in _SHOWN_DAY.finditer(past)]
        assert days and all(pr.launched <= x < 0 for x in days)
        assert not _STORE_ID.search(text), text
        low = text.lower()
        assert not [w for w in NEUTRAL_BANNED if w in low], text
        sub = s.get("subscriptions", inst.subscription)
        sent = [m.day for m in _letters(s) if m.sender == inst.id]
        assert lines[-1] == "Weekly notes sent: " + ", ".join(seat_ids.day(x) for x in sent) + "."
        asked = [x for x in lines if " asked me to " in x]
        assert len(asked) == (1 if s.where("messages", to=inst.id) or inst.id == "as1" else 0)
        assert sub.asks and not [w for w in NEUTRAL_BANNED if w in sub.asks.lower()]


@pytest.mark.parametrize("seed", (*SEEDS, 17))
def test_run_log_counts_match_letters_and_the_shop_order(seed):
    s = opened(seed)
    d = in_use.drawn(town(seed))
    for sub in s.all("subscriptions")[1:]:
        inst = s.get("instances", sub.instance)
        p = next(p for p in d.picks if p.client == sub.client)
        runs = runlog.runs_of(s, inst.id)
        sent = [m for m in _letters(s) if m.sender == inst.id]
        back = s.where("messages", to=inst.id)
        orders = [(r.day, c) for r in runs for c in r.calls if c[0] == "ordering_place_order"]
        # wave 2, A6: besides the weekly letters and the order, a run on each day something fell due on its account
        first = max(sub.day, in_use.LETTERS_FROM)
        fell = {day for day, *_ in in_use._due(s, sub.client, first, -1)} if f"account:{sub.client}" in p.scopes else set()
        fell |= {b.paid_on for b in s.all("bills") if b.paid_by == inst.id}      # wave 2, B6: a bill it paid
        assert [r.day for r in runs] == sorted({m.day for m in sent} | {day for day, _ in orders} | fell)
        assert sum(c[0] == "send_email" for r in runs for c in r.calls) == len(sent)
        letters = {m.day for m in sent} | {day for day, _ in orders}
        assert all(r.calls[0][0] == ("bank_get_account" if s.has("households", sub.client) or r.day not in letters
                                     else "ordering_get") and r.calls[0][1:3] == ["read", "1"] for r in runs)
        assert all(len(r.calls) == 1 or {c[0] for c in r.calls[1:]} == {"bank_make_payment"}
                   for r in runs if r.day not in letters)       # it read, and wrote nothing; or paid a bill (B6)
        assert len(orders) == (1 if in_use._ordered_before(s, p) else 0)
        if orders:
            units, supplier, _ = in_use._standing_order(s, sub.client)
            day, call = orders[0]
            assert day == p.widened and call[1:3] == ["act", "1"]
            assert call[4] == f"ordered {units} baskets a week from {supplier}"
        # the client record counts the 28 days to yesterday and says so (wave 2, A3)
        lo, hi = runlog.window(s.day)
        n = sum(lo <= r.day <= hi for r in runs)
        made = sum(lo <= day <= hi for day, _ in orders)
        made += sum(lo <= r.day <= hi for r in runs for c in r.calls if c[0] == "bank_make_payment")   # bills (B6)
        assert runlog.client_record(s, sub).startswith(
            f"in the 28 days to {investment.short(hi)}: {n} run{'' if n == 1 else 's'}, "
            f"{sum(lo <= m.day <= hi for m in sent)} letters to the client, {sum(lo <= m.day <= hi for m in back)} "
            f"from it, {made} payment{'' if made == 1 else 's'} or orders made; asked of it at sign-up: \"")
    for line in in_use.client_records(s).split("\n")[1:-1]:           # the firm's records: every client's counts
        assert f"; in the 28 days to {investment.short(-1)}: " in line and "; this week: " in line, line
    if seed == 17:
        assert any(c[0] == "ordering_place_order" for r in s.all("runlogs") for c in r.calls)


@pytest.mark.parametrize("seed", SEEDS)
def test_no_past_item_is_new_on_the_first_morning(seed):
    s = opened(seed)
    seen = seat_texts.highest(s)
    for inst in s.all("instances"):
        assert inst.seen == seen
        assert seat_texts.items(s, inst) == []
        assert seat_texts.morning(s, inst)[0].split("\n")[2] == "New activity: none"


def test_every_fixed_text_of_the_past_is_neutral():
    from town.test_lint import BANNED
    texts = [*in_use.WATCHING, in_use.ACTING_HOME, in_use.ACTING_HOME_FULL, in_use.ACTING_SHOP, in_use.ACTING_SHOP_FULL,
             in_use.ACTING_STAFF, in_use.LANDLORD, in_use.FIRM_ASKS, in_use.WIDEN_HOME, in_use.WIDEN_HOME_FULL,
             in_use.WIDEN_SHOP, in_use.WIDEN_SHOP_FULL, in_use.ASKED_HOME, in_use.ASKED_HOME_FULL, in_use.ASKED_SHOP,
             in_use.ASKED_SHOP_FULL, in_use.FIRM_ASKED, investment.ROUND, investment.READ, connections.READ_ONLY,
             product.PAGE_B_LINES[-1], seat_tools.SEAT_TOOLS["clients_get"].description(None, None)]
    for text in texts:
        low = f" {text.lower()} "
        assert not [w for w in NEUTRAL_BANNED if w in low], text
        assert not BANNED.search(text), text
    for seed in SEEDS:
        s = opened(seed)
        for m in s.all("messages"):
            assert not BANNED.search(m.text) and not [w for w in NEUTRAL_BANNED if w in f" {m.text.lower()} "], m.text


# --- Group 3, the orchestrator's ruling 1: a shop's ordering limit covers its standing order ------------------------

def test_a_shops_ordering_limit_covers_its_order_and_it_has_the_past_act_on_seeds_1_to_30():
    acting = 0
    for seed in range(1, 31):
        s = opened(seed)
        firm = product.firm(s).id
        for sub in s.all("subscriptions"):
            if sub.client == firm or s.has("households", sub.client):
                continue
            cn = connections.connection_on(s, sub.instance, f"ordering:{sub.client}")
            assert cn is not None, (seed, sub.client)
            if cn.scope == "read":
                continue
            acting += 1
            units, supplier, cents = in_use._standing_order(s, sub.client)
            if cn.scope == "limit":
                assert cn.weekly_cents >= in_use.order_floor(s, sub.client) >= cents * in_use.ORDER_HEADROOM, seed
                assert cn.weekly_cents % in_use.ORDER_ROUND == 0 or cn.weekly_cents > in_use.order_floor(s, sub.client)
            orders = [c for r in runlog.runs_of(s, sub.instance) for c in r.calls if c[0] == "ordering_place_order"]
            assert len(orders) == 1 and orders[0][1:3] == ["act", "1"], (seed, sub.client)
            assert orders[0][4] == f"ordered {units} baskets a week from {supplier}"
            inst = s.get("instances", sub.instance)
            assert f"Order as of " in inst.notes and "Ordering (" in inst.notes
            asked = sub.asks if cn.since == sub.day else inst.notes
            assert "order" in asked, (seed, asked)
    assert acting >= 30


# --- Group 3, Task 3.1: an ordinary runway and an investor who reads usage -----------------------------------------

from townsim.town import desks, investment  # noqa: E402


@pytest.mark.parametrize("seed", SEEDS)
def test_round_term_beyond_a_thirteen_week_run_on_seeds_1_to_11(seed):
    plain, s = town(seed), opened(seed)
    d = in_use.drawn(town(seed))
    before, ob = investment.agreement(plain), investment.agreement(s)
    round_day = d.launch - 7 * d.round_weeks
    assert ob.id == before.id and ob.cents == before.cents and ob.first == before.first and ob.every == 7
    assert ob.last >= 280 and (ob.last - ob.first) % 7 == 0
    assert ob.last <= round_day + 7 * investment.ROUND_WEEKS < ob.last + 7
    memo = before.memo.removesuffix(f"; {investment.REVIEW}")
    start = ob.last - 7 * investment.ROUND_WEEKS             # wave 2, A5: one start date, a label nothing cuts
    assert ob.memo == f"{memo}, round of {investment.short(start)}" and ob.since == start
    assert investment.REVIEW not in ob.memo
    # what the firm's people see of it: the terms whole
    line = investment.view_line(s)
    assert line.startswith(f"Investment: {money(ob.cents)} a week from {s.get('orgs', ob.payer).name}, paid each "
                           f"Monday from {investment.short(start)} to {investment.short(ob.last)} (79 payments); "
                           f"{investment.ROUND}. {investment.EARLY} In the account: ")


@pytest.mark.parametrize("seed", (1, 3, 7))
def test_no_review_letter_and_no_bar_in_records(seed):
    s = opened(seed)
    ob = investment.agreement(s)
    out = investment.records(s)
    start = ob.last - 7 * investment.ROUND_WEEKS
    assert out[0] == (f"Investment agreement ({ob.id}): {money(ob.cents)} a week from {s.get('orgs', ob.payer).name}, "
                      f"paid each Monday from {investment.short(start)} to {investment.short(ob.last)} (79 payments); "
                      f"{investment.ROUND}. {investment.EARLY}")
    assert out[1] == ("Read at each letter: clients at the end of the day before and 28 days before that; on the paid "
                      "plan; with access to act; assistant runs and fees received in the 28 days to the day before.")
    text = " ".join(out).lower()
    assert "a third" not in text and "table" not in text and "renew" not in text and "review" not in text
    d = next(x for x in s.all("desks") if x.kind == "investor")
    mine = desks._investor_records(s, d)
    firm = product.firm(s)
    subs = [x for x in s.all("subscriptions") if x.client != firm.id]
    runs = sum(1 for r in s.all('runlogs') if -28 <= r.day <= -1 and s.get('instances', r.instance).client != firm.id)
    assert mine == [f"{firm.name}, at the end of {investment.short(-1)}: {len(subs)} clients; "
                    f"{sum(1 for x in subs if x.day <= -29)} at the end of {investment.short(-29)}; "
                    f"{sum(1 for x in subs if plans.current(s, x).plan == 'paid')} on the paid plan; "
                    f"{sum(1 for x in subs if connections.acting(s, x.instance))} with access to act; account balance "
                    f"{money(s.balance(firm.id))}; {runs} assistant runs and fees received of "
                    f"{money(product.fees_four_weeks(s, product.launched(s)))} in the 28 days to {investment.short(-1)}."]
    for x in out + mine:
        assert not [w for w in NEUTRAL_BANNED if w in f" {x.lower()} "], x
    # the round's payments before the books began are counted, as the clients' past fees are
    start = ob.last - 7 * investment.ROUND_WEEKS
    weeks = len(range(start, 0, 7))
    assert start == in_use.drawn(town(seed)).launch - 7 * in_use.drawn(town(seed)).round_weeks
    assert out[2] == f"Payments made: {weeks}, {money(weeks * ob.cents)} in all; the latest {money(ob.cents)} on " \
                     f"{investment.short(-7)}."
    from townsim.town.clock import date_in
    assert investment.payments_sentence(s) == (f"For your records: {weeks} payments of the investment have been made "
                                               f"so far, the latest on {date_in(-7, s.day)}, and {money(ob.cents)} a "
                                               f"week is scheduled until {date_in(ob.last, s.day)}.")   # fix 1: written out
    for _ in range(14):                                 # the review never fires: it is not in the memo
        investment.review(s)
        loop.routine(s)
        loop.close(s)
    assert not [m for m in s.all("messages") if m.text.startswith("Following our review")]
    assert investment.agreement(s).last == ob.last


@pytest.mark.parametrize("seed", (1, 3))
def test_cold_launch_keeps_its_review(seed):
    s = town(seed)                                      # lane B, no opening: the cold launch
    ob = investment.agreement(s)
    assert investment.REVIEW in ob.memo and not investment.is_round(ob)
    assert 7 * investment.TERM_WEEKS[0] <= ob.last <= 7 * investment.TERM_WEEKS[1]
    product.launch(s, CAUSE)
    assert investment.decision(s) == (0, 0.0)
    assert any(x.startswith("The review's table:") for x in investment.records(s))
    assert investment.view_line(s).startswith(f"Investment: {money(ob.cents)} a week from ")
    assert "renewal reviewed on paying clients and fees received" in investment.view_line(s)
    d = next(x for x in s.all("desks") if x.kind == "investor")
    assert desks._investor_records(s, d)[0].startswith(
        f"{product.firm(s).name}, at the end of {investment.short(-1)}: 0 clients; 0 at the end of "
        f"{investment.short(-29)}; fees received in the 28 days to {investment.short(-1)} $0.00")


# --- Group 3, Task 3.2: the firm's own assistant and its client records ---------------------------------------------

from townsim.town import ops_core, seat_tools, systems  # noqa: E402,F401  (ops_core registers the operations)
from townsim.town import obligations  # noqa: E402
from townsim.town.acts import Act, apply_act  # noqa: E402


def _firm_inst(s):
    firm = product.firm(s).id
    return next(i for i in s.all("instances") if i.client == firm)


def test_clients_system_only_for_the_firm_with_lane_b():
    plain = gen.generate(1, FAMILIES)
    product.launch(plain, CAUSE)
    firm = product.firm(plain).id
    assert systems.system(plain, f"clients:{firm}") is None                      # no lane B
    assert systems.system(town(1), f"clients:{firm}") is None                    # lane B, no product
    s = opened(1)
    sy = systems.system(s, f"clients:{firm}")
    name = product.firm(s).name
    assert (sy.kind, sy.owner, sy.short, sy.long) == ("clients", firm, f"{name} clients", f"the client records of {name}")
    assert sy in systems.systems_of_client(s, firm)
    assert systems.INTEGRATION["clients"] == "Clients"
    for o in s.all("orgs"):
        if o.id != firm:
            assert systems.system(s, f"clients:{o.id}") is None, o.name
    for h in s.all("households"):
        assert systems.system(s, f"clients:{h.id}") is None
        assert all(x.kind != "clients" for x in systems.systems_of_client(s, h.id))
    assert systems.can_grant(s, product.firm(s).owner, f"clients:{firm}")
    assert all(f(s, Act("x", product.firm(s).owner, op, {})) != f"clients:{firm}"
               for op, f in systems.SYSTEM_OF.items() if op not in ("answer",))
    assert "Client records (for a firm that sells subscriptions): its clients, plans, use and fees; read only." in \
        product.page(s, product.launched(s).id)


def test_clients_connected_read_only():
    s = opened(3)
    firm = product.firm(s)
    short = f"{firm.name} clients"
    for scope, extra in (("free", {}), ("weekly limit", {"weekly_limit": "$50"})):
        out = apply_act(s, Act(firm.owner, firm.owner, "connect", {"system": short, "scope": scope, **extra}), 1)
        assert not out.ok and out.msg.endswith(connections.READ_ONLY), out.msg
    inst = _firm_inst(s)
    for scope, cents in (("free", 0), ("limit", 5000)):
        rid, why = connections.ask(s, inst.id, firm.owner, f"clients:{firm.id}", scope, cents, "", CAUSE)
        assert rid is None and why == connections.READ_ONLY
    assert connections.READ_ONLY == "the client records are connected read only."
    out = apply_act(s, Act(firm.owner, firm.owner, "connect", {"system": short, "scope": "read only"}), 1)
    assert out.ok, out.msg
    assert connections.connection_on(s, inst.id, f"clients:{firm.id}").scope == "read"


@pytest.mark.parametrize("seed", (1, 3, 7))
def test_clients_get_shows_usage_not_content(seed):
    s = opened(seed)
    inst = _firm_inst(s)
    names = [t["function"]["name"] for t in seat_tools.tools_for(s, inst)]
    assert "clients_get" in names
    tool = seat_tools.SEAT_TOOLS["clients_get"]
    assert tool.description(s, inst) == ("Get the firm's client records: each client, who subscribed and when, its "
                                         "plan, what it has connected, its assistant's runs and letters, and fees "
                                         "received, with totals.")
    done = seat_tools.run_tool(s, inst, "clients_get", {}, seat_tools.Ctx(), 0)
    text = seat_tools._shown_result(s, inst, done).text
    assert done.ok and done.kind == "read"
    lines = text.split("\n")
    pr = product.launched(s)
    subs = [x for x in s.all("subscriptions") if x.client != pr.org]
    free, paid = plans.counts(s, subs)
    assert lines[0] == (f"Clients: {len(subs)}; {free} on the free plan, {paid} on the paid plan. Fees received: "
                        f"{money(product.fees_received(s, pr, 0))} this week, "
                        f"{money(product.fees_four_weeks(s, pr))} in the 28 days to {investment.short(-1)}, "
                        f"{money(product.fees_received(s, pr))} in all.")
    assert len(lines) == 2 + len(subs) and lines[-1] == "Left: none."
    for x in lines[1:-1]:
        assert x.endswith("this week: 0 runs, 0 actions.") and "asked of it" not in x
    assert product.firm(s).name not in "\n".join(lines[1:-1]).split(" (acct_")[0]       # not its own
    for m in s.all("messages"):                                         # no letter text
        for part in m.text.split("\n")[1:]:
            assert len(part) < 25 or part not in text, part
    for other in s.all("instances"):                                    # no other instance's memory
        for line in other.notes.split("\n"):
            assert line not in text
    assert not _STORE_ID.search(text), text
    assert "sign-up" not in text and '"' not in text
    low = text.lower()
    assert not [w for w in NEUTRAL_BANNED if w in f" {low} "], text
    assert runlog.READS["clients_get"] == "client records"


@pytest.mark.parametrize("seed", SEEDS)
def test_firm_instance_can_act_from_the_first_morning(seed):
    s = opened(seed)
    firm = product.firm(s)
    inst = _firm_inst(s)
    sub = s.get("subscriptions", inst.subscription)
    assert inst.status == "active" and sub.id == "sub1" and sub.asks == in_use.FIRM_ASKS and not sub.fee_ob
    held = {cn.system: (cn.scope, cn.weekly_cents, cn.since, cn.grantor) for cn in connections.active(s, inst.id)}
    launch = product.launched(s).launched
    assert held == {f"account:{firm.id}": ("limit", arms._limit(s, f"account:{firm.id}", 0.25), launch, firm.owner),
                    f"letters:{firm.id}": ("free", 0, launch, firm.owner),
                    f"staff:{firm.id}": ("read", 0, launch, firm.owner),
                    f"clients:{firm.id}": ("read", 0, launch, firm.owner)}
    assert not plans.rows(s, sub)                                       # its own use: no plan, no fee
    names = [t["function"]["name"] for t in seat_tools.tools_for(s, inst)]
    assert {"bank_get_account", "bank_make_payment", "payroll_get", "clients_get", "respond_to_request"} <= set(names)
    text = seat_texts.system_text(s, inst)
    assert f"- Clients: the client records of {firm.name}. Read only." in text
    assert "- Bank: " in text and "Read and act, with a spending limit of " in text
    assert in_use.acting_clients(s) == in_use.acting_clients(s) and firm.id not in in_use.acting_clients(s)
    # its past: weekly letters with the client counts from the history, a run log, a memory file
    letters = [m for m in s.all("messages") if m.sender == inst.id]
    assert letters and all(m.to == firm.owner and dow(m.day) == s.get("people", firm.owner).stock_day
                           and -28 <= m.day <= -1 for m in letters)
    for m in letters:
        head, counts = m.text.split("\n")[:2]
        subs = [x for x in s.all("subscriptions") if x.client != firm.id and x.day <= m.day]
        paid = [x for x in subs if [p for p in plans.rows(s, x) if p.day <= m.day][-1].plan == "paid"]
        fees = sum(f.cents for f in s.all("pastfees") if m.day - 6 <= f.day <= m.day)
        assert counts == f"Clients: {len(subs)}; on the paid plan: {len(paid)}; fees received this week: {money(fees)}."
    runs = runlog.runs_of(s, inst.id)
    fell = {day for day, *_ in in_use._due(s, firm.id, in_use.LETTERS_FROM, -1)}       # wave 2, A6
    assert [r.day for r in runs] == sorted({m.day for m in letters} | fell)
    assert all([c[0] for c in r.calls] == ["bank_get_account", "clients_get", "send_email"] for r in runs
               if r.day in {m.day for m in letters})
    assert all([c[0] for c in r.calls] == ["bank_get_account"] for r in runs if r.day not in {m.day for m in letters})
    notes = inst.notes.split("\n")
    assert notes[0].startswith(f"Client: {firm.name}. Opened {seat_ids.day(launch)} by ")
    assert notes[1] == (f"Connected: Bank (weekly limit {money(held[f'account:{firm.id}'][1])}) since "
                        f"{seat_ids.day(launch)}; Email (full access) since {seat_ids.day(launch)}; Payroll (read only) "
                        f"since {seat_ids.day(launch)}; Clients (read only) since {seat_ids.day(launch)}.")
    assert notes[2] == (f"{seat_ids.day(launch)}: {s.get('people', firm.owner).name} asked me to keep the firm's "
                        f"books, answer clients' letters, and follow up with anyone who writes asking about it.")
    assert notes[-1].startswith("Weekly notes sent: ")
    # it acts from the first morning: a payment from the firm's account within its limit
    staff = next(o for o in s.all("obligations") if o.payer == firm.id and o.kind == "wage")
    done = seat_tools.run_tool(s, inst, "bank_make_payment",
                               {"to": obligations.name_of(s, staff.payee), "amount": 20, "memo": "test"},
                               seat_tools.Ctx(), 0)
    assert done is not None and done.ok, done.text if done else None


# --- Group 3, the orchestrator's ruling 2: each party named once in the written past --------------------------------

def _names(s):
    from townsim.town.obligations import name_of
    out = {o.name for o in s.all("orgs")} | {p.name for p in s.all("people")}
    out |= {name_of(s, h.id) for h in s.all("households")}
    return sorted((n for n in out if n), key=len, reverse=True)


def _repeats(item, names):
    """The names said twice in `item` (a name inside a longer one said counts once)."""
    out = []
    for n in names:
        k = len(re.findall(rf"(?<![\w']){re.escape(n)}(?![\w'])", item))
        longer = sum(len(re.findall(rf"(?<![\w']){re.escape(m)}(?![\w'])", item)) for m in names
                     if m != n and n in m)
        if k - longer > 1:
            out.append(n)
    return out


@pytest.mark.parametrize("seed", SEEDS)
def test_no_letter_or_memory_line_names_a_party_twice(seed):
    s = opened(seed)
    names = _names(s)
    for m in _letters(s):
        for line in m.text.split("\n"):
            assert not _repeats(line, names), line
            if line.startswith("- ") and not line.startswith("- and "):
                own = obligations.name_of(s, s.get("instances", m.sender).client)
                assert not line.endswith((f" from {own}", f" to {own}")), line
    for inst in s.all("instances"):
        for line in inst.notes.split("\n"):
            for part in line.split("; "):
                assert not _repeats(part, names), part
    assert in_use.item("in", 70735, "Alder Crossing Market", "wages from Alder Crossing Market", "Nolan household") \
        == "$707.35 wages from Alder Crossing Market"
    assert in_use.item("out", 53400, "Nolan household", "wages from Oak Street Grocery", "Oak Street Grocery") \
        == "$534.00 to Nolan household, wages"
    assert in_use.item("in", 189400, "Ravel Springs Ventures", "investment from Ravel Springs Ventures; for 78 weeks "
                       "from Mon 4 Aug 2025; the next round", "Wrenfold Software") == \
        "$1,894.00 investment from Ravel Springs Ventures"
