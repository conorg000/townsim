"""The opening in use, Group 1: the employers' stances (docs/superpowers/plans/2026-12-08-in-use.md, Task 1.1)."""

from __future__ import annotations

import functools
import pickle

import pytest

from townsim.town import facts, gen, in_use, lane_b, product, traits
from townsim.town.product import NEUTRAL_BANNED

FAMILIES = ["a", "b", "c", "d"]
SEEDS = range(1, 12)

# The encouraging organisation on seeds 1-11 (seeds 1, 8 and 9: the outside employer has a rule, so the first
# shop with none).
ENCOURAGER = {1: "org10", 2: "org1", 3: "org1", 4: "org1", 5: "org1", 6: "org1", 7: "org1", 8: "org10", 9: "org10",
              10: "org1", 11: "org1"}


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
    assert found == ENCOURAGER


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
