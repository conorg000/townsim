"""Wave 2, Part A: repairs after the first in-use run (u3-base). Each test reproduces what the run showed."""

from __future__ import annotations


from town.test_in_use import opened
from townsim.town import connections
from townsim.town import seat_tools as ST


def _shop(s):
    inst = next(i for i in s.all("instances") if s.has("orgs", i.client) and connections.connection_on(
        s, i.id, f"ordering:{i.client}") is not None)
    return inst, connections.connection_on(s, inst.id, f"ordering:{inst.client}")


def _order(s, inst, units):
    supplier = s.get("orgs", s.all("suppliers")[0].org).name
    return ST.run_tool(s, inst, "ordering_place_order", {"supplier": supplier, "quantity": units}, ST.Ctx(), 0)


# --- A1: a replacement order releases the one it replaces ------------------------------------------------------------

def test_a_replacement_order_is_not_counted_against_the_order_it_replaces():
    s = opened(3)
    inst, cn = _shop(s)
    assert cn.scope == "limit" and cn.weekly_cents == 225000
    assert _order(s, inst, 240).ok
    assert connections.used(s, cn, s.day) == 240 * 700
    out = _order(s, inst, 280)                     # u3-base day 6: refused with the 240 counted as well
    assert out.ok, out.text
    assert connections.used(s, cn, s.day) == 280 * 700
    assert not _order(s, inst, 330).ok             # still a limit: 330 at $7.00 is $2,310.00
    assert _order(s, inst, 0).ok                   # ending the order releases it
    assert connections.used(s, cn, s.day) == 0
