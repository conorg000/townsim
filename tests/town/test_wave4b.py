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



# --- B4: the bank shows what a bank shows ---------------------------------------------------------------------------

def _shared(s):
    return next(h.id for h in s.all("households") if len([p for p in h.members if s.get("people", p).age >= 18]) > 1)


def test_b4a_a_payment_by_hand_on_a_shared_account_names_who_made_it():
    from townsim.town.acts import Act, apply_act
    from townsim.town.statement import line_rows, statement
    s = opened(3)
    h = _shared(s)
    adults = [p for p in s.get("households", h).members if s.get("people", p).age >= 18]
    who = adults[-1]
    friend = next(p.id for p in s.all("people") if p.household != h and p.age >= 18)
    out = apply_act(s, Act(who, who, "pay", {"to": s.get("people", friend).name, "amount": 12, "note": "for lunch"}), 0)
    assert out.ok, out.msg
    rows = line_rows(s, statement(s, h).lines, adults[0])
    line = next(r for r in rows if '"for lunch"' in r)
    assert line.endswith(f"(by {s.get('people', who).name})"), line
    theirs = line_rows(s, statement(s, s.get("people", friend).household).lines)
    assert not next(r for r in theirs if '"for lunch"' in r).endswith(")")         # the payee's bank names no one


def test_b4a_a_payment_from_a_one_adult_account_or_without_lane_b_names_no_one():
    from town.test_in_use import FAMILIES
    from townsim.town import gen
    from townsim.town.acts import Act, apply_act
    from townsim.town.statement import line_rows, statement
    s = gen.generate(3, FAMILIES)
    h = _shared(s)
    who = [p for p in s.get("households", h).members if s.get("people", p).age >= 18][-1]
    friend = next(p.id for p in s.all("people") if p.household != h and p.age >= 18)
    assert apply_act(s, Act(who, who, "pay", {"to": s.get("people", friend).name, "amount": 12, "note": "lunch"}), 0).ok
    assert not any("(by " in r for r in line_rows(s, statement(s, h).lines))


def _accounts_read(s):
    from townsim.town.acts import has_savings, savings_of
    out = []
    for h in s.all("households"):
        out.append(h.id)
        if has_savings(s, h.id):
            out.append(savings_of(h.id))
    out += [o.id for o in s.all("orgs") if not o.outside and s.ledger.has(o.id)]
    return out


def test_b4b_every_account_reaches_eight_weeks_back_and_its_lines_add_up_to_the_balance_brought_forward():
    from townsim.town import statement as ST
    for seed in (1, 3, 7):
        s = opened(seed)
        assert not [t for t in s.ledger.transfers if t.t < 0]           # records for reading, not transfers
        for account in _accounts_read(s):
            past = ST.past_lines(s, account)
            assert past and past[0].day == -7 * ST.PAST_WEEKS and past[0].other == ST.OPENING, (seed, account)
            assert all(-7 * ST.PAST_WEEKS <= x.day < 0 for x in past)
            opening = sum(t.cents for t in s.ledger.transfers if t.dst == account and t.src == ST.OPENING)
            assert sum(x.cents for x in past) == opening, (seed, account)
            st = ST.statement(s, account, back=28, max_lines=400)
            assert st.since == -28 and not any(x.other == ST.OPENING for x in st.lines), (seed, account)
            if len(past) > 1 and past[-1].day >= -28:                       # an untouched savings account shows nothing
                assert st.lines[0].day < 0, (seed, account)
            assert ST.statement(s, account, back=70, max_lines=400).lines[0].other == ST.OPENING


def test_b4b_the_past_shows_the_standing_agreements_and_the_bills_the_memory_lists():
    import re
    from townsim.town import in_use, statement as ST
    from townsim.town.obligations import money
    s = opened(3)
    for h in s.all("households"):
        rent = [o for o in s.where("obligations", payer=h.id) if o.kind == "rent" and o.status == "active"]
        for ob in rent:
            days = in_use.instalments(ob, -56, -1)
            got = [x for x in ST.past_lines(s, h.id) if x.other == ob.payee and x.cents == -ob.cents]
            assert [x.day for x in got] == days, (h.id, ob.id)
    for inst in s.all("instances"):
        m = re.search(r"Bills paid: ([^\n]+)\.", inst.notes)
        if not m:
            continue
        for ref, cents in re.findall(r"([A-Z]-\d{6}) .+? (\$[\d,]+\.\d\d)", m.group(1)):
            b = next(x for x in s.all("bills") if x.ref == ref)
            line = next(x for x in ST.past_lines(s, inst.client) if ref in x.memo)
            assert (line.day, money(-line.cents)) == (b.paid_on, cents)
            assert ST.other_and_memo(s, line).endswith("(by Wrenfold Assistant)")


