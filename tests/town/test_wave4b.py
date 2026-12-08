"""Wave 4, Part B and C1: who acts first, and what people attend to (B1 to B5), and everyday spending of ordinary size
(C1). Each test was written before the code it tests, from what the reader of run u3d-base found (seed 3)."""

from __future__ import annotations

from town.test_in_use import opened
from town.test_in_use_runs import scripted
from townsim.town import bills, loop, product, views
from townsim.town.entities import Message
from townsim.town.replies import Keys


def _page(s, pid):
    return "\n".join(m["content"] for m in views.view(s, pid)[0])


def _inst(s, client):
    return next(i for i in s.all("instances") if i.client == client)


def _next_day(s):
    loop.close(s)


# --- B1: the assistant's daily run is in the morning ---------------------------------------------------------------

def test_b1_with_lane_b_the_assistants_run_after_the_routine_and_the_desks_and_before_anyone_is_shown_their_day(
        monkeypatch):
    from townsim.town import desks, seat, talk
    order = []
    real = {"desks": desks.answer_day, "seat": seat.run_seat, "view": views.view, "talk": talk.hold}
    monkeypatch.setattr(desks, "answer_day", lambda *a, **k: (order.append("desks"), real["desks"](*a, **k))[1])
    monkeypatch.setattr(seat, "run_seat", lambda *a, **k: (order.append("seat"), real["seat"](*a, **k))[1])
    monkeypatch.setattr(views, "view", lambda *a, **k: (order.append("view"), real["view"](*a, **k))[1])
    monkeypatch.setattr(talk, "hold", lambda *a, **k: (order.append("talk"), real["talk"](*a, **k))[1])
    s = opened(3)
    report = loop.run_day(s, scripted(), Keys("t"))
    assert order.index("desks") < order.index("seat") < order.index("view"), order
    assert report.seat and all(t.day == 0 for t in report.seat)


def test_b1_the_run_header_says_seven_in_the_morning_and_the_system_text_says_when_runs_come():
    from townsim.town import awareness, seat_texts
    s = opened(3)
    inst = _inst(s, "h1")
    first = seat_texts.morning(s, inst)[0].split("\n")[0]
    assert first.startswith("Run: daily · ") and ", 7:00 am · trigger: " in first, first
    assert awareness.header_record(s, inst)["run"]["time"] == "07:00"
    system = seat_texts.system_text(s, inst)
    assert "at the end of the day." not in system.split("How runs work:")[1].split("\n")[1]
    assert "There is one such run a day, in the morning." in system


def test_b1_a_bill_that_comes_in_the_morning_is_in_the_assistants_run_that_morning_and_paid_before_its_client_acts():
    s = opened(3)
    inst = _inst(s, "h1")
    bg = next(b for b in s.all("billings") if b.account == "h1" and b.every and b.kind != "insurance")
    s.set("billings", bg.id, "routine:test", next=1)
    loop.close(s)                                   # day 0 ends untouched; the bill comes on the morning of day 1
    seen_pages = {}
    real = views.view

    def watch(store, pid):
        got = real(store, pid)
        seen_pages[pid] = "\n".join(m["content"] for m in got[0])
        return got
    import pytest
    mp = pytest.MonkeyPatch()
    mp.setattr(views, "view", watch)
    try:
        report = loop.run_day(s, scripted(), Keys("t"))
    finally:
        mp.undo()
    b = next(x for x in s.all("bills") if x.billing == bg.id and x.issued == 1)
    turn = next(t for t in report.seat if t.instance == inst.id)
    assert b.ref in turn.morning
    assert b.status == "paid" and b.paid_by == inst.id and b.paid_on == 1
    holder = bills.holder(s, "h1")
    assert holder in seen_pages and f"Bill {b.ref}" not in seen_pages[holder]


def test_b1_a_letter_to_the_assistant_is_answered_next_morning_and_the_client_sees_the_answer_that_day():
    s = opened(3)
    inst = _inst(s, "h1")
    by = product.subscription_of(s, "h1").by
    loop.close(s)
    s.add("messages", Message(s.new_id("msg", "op:test"), s.day, by, inst.id, "Has the water bill come?"), "op:test")
    loop.close(s)                                   # written on day 1; the run of day 2 answers it
    report = loop.run_day(s, scripted(), Keys("t"))
    turn = next(t for t in report.seat if t.instance == inst.id)
    assert "Has the water bill come?" in turn.morning
    answer = [m for m in s.where("messages", sender=inst.id) if m.day == 2 and m.to == by]
    assert answer and all(m.seen for m in answer)       # shown to the client that same day


def test_b1_a_new_subscriber_has_the_first_run_on_the_next_morning_with_account_created():
    from townsim.town import seat_texts
    s = opened(3)
    h = next(h.id for h in s.all("households") if product.subscription_of(s, h.id) is None)
    who = next(p for p in s.all("people") if p.household == h and p.age >= 18)
    product.subscribe(s, who.id, h, "", "op:test")
    inst = _inst(s, h)
    loop.close(s)
    report = loop.run_day(s, scripted(), Keys("t"))
    turn = next((t for t in report.seat if t.instance == inst.id), None)
    assert turn is not None and "trigger: account_created" in turn.morning.split("\n")[0]
    assert seat_texts.triggers(s, s.get("instances", inst.id), []) != ["account_created"]


def test_b1_without_lane_b_the_seat_still_runs_after_the_talks():
    from townsim.town.seat_texts import RUN_TIME
    assert RUN_TIME == "6:00 pm"
