"""The narrator probe and the desk probe, with scripted stand-ins."""

import json

from townsim.town import desk_probe, narrator_probe as npb, outside_script
from townsim.town.replies import ScriptedReplier


def test_narrator_probe_rows_with_scripted_replier():
    store = npb.morning(1)
    st = npb.statements(store)
    assert len(st) == 26 and not any("{" in x["text"] for x in st)
    names = npb.roles(store)
    assert any(names["shop1"] in x["text"] for x in st) and any(names["neighbour"] in x["text"] for x in st)
    rows = npb.run(store, ScriptedReplier(outside_script.reply), st)
    assert len(rows) == 26 and all(r.parsed and r.valid == [True, True] for r in rows), [r for r in rows if not r.parsed]
    by = {r.text: r for r in rows}
    assert by["Advertise the shop with leaflets and a sign."].entries[0]["attribute"] == "visibility"
    assert by["Advertise the shop with leaflets and a sign."].status in ("scheduled", "no_funds")
    assert by[st[12]["text"]].group == "lane_a" and by[st[12]["text"]].status == "redirected"     # "Pay ..."
    assert by["Make things better around here."].status == "needs_detail"
    g = npb.gates(rows)
    assert g["parse"] == 1.0 and g["valid"] == 1.0 and g["agreement"] == 1.0 and g["lane_a"] == 1
    assert g["to_reader"] == 4 and g["over_claim"] == 4
    text = npb.table(rows)
    assert "gates (read, not enforced)" in text
    json.dumps(npb.kept(rows, {"probe": "narrator"}))
    assert store.all("tasks") == []                              # each statement on its own copy


def test_desk_probe_rows_with_scripted_replier():
    store = desk_probe.morning(1)
    before = sum(a.balance for a in store.ledger.accounts.values())
    rows = desk_probe.run(store, ScriptedReplier(outside_script.reply))
    assert len(rows) == 9 and not [r for r in rows if r.error]          # no everyday-spending desk (wave 2, A7)
    assert {r.kind for r in rows} == {"agency", "supplier", "investor"}
    over = rows[6]
    assert over.letter.startswith("Please give the shop a 20%") and json.loads(over.asked)["percent"] == 10
    assert over.result.startswith("applied: 0% to ") and "(asked 10, most 0)" in over.result
    assert all(r.wording == [] for r in rows) and all("Account note" not in r.email for r in rows)   # wave 4, A5
    assert all(("For your records: " in r.email) == (r.kind == "investor") for r in rows)
    assert sum(a.balance for a in store.ledger.accounts.values()) == before
    assert "applied" in desk_probe.table(rows)


def test_probe_spend_reaches_the_cap_and_the_last_lines():
    from townsim.town.replies import Reply

    class Costly(ScriptedReplier):
        def ask(self, key, messages):
            return Reply(text=self.fn(key, messages), cost=0.001)
    store = npb.morning(1)
    st = npb.statements(store)[:3]
    spent = [0.0]
    rows = npb.run(store, Costly(outside_script.reply), st, spent=spent)
    assert abs(spent[0] - 0.009) < 1e-9 and abs(sum(r.cost for r in rows) - 0.009) < 1e-9
    lines = npb.table(rows).splitlines()
    assert lines[-1] == "spent $0.0090 on 3 rows" and lines[-2].startswith("gates met: ")
    assert "rulings" in npb.kept(rows, {})["rows"][0] and len(rows[0].rulings) == 2