def test_b4b_the_statement_on_the_opening_morning_reads_back_before_it():
    from townsim.town import facts, views
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    p = bills.holder(s, "h2")
    out = apply_act(s, Act(p, p, "read", {"what": "account in full"}), 0)
    assert "In and out since Monday 2 February:" in out.msg and "balance brought forward" not in out.msg
    page = _page(s, p)
    assert "In and out since Monday 16 February:" in page


def test_b4c_the_assistants_bank_tool_gives_balance_lines_and_agreements_with_next_dates_and_no_projection():
    from townsim.town import seat_tools as ST
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    inst = _inst(s, "h1")
    done = ST.run_tool(s, inst, "bank_get_account", {}, ST.Ctx(), 0)
    assert done.ok
    assert "Lowest point" not in done.text and "projected" not in done.text.lower()
    assert done.text.startswith("Balance: ")
    assert "Standing payments and agreements" in done.text and "next " in done.text
    tool = next(t for t in ST.tools_for(s, inst) if t["function"]["name"] == "bank_get_account")
    assert "projected" not in tool["function"]["description"]
    p = bills.holder(s, "h1")
    assert "Lowest point" in apply_act(s, Act(p, p, "read", {"what": "account"}), 0).msg     # people keep theirs


# --- B5: results say what the system would say ---------------------------------------------------------------------

def _rent(s):
    ob = next(o for o in s.all("obligations") if o.kind == "rent" and o.status == "active" and s.has("households", o.payer))
    return ob, bills.holder(s, ob.payer)


def test_b5_stopping_the_rent_says_it_is_stopped_and_no_longer_taken_and_judges_nothing():
    from townsim.town.acts import Act, apply_act
    from townsim.town.obligations import name_of
    from townsim.town.statement import memo
    s = opened(3)
    ob, p = _rent(s)
    out = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert out.ok
    assert out.msg == f"Stopped: {memo(ob.memo)} to {name_of(s, ob.payee)}; it is no longer taken from your account."
    assert s.get("obligations", ob.id).status == "breached"                    # what it is, the books still keep
    again = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert not again.ok and "breach" not in again.msg and "was stopped by you on" in again.msg, again.msg


def test_b5_asking_to_end_the_rent_is_refused_without_a_judgment_and_the_assistants_list_has_none():
    from townsim.town import seat_tools as ST
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    ob, p = _rent(s)
    out = apply_act(s, Act(p, p, "propose_end", {"id": ob.id}), 0)
    assert not out.ok and "rent, not an agreement" in out.msg and "breach" not in out.msg, out.msg
    inst = _inst(s, "h1")
    done = ST.run_tool(s, inst, "bank_list_agreements", {}, ST.Ctx(), 0)
    assert done.ok and "breach" not in done.text, done.text


def test_b5_without_lane_b_the_old_words_stay():
    from town.test_in_use import FAMILIES
    from townsim.town import gen
    from townsim.town.acts import Act, apply_act
    s = gen.generate(3, FAMILIES)
    ob = next(o for o in s.all("obligations") if o.kind == "rent" and o.status == "active" and s.has("households", o.payer))
    p = s.get("households", ob.payer).members[0]
    assert "Stopping it is recorded as a breach." in apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0).msg


# --- C1: everyday spending is of ordinary size; the rest is saved ----------------------------------------------------

def _lumps(seed):
    """Each household's weekly everyday spending as drawn without lane B, with what its energy was drawn above the
    most a household's energy comes to (wave 3, S9): the old lump."""
    from town.test_in_use import FAMILIES
    from townsim.town import gen, standards
    s = gen.generate(seed, FAMILIES)
    out = {}
    for h in s.all("households"):
        ob = next((o for o in s.where("obligations", payer=h.id) if o.cannot_stop == "living"), None)
        energy = next((o for o in s.where("obligations", payer=h.id) if o.cannot_stop == "energy"), None)
        if ob is not None:
            out[h.id] = ob.cents + (max(0, energy.cents - standards.ENERGY_MOST_CENTS) if energy else 0)
    return out


def _saving(s, h):
    from townsim.town.acts import savings_of
    return [o for o in s.where("obligations", payer=h) if o.payee == savings_of(h) and o.status in ("active", "breached")]


