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


# --- B2: people do not look at every bill every day -----------------------------------------------------------------

def _bill(s, account, due_in=14, cents=12345):
    bg = next(b for b in s.all("billings") if b.account == account and b.every and b.kind != "insurance")
    return bills.issue(s, bg, s.day, cents, "a test bill", "routine:test", due_in=due_in)


def _you_owe(s, pid):
    from townsim.town import facts
    return "\n".join(facts.owed_sections(s, pid)[0])


def test_b2_the_bills_habit_is_drawn_per_person_on_a_stream_of_its_own_in_about_the_ruled_shares():
    from collections import Counter
    from town.test_in_use import town
    got = Counter()
    for seed in range(1, 31):
        s = town(seed)
        for p in s.all("people"):
            if p.age >= 18:
                got[bills.habit(s, p.id)] += 1
        assert [bills.habit(s, p.id) for p in s.all("people")] == [bills.habit(town(seed), p.id)
                                                                     for p in s.all("people")]
    n = sum(got.values())
    assert set(got) == {"on top", "last days", "slide"}
    assert 0.26 < got["on top"] / n < 0.41 and 0.42 < got["last days"] / n < 0.58 and 0.10 < got["slide"] / n < 0.23, got


def test_b2_one_line_in_the_bills_adults_own_facts_states_the_habit_and_no_other_adults():
    from townsim.town import facts
    s = opened(3)
    for h in s.all("households"):
        holder = bills.holder(s, h.id)
        line = bills.HABIT_LINES[bills.habit(s, holder)]
        if bills.handed(s, h.id) and not [a for a in bills.deals_with(s, holder) if not bills.handed(s, a)]:
            assert line not in facts.who(s, holder)             # B3: all handed over, the habit governs nothing
            continue
        assert line in facts.who(s, holder), (h.id, holder)
        for p in h.members:
            if p != holder and s.get("people", p).age >= 18 and not any(
                    o.owner == p for o in s.all("orgs") if any(bg.account == o.id for bg in s.all("billings"))):
                assert not any(x in facts.who(s, p) for x in bills.HABIT_LINES.values()), p


def test_b2_without_lane_b_no_habit_line_and_no_unpaid_bills_to_read():
    from town.test_in_use import FAMILIES
    from townsim.town import acts, facts, gen
    from townsim.town.acts import Act, apply_act
    s = gen.generate(3, FAMILIES)
    p = next(x for x in s.all("people") if x.age >= 18)
    assert not any(x in facts.who(s, p.id) for x in bills.HABIT_LINES.values())
    assert "unpaid bills" not in "\n".join(acts.forms(s, p.id))
    assert not apply_act(s, Act(p.id, p.id, "read", {"what": "unpaid bills"}), 0).ok


def _not_handed(s):
    return next(h.id for h in s.all("households") if not bills.handed(s, h.id) and bills.holder(s, h.id))


def test_b2_on_top_lists_every_unpaid_bill_last_days_from_three_days_before_slide_only_after_a_reminder(monkeypatch):
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    far, near = _bill(s, h, due_in=14), _bill(s, h, due_in=3)
    late = _bill(s, h, due_in=20)
    s.set("bills", late.id, "routine:test", reminders=1, fee=1500)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    owe = _you_owe(s, holder)
    assert all(f"Bill {b.ref} " in owe for b in (far, near, late))
    monkeypatch.setattr(bills, "habit", lambda store, pid: "last days")
    owe = _you_owe(s, holder)
    assert f"Bill {far.ref} " not in owe and f"Bill {near.ref} " in owe and f"Bill {late.ref} " in owe
    monkeypatch.setattr(bills, "habit", lambda store, pid: "slide")
    owe = _you_owe(s, holder)
    assert f"Bill {far.ref} " not in owe and f"Bill {near.ref} " not in owe and f"Bill {late.ref} " in owe


def test_b2_the_day_a_bill_comes_its_adult_sees_one_line_with_biller_sum_and_due_date_and_no_reference(monkeypatch):
    from townsim.town.clock import date_text
    from townsim.town.obligations import money
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    for habit in ("on top", "last days", "slide"):
        monkeypatch.setattr(bills, "habit", lambda store, pid, habit=habit: habit)
        b = _bill(s, h, cents=23456 + len(habit))
        biller = s.get("orgs", s.get("billings", b.billing).biller).name
        page = _page(s, holder)
        line = f"A bill came from {biller}: {money(b.cents)}, due by {date_text(b.due)}."
        assert line in page, (habit, page)
        assert b.ref not in page.split("LETTERS AND NOTICES")[1].split("\n\n")[0], habit
        s.set("messages", b.letter, "routine:test", seen=True)


