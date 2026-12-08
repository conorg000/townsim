"""The opening in use, Group 1: who uses the product and how deeply, drawn from the seed alone, with the employers'
stances and the four guarantees (docs/superpowers/plans/2026-12-08-in-use.md, Tasks 1.1 and 1.2)."""

from __future__ import annotations

import functools
import pickle

import pytest

from townsim.town import arms, connections, facts, gen, in_use, lane_b, product, traits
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
    assert all(traits.lines(plain, p.id) == [x for x in traits.lines(s, p.id) if name not in x]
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


@pytest.mark.skip(reason="Group 2: `open` writes the launch and every pick's past; enable once it does")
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


def test_open_changes_nothing_when_a_guarantee_cannot_be_met():
    """Seed 21: six of its eight households draw it, four of them to act; G4 can drop only the read-only ones, so
    by the rules as written it cannot be met there (outside seeds 1-11, which every guarantee holds on)."""
    s = town(21)
    before = s.hash()
    with pytest.raises(ValueError, match="G4"):
        in_use.open(s)
    assert s.hash() == before and s.all("stances") == []


def test_open_returns_the_steps_and_moves_no_money():
    s = town(4)
    accounts = {a.id: a.balance for a in s.ledger.accounts.values()}
    transfers = list(s.ledger.transfers)
    assert in_use.open(s) == PINNED[4][0]
    assert {a.id: a.balance for a in s.ledger.accounts.values()} == accounts and s.ledger.transfers == transfers