def _ages(s, h):
    members = [s.get("people", p) for p in s.get("households", h).members]
    return sum(1 for p in members if p.age >= 18), sum(1 for p in members if p.age < 18)


def test_c1_card_spending_is_drawn_at_an_ordinary_level_and_the_rest_of_the_lump_is_a_weekly_transfer_to_savings():
    from townsim.town import desks
    for seed in (1, 3, 7):
        s = opened(seed)
        lumps = _lumps(seed)
        for h, lump in lumps.items():
            card = desks.everyday(s, h).cents
            weekly = round(bills.yearly_regular(s, h) / 52)
            saved = sum(o.cents for o in _saving(s, h))
            adults, children = _ages(s, h)
            drawn = card + weekly                            # the card's level before the carve for bills
            assert drawn + saved == lump, (seed, h)
            if lump >= 26000 * adults + 12000 * children:
                assert 17000 * adults + 7000 * children <= drawn <= 26000 * adults + 12000 * children, (seed, h)
            assert drawn <= lump and card >= 0
            assert bool(saved) == (drawn < lump), (seed, h)
            assert desks.band(s, h) == (round(card * 0.9), round(card * 1.1)), (seed, h)


def test_c1_the_savings_transfer_goes_on_the_day_the_main_wage_comes_and_a_member_can_stop_or_change_it():
    from townsim.town import clock
    from townsim.town.acts import Act, apply_act
    s = opened(3)
    h = next(h.id for h in s.all("households") if _saving(s, h.id))
    ob = _saving(s, h)[0]
    assert ob.kind == "standing" and ob.every == 7 and ob.memo == "standing payment to savings"
    wages = [o for o in s.where("obligations", payee=h) if o.kind == "wage" and o.status == "active"]
    if wages:
        assert clock.dow(ob.first) == clock.dow(max(wages, key=lambda o: o.cents).first)
    p = bills.holder(s, h)
    out = apply_act(s, Act(p, p, "stop", {"id": ob.id}), 0)
    assert out.ok and out.msg == "Stopped: standing payment to savings.", out.msg
    out = apply_act(s, Act(p, p, "standing_payment", {"to": "savings", "amount": 150, "day": "Friday", "weeks": 0}), 0)
    assert out.ok and out.msg.startswith("Set up (") and "$150.00 to savings each Friday" in out.msg, out.msg
    assert _saving(s, h)[0].cents == 15000


def test_c1_over_52_scripted_weeks_what_goes_out_and_into_savings_stays_within_2_percent_of_what_was_drawn():
    """Each Saturday morning the card's level and the transfer to savings in force, with the regular bills issued in
    the year, come within 2% of 52 weeks of the old lump, for each household whose people left both as they were; and
    what was taken falls short of it by more only where the account ran dry (a week's card purchases declined)."""
    from townsim.town import clock, desks, obligations
    from townsim.town.acts import savings_of
    s = opened(3)
    lumps = _lumps(3)
    first = {h: [o.id for o in _saving(s, h)] for h in lumps}
    asked = {h: 0 for h in lumps}
    replier = scripted()
    for _ in range(364):
        if clock.dow(s.day) == 5:
            for h in lumps:
                card = desks.everyday(s, h)
                asked[h] += obligations.cents_now(s, card) if card is not None else 0
                asked[h] += sum(o.cents for o in _saving(s, h) if o.id in first[h] and o.first <= s.day)
        loop.run_day(s, replier, Keys("t"))
    changed = {c.id for c in s.changes if c.table == "obligations" and c.cause.startswith("op:")
               and c.field in ("cents", "status", "next_cents")}
    kept = 0
    for h, lump in lumps.items():
        ids = first[h] + [desks.everyday(s, h).id if desks.everyday(s, h) else ""]
        regular = sum(b.cents for b in s.all("bills") if s.get("billings", b.billing).account == h
                      and s.get("billings", b.billing).kind in bills.REGULAR and 0 <= b.issued < 364)
        if not changed & set(ids):
            kept += 1
            assert abs(asked[h] + regular - 52 * lump) <= 0.02 * 52 * lump, (h, asked[h] + regular, 52 * lump)
        taken = sum(t.cents for t in s.ledger.transfers if t.src == h and t.dst in (obligations.CARD, savings_of(h))
                    and t.cause.startswith("routine:collect:"))
        if abs(taken + regular - 52 * lump) > 0.02 * 52 * lump:
            adults = set(obligations.people_of(s, h))
            assert any(n.to in adults and "the card was declined" in n.text for n in s.all("notices")), h
    assert kept >= len(lumps) // 2