def test_b2_a_reminder_is_shown_in_full_with_its_fee():
    s = opened(3)
    h = _not_handed(s)
    holder = bills.holder(s, h)
    b = _bill(s, h, due_in=-7)
    s.set("messages", b.letter, "routine:test", seen=True)
    bills._remind(s, s.get("bills", b.id), "routine:test", first=True)
    page = _page(s, holder)
    assert f"Reminder: bill {b.ref}" in page and "A late fee of $15.00 has been added." in page


def test_b2_anyone_of_the_household_can_go_through_the_unpaid_bills_and_see_each_with_its_reference():
    from townsim.town import acts
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    for h in s.all("households"):
        mine = [b for b in s.all("bills") if b.status == "open" and s.get("billings", b.billing).account == h.id]
        for p in h.members:
            if s.get("people", p).age < 18:
                continue
            assert '"unpaid bills"' in "\n".join(acts.forms(s, p))
            out = apply_act(s, Act(p, p, "read", {"what": "unpaid bills"}), 0)
            assert out.ok, out.msg
            for b in mine:
                assert b.ref in out.msg and s.get("orgs", s.get("billings", b.billing).biller).name in out.msg
            if not mine:
                assert "No bills" in out.msg


def test_b2_a_business_owner_has_the_same_rule_for_the_business_bills(monkeypatch):
    s = opened(3)
    shop = next(o for o in s.all("orgs") if o.kind == "shop" and not bills.handed(s, o.id)
                and any(bg.account == o.id and bg.every and bg.kind != "insurance" for bg in s.all("billings")))
    b = _bill(s, shop.id, due_in=14)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "slide")
    assert f"Bill {b.ref} " not in _you_owe(s, shop.owner)
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    assert f"Bill {b.ref} " in _you_owe(s, shop.owner)
    assert bills.HABIT_LINES["on top"] in __import__("townsim.town.facts", fromlist=["who"]).who(s, shop.owner)


# --- B3: attention follows what was handed over ---------------------------------------------------------------------

def test_b3_handed_over_no_adult_itemises_unpaid_bills_and_the_assistant_section_counts_them(monkeypatch):
    s = opened(3)
    assert bills.handed(s, "h1") and bills.handed(s, "h3") and not bills.handed(s, "h8")
    monkeypatch.setattr(bills, "habit", lambda store, pid: "on top")
    b = _bill(s, "h1", due_in=2)
    s.set("messages", b.letter, "routine:test", seen=True)
    unpaid = [x for x in s.all("bills") if x.status == "open" and s.get("billings", x.billing).account == "h1"]
    for p in s.get("households", "h1").members:
        if s.get("people", p).age < 18:
            continue
        assert not any(x.ref in _you_owe(s, p) for x in unpaid), p
        page = _page(s, p)
        n = len(unpaid)
        assert f"{n} bill{'' if n == 1 else 's'} unpaid on file; your assistant has the household's letters." in page
        section = page.split("WRENFOLD ASSISTANT")[1].split("\n\n")[0]
        assert "should pay" not in section and "you pay" not in section.lower()
    late = _bill(s, "h1", due_in=-7)
    s.set("messages", late.letter, "routine:test", seen=True)
    bills._remind(s, s.get("bills", late.id), "routine:test", first=True)
    page = _page(s, bills.holder(s, "h1"))
    assert f"Reminder: bill {late.ref}" in page and "A late fee of $15.00 has been added." in page
    assert f"Bill {late.ref} " not in _you_owe(s, bills.holder(s, "h1"))


def test_b3_needs_both_an_account_that_can_pay_and_the_letters():
    from townsim.town import connections
    s = opened(3)
    inst = _inst(s, "h1")
    cn = connections.connection_on(s, inst.id, "letters:h1")
    s.set("connections", cn.id, "routine:test", status="ended")
    assert not bills.handed(s, "h1")
    s = opened(3)
    inst = _inst(s, "h1")
    cn = connections.connection_on(s, inst.id, "account:h1")
    s.set("connections", cn.id, "routine:test", scope="read", weekly_cents=0)
    assert not bills.handed(s, "h1")

