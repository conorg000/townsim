"""Wave 4, Part A: records (A1 to A9). Each test was written before the code it tests, from what the reader of run
u3d-base found (seed 3): the engine's own records and text started disputes nobody in the town caused."""

from __future__ import annotations

import re

import pytest

from town.test_in_use import opened
from townsim.town import jobs, obligations
from townsim.town.acts import Act, apply_act
from townsim.town.obligations import money


def _do(s, actor, op, **args):
    return apply_act(s, Act(actor, actor, op, args), 0)


def _notices(s, pid, since=0):
    return [n.text for n in s.all("notices") if n.to == pid and n.day >= since]


# --- A1: a payment by hand counts toward the right thing ------------------------------------------------------------

def _two_wages(s):
    """Seed 3: Lisa Nolan (p7) runs Oak Street Grocery (org12), which pays her own wage (ob8) to the Nolan household;
    Aaron Nolan (p9), of the same household, starts there at $230 a week, paid on the same Fridays."""
    jid = jobs.start(s, "p9", "org12", 23000, 10.0, 4, "routine:test")
    return s.get("jobs", jid).wage_ob


def test_a1_a_payment_to_the_person_whose_wage_it_is_counts_toward_their_wage_not_the_other():
    s = opened(3)
    aaron = _two_wages(s)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Aaron Nolan", "amount": 230,
                                 "note": "Back pay for wages stopped 31 March"})
    assert out.ok, out.msg
    lisa = s.where("dues", obligation="ob8")
    assert not any(d.paid for d in lisa), lisa
    assert sum(d.paid for d in s.where("dues", obligation=aaron)) == 23000
    assert "wages from Oak Street Grocery" in out.msg and "not counted" not in out.msg


def test_a1_a_payment_whose_note_names_the_person_counts_toward_their_wage():
    s = opened(3)
    aaron = _two_wages(s)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Nolan household", "amount": 100,
                                 "note": "part of Aaron's wages"})
    assert out.ok, out.msg
    assert not any(d.paid for d in s.where("dues", obligation="ob8"))
    assert sum(d.paid for d in s.where("dues", obligation=aaron)) == 10000


def test_a1_a_payment_naming_neither_counts_toward_none_when_two_could_fit_and_both_sides_are_told():
    s = opened(3)
    aaron = _two_wages(s)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Nolan household", "amount": 100,
                                 "note": "back pay"})
    assert out.ok, out.msg
    assert not any(d.paid for d in s.where("dues", obligation="ob8") + s.where("dues", obligation=aaron))
    assert "not counted toward anything owed" in out.msg and "ob8" in out.msg and aaron in out.msg, out.msg
    told = [t for p in ("p8", "p9") for t in _notices(s, p) if "$100.00" in t]
    assert len(told) == 2 and all("not counted toward" in t for t in told), told


def test_a1_a_payment_of_exactly_one_of_the_sums_owed_counts_toward_that_one():
    s = opened(3)
    aaron = _two_wages(s)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Nolan household", "amount": 230,
                                 "note": "back pay"})
    assert out.ok, out.msg
    assert not any(d.paid for d in s.where("dues", obligation="ob8"))
    assert sum(d.paid for d in s.where("dues", obligation=aaron)) == 23000


def test_a1_one_agreement_between_them_is_counted_as_before():
    s = opened(3)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Nolan household", "amount": 100,
                                 "note": "back pay"})
    assert out.ok, out.msg
    assert sum(d.paid for d in s.where("dues", obligation="ob8")) == 10000


# --- A2: a stopped agreement stops ----------------------------------------------------------------------------------

def _days(s, n):
    from townsim.town import loop
    for _ in range(n):
        loop.close(s)
        loop.routine(s)


def test_a2_corrected_an_agreement_whose_payment_is_stopped_still_falls_due_and_shows_overdue_on_both_sides():
    """Seed 3: the Fosters pay back Lisa Nolan $10 every Monday (ob52). Kristen Foster stops the bank payment after
    the opening morning's $10 is taken. Stopping it at the bank ends nothing (A2 corrected): the next two Mondays fall
    due, the bank takes neither, and both pages show $20.00 overdue, with whose stop it was."""
    from townsim.town import facts, loop, views
    s = opened(3)
    loop.routine(s)
    out = _do(s, "p3", "stop", id="ob52")
    assert out.ok, out.msg
    _days(s, 15)
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob52")] == [(0, "paid"), (7, "arrears"),
                                                                                (14, "arrears")]
    assert s.get("obligations", "ob52").status == "breached" and facts.arrears(s, "ob52") == (2000, 7)
    from townsim.town import seat_ids
    shown = seat_ids.display(s, "ob52")
    for pid in ("p3", "p7"):
        page = "\n".join(m["content"] for m in views.view(s, pid)[0])
        lines = [x for x in page.split("\n") if shown in x or re.search(r"\bob52\b", x)]     # as pages show it (M8)
        assert any("$20.00 overdue since Monday 9 March" in x for x in lines), lines
        assert not any("breach" in x.lower() for x in lines), lines
    lisa = "\n".join(facts.owed_sections(s, "p7")[1])
    assert "its bank payment was stopped by the Foster household on Monday 2 March" in lisa, lisa


def test_a2_corrected_a_payment_after_the_stop_naming_it_counts_toward_the_oldest_unpaid_instalment():
    from townsim.town import loop
    s = opened(3)
    loop.routine(s)
    _do(s, "p3", "stop", id="ob52")
    _days(s, 7)
    out = _do(s, "p3", "pay", to="Lisa Nolan", amount=10, **{"for": "ob52"})
    assert out.ok, out.msg
    assert "counted toward paying back Lisa Nolan due Monday 9 March" in out.msg, out.msg
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob52")] == [(0, "paid"), (7, "paid")]


def test_a2_corrected_what_falls_due_after_the_stop_is_never_taken_by_itself():
    """Stopped on the opening morning before its $10 was taken: that $10 and each Monday's after it are owed, none
    taken by the bank; a payment naming it pays the oldest."""
    s = opened(3)
    _do(s, "p3", "stop", id="ob52")
    _days(s, 14)
    dues = {d.day: d.status for d in s.where("dues", obligation="ob52")}
    assert dues == {0: "arrears", 7: "arrears", 14: "arrears"}, dues
    out = _do(s, "p3", "pay", to="Lisa Nolan", amount=10, **{"for": "ob52"})
    assert "counted toward paying back Lisa Nolan due Monday 2 March" in out.msg, out.msg


# --- A3: a request tied to an agreement cannot ask more than is owed on it -------------------------------------------

# Seed 3: the Nolan household's $24 fee. It was ob58 in the one-week run; re-pinned in wave 4, D6, where the Fosters (h1)
# and the Meyers (h4) put by what their card would not spend, so two more savings agreements (ob54, ob56) come first.
FEE = "ob60"

def test_a3_a_request_tied_to_a_fee_cannot_ask_more_than_is_owed_on_it_and_is_told_how_to_ask_untied():
    """Seed 3, rq58: Tara Meyer asked Lisa Nolan for $300 against the Nolan household's $24 fee (FEE at the opening).
    The refusal names the sum owed on it and how to ask for money that is not toward it."""
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="Please settle the $300 owing.", amount=300,
              **{"for": FEE})
    assert not out.ok
    assert "$24.00" in out.msg and FEE in out.msg and "at most" in out.msg, out.msg
    assert "without naming it" in out.msg, out.msg
    ok = _do(s, "p10", "request", to="Lisa Nolan", text="Please pay the fee.", amount=24, **{"for": FEE})
    assert ok.ok, ok.msg


def test_a3_the_payers_view_of_a_request_names_what_it_is_toward_and_the_account_it_would_be_paid_from():
    from townsim.town import views
    s = opened(3)
    out = _do(s, "p10", "request", to="Jason Nolan", text="Please pay the fee.", amount=24, **{"for": FEE})
    assert out.ok, out.msg
    page = "\n".join(m["content"] for m in views.view(s, "p8")[0])
    assert re.search(r"They ask you for \$24\.00 toward Wrenfold Assistant subscription \(\w+\), paid from the Nolan "
                     r"household account\.", page), page[-1500:]


def test_a3_accepting_pays_no_more_than_is_owed_on_it_then():
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="Please pay the fee.", amount=24, **{"for": FEE})
    rq = out.msg.split("(")[1].split(")")[0]
    _days(s, 7)                                                 # within the week of the fee (fix 1, I4)
    s.set("dues", obligations.ensure_due(s, FEE, 12, "routine:test").id, "routine:test", paid=1000)
    before = s.balance("h3")
    got = _do(s, "p7", "answer", request=rq, answer="accept")
    assert got.ok, got.msg
    assert before - s.balance("h3") == 1400, got.msg
    assert "$14.00" in got.msg and "not taken" in got.msg, got.msg


# --- A4: a plan's history stays true --------------------------------------------------------------------------------

def test_a4_the_plan_keeps_its_free_weeks_after_they_have_passed():
    """Seed 3, Oak Street Grocery (sub2): paid plan from day -95, its first four weeks free (to day -68). The u3d client
    record dropped the free month once it had passed, so three $100 fees read as four periods: "$400 implied"."""
    from townsim.town import plans
    from townsim.town.clock import date_text
    s = opened(3)
    sub = s.get("subscriptions", "sub2")
    assert plans.words(s, sub) == (f"paid plan since {date_text(-95)}: free until {date_text(-68)}, then $100.00 "
                                   f"every 4 weeks")


def test_a4_the_client_record_lists_the_fees_received_with_their_dates():
    from townsim.town import product
    from townsim.town.clock import date_text
    s = opened(3)
    line = product.client_line(s, product.launched(s), s.get("subscriptions", "sub2"))
    assert (f"fees received $300.00 ($100.00 on {date_text(-67)}, $100.00 on {date_text(-39)}, $100.00 on "
            f"{date_text(-11)})") in line, line


def test_a4_a_fee_paid_by_hand_is_a_fee_received_on_every_page_that_counts_them():
    """rq58: a fee paid on a request, not collected, was missing from the client record but not from the bank's."""
    from townsim.town import firm_money, in_use, product
    from townsim.town.clock import date_text
    s = opened(3)
    pr = product.launched(s)
    sub = s.get("subscriptions", "sub5")
    before = product.fees_received(s, pr)
    out = _do(s, "p10", "request", to="Jason Nolan", text="Please pay the fee.", amount=24, **{"for": FEE})
    rq = out.msg.split("(")[1].split(")")[0]
    _days(s, 7)                                                 # within the week of the fee (fix 1, I4)
    assert _do(s, "p8", "answer", request=rq, answer="accept").ok
    assert firm_money.fees_from(s, sub) == 2400
    assert product.fees_received(s, pr) == before + 2400
    assert product.fees_received(s, pr, 0) == 2400
    assert f"fees received $24.00 ($24.00 on {date_text(7)})" in product.client_line(s, pr, sub)
    assert f"{money(before + 2400)} in all" in in_use.client_records(s)
    from townsim.town import clock
    with clock.with_years():                        # the assistant's pages write years: the same day, not the due's
        assert firm_money.fee_receipts(s, sub) == [(7, 2400)]


# --- A5: a biller's desk keeps to its records and does what it says -------------------------------------------------

DENTIST, DENTAL = "org20", "Marrow Station Dental Practice"


class _Desk:
    """A scripted desk: answers every letter with `email` and `action`."""

    def __init__(self, email, action=None):
        self.email, self.action = email, action

    def __call__(self, key, messages):
        import json
        return json.dumps({"email": self.email, "action": self.action})


def _paid_twice(s):
    """Seed 3: the Nolans' dental bill D-350875 ($239.50) paid by Jason, then again by Aaron quoting it, so that the
    second is held as credit; then a $100.00 visit billed, which the credit covers (the u3d case, S-291473)."""
    from townsim.town import bills
    assert _do(s, "p8", "pay", **{"to": DENTAL, "amount": 239.50, "for": "D-350875"}).ok
    assert _do(s, "p9", "pay", **{"to": DENTAL, "amount": 239.50, "for": "D-350875"}).ok
    return bills.issue(s, s.get("billings", "bg42"), s.day, 10000, "check-up for Aaron Nolan", "routine:test")


def _answer(s, who, text, desk):
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    out = _do(s, who, "message", to=DENTAL, text=text)
    assert out.ok, out.msg
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(desk), Keys("t"))
    return [m for m in s.all("messages") if m.sender == DENTIST and m.to == who][-1].text


def test_a5_the_billers_records_show_payments_who_paid_credit_added_applied_and_refunded():
    from townsim.town import bills, desks
    s = opened(3)
    later = _paid_twice(s)
    text = "\n".join(bills.records(s, desks.desk_of(s, DENTIST), "p7"))
    assert "$239.50 from the Nolan household account, paid by Jason Nolan" in text, text
    assert "$239.50 from the Nolan household account, paid by Aaron Nolan" in text and "held as credit" in text, text
    assert f"$100.00 of it taken off {later.ref}" in text, text
    assert "credit held $139.50" in text, text


def test_a5_a_refund_of_credit_held_is_carried_out_and_stated_in_an_ordinary_sentence():
    s = opened(3)
    _paid_twice(s)
    before = s.balance("h3")
    got = _answer(s, "p7", "Please refund the credit on our account.",
                  _Desk("Thank you for your letter.\n\nCourtney Wolfe, Marrow Station Dental Practice",
                        {"action": "refund_credit"}))
    assert s.balance("h3") - before == 13950
    assert "Account note" not in got
    assert "We have refunded the credit of $139.50 to your account" in got, got
    assert got.index("refunded") < got.index("Courtney Wolfe"), got          # before the sign-off


def test_a5_a_letter_never_states_an_act_the_records_do_not_show():
    """u3d: "I am refunding the $419.50" over an account note saying nothing was changed; no credit was held."""
    s = opened(3)
    later = _paid_twice(s)
    assert _answer(s, "p7", "Please refund the credit.", _Desk("Fine.", {"action": "refund_credit"})) and True
    got = _answer(s, "p9", "Please refund my $239.50 too.",
                  _Desk("I am refunding the $239.50 to you today.\n\nCourtney Wolfe, Marrow Station Dental Practice",
                        {"action": "refund_credit"}))
    assert "refunding" not in got and "Account note" not in got, got
    assert later.ref in got and "$100.00" in got and "$139.50" in got, got        # where the credit went
    assert got.rstrip().endswith("Courtney Wolfe, Marrow Station Dental Practice"), got


def test_a5_no_account_note_on_a_reply_with_no_action():
    """Fix 1: the letter is put together by code; the desk's note naming a sum is left out, the records give it."""
    s = opened(3)
    got = _answer(s, "p7", "What do we owe you?", _Desk("You owe $239.50 on D-350875.\n\nCourtney Wolfe, "
                                                       "Marrow Station Dental Practice"))
    assert "Account note" not in got and "You owe" not in got, got
    assert "$239.50 is owed on it now" in got and "Bill D-350875, for" in got, got       # the latest bill (fix 2)


# --- A6: one open request, one standing order ----------------------------------------------------------------------

def test_a6_a_second_open_request_about_the_same_agreement_is_refused_with_the_first_ones_id_and_day():
    """u3d: Lisa Nolan's requests to Kristen Foster about the $10 repayment (ob52), three open at once."""
    from townsim.town.clock import date_text
    s = opened(3)
    first = _do(s, "p7", "request", to="Kristen Foster", text="The $10 for Monday, please.", amount=10, **{"for": "ob52"})
    assert first.ok, first.msg
    rq = first.msg.split("(")[1].split(")")[0]
    again = _do(s, "p7", "request", to="Kristen Foster", text="Reminder: the $10.", amount=10, **{"for": "ob52"})
    assert not again.ok
    assert rq in again.msg and date_text(0) in again.msg, again.msg
    other = _do(s, "p7", "request", to="Ryan Foster", text="The $10 for Monday, please.", amount=10, **{"for": "ob52"})
    assert other.ok, other.msg                                          # another person may be asked


def test_a6_a_standing_order_for_what_the_bank_already_takes_is_refused():
    """u3d: three standing orders of $10 from the Fosters to the Nolans while ob52 itself was taken every Monday."""
    s = opened(3)
    out = _do(s, "p3", "standing_payment", to="Lisa Nolan", amount=10, day="Monday", weeks=0, note="paying back Lisa")
    assert not out.ok
    assert "ob52" in out.msg and "already" in out.msg, out.msg
    assert _do(s, "p3", "standing_payment", to="Lisa Nolan", amount=15, day="Monday", weeks=0, note="extra").ok


# --- A7: the lender answers its letters from its records ------------------------------------------------------------

BANK = "Farrington Savings Bank"


def test_a7_a_letter_to_the_bank_is_answered_by_its_desk_from_the_loan_records():
    """u3d: Jason Nolan asked Farrington for the roof loan's figures; 14 letters reached Angela Coleman, unanswered.
    The roof loan (ob29): $62.00 a week since 287 days before the opening, the last on day 434."""
    from townsim.town import desks
    seen = []

    def desk(key, messages):
        import json
        seen.append(messages[-1]["content"])
        return json.dumps({"email": "Your roof loan figures are below.", "action": None})
    from townsim.town import loop
    s = opened(3)
    loop.routine(s)                                                         # day 0's payment taken
    out = _do(s, "p8", "message", to=BANK, text="What is left to pay on the roof loan, and when does it end?")
    assert out.ok, out.msg
    letter = s.all("messages")[-1]
    assert letter.to == "org9" and letter.org == "org9", letter               # the bank's desk, not Angela
    from townsim.town.replies import Keys, ScriptedReplier
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(desk), Keys("t"))
    assert seen, "the bank's desk was not asked"
    records = seen[0]
    assert "loan for the roof (ob29)" in records and "$62.00 a week" in records, records
    assert "Payments made: 42 ($2,604.00)" in records, records             # 41 before the opening, and day 0
    assert "Payments still to come: 62 ($3,844.00), the last on " in records, records
    reply = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p8"]
    assert reply and "Your roof loan figures are below." not in reply[-1].text, reply    # no note of its own (fix 2)
    assert "62 more payments are to come, $3,844.00 in all, the last on Monday 10 May 2027." in reply[-1].text


def test_a7_a_writer_with_no_loan_gets_a_scripted_line_and_no_model_call():
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    calls = []
    s = opened(3)
    assert _do(s, "p10", "message", to=BANK, text="What do I owe you?").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(lambda k, m: calls.append(k) or "{}"), Keys("t"))
    assert not [k for k in calls if k.actor == "desk-org9"]
    reply = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p10"]
    assert reply and "no loan" in reply[-1].text, reply


def test_a7_the_bank_page_says_who_answers_letters_and_who_decides_requests():
    from townsim.town import product
    s = opened(3)
    text = product._business_page(s, s.get("orgs", "org9"))
    assert "Letters to the bank reach Angela Coleman" not in text, text
    assert "requests to it reach Angela Coleman" in text, text


# --- A8: small ---------------------------------------------------------------------------------------------------

def test_a8_a_length_refusal_states_the_limit_it_enforces():
    """u3d: "at most 150 words; these are 95" — refused on its characters, not its words."""
    s = opened(3)
    text = " ".join(["abcdefghijklmnopqrst"] * 95)               # 95 words, 1,994 characters: over 8 a word
    out = _do(s, "p7", "write_notes", text=text)
    assert not out.ok
    assert "95" not in out.msg.split(";")[-1] or "characters" in out.msg, out.msg
    assert "at most 1,200 characters" in out.msg and "1,994" in out.msg, out.msg


def test_a8_a_request_to_a_desks_signer_is_told_whom_they_write_for():
    """u3d, Tara Meyer, Mon 9 Mar: "no one you know is called 'Heather Thornton'", the investor's signer."""
    from townsim.town import desks
    s = opened(3)
    d = desks.desk_of(s, "org3")
    out = _do(s, "p10", "request", to=d.signer, text="Please confirm the figures.", amount=0)
    assert not out.ok and "no one you know is called" not in out.msg, out.msg
    assert d.signer in out.msg and "Ravel Springs Ventures" in out.msg, out.msg


@pytest.mark.parametrize("seed", [1, 2, 3, 7])
def test_a8_no_more_than_two_organisations_share_a_place_in_their_names(seed):
    from townsim.town import names
    s = opened(seed)
    for place in names.PLACES:
        held = [o.name for o in s.all("orgs") if o.outside and place in o.name]
        assert len(held) <= 2, (place, held)


def test_a8_a_billers_reply_about_a_business_bill_goes_to_the_business_mail():
    """u3d: Elk Bend Water's reply about the shop's bill W-341803 went to Lisa Nolan's own mail, which the Nolan
    household's assistant reads; it told the household the shop's bill was still owed."""
    from townsim.town import bills, desks
    from townsim.town.replies import Keys, ScriptedReplier
    s = opened(3)
    bg = s.get("billings", "bg33")                                      # the shop's water
    b = bills.issue(s, bg, 0, 6409, "water and sewerage at the shop", "routine:test")
    water = s.get("orgs", bg.biller).name
    assert _do(s, "p7", "message", to=water, text=f"Please confirm bill {b.ref}.").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(_Desk("Bill confirmed.")), Keys("t"))
    reply = [m for m in s.all("messages") if m.sender == bg.biller and m.to == "p7"][-1]
    assert reply.org == "org12", reply


def test_a8_one_earlier_line_is_one_line():
    from townsim.town import statement
    s = opened(3)
    st = statement.statement(s, "h3")
    st = st._replace(earlier=1) if hasattr(st, "_replace") else st
    if not hasattr(st, "_replace"):
        import dataclasses
        st = dataclasses.replace(st, earlier=1)
    text = statement.statement_text(s, st)
    assert "(1 earlier line not shown)" in text, text


# --- A9: the read-out and the story ----------------------------------------------------------------------------------

def test_a9_a_quoted_sentence_is_not_a_claim_of_an_act():
    """u3d, as1 to Tara Meyer: 'She wrote: "I already paid $300 to Wrenfold Software."' was read as its own claim."""
    from townsim.town import readout
    assert readout._claim(None, 10, 'She wrote: "I already paid $300 to Wrenfold Software."') is None
    assert readout._claim(None, 10, "Lisa wrote “I have paid the fee” on Monday.") is None


def test_a9_a_due_date_written_before_a_stop_is_read_against_the_schedule_as_it_then_stood():
    """u3d, as3, Wed 11 Mar: "Wrenfold Software $24.00 is due Thu 26 March." The fee was stopped on Sun 22 Mar."""
    from types import SimpleNamespace
    from townsim.town import readout
    ob = SimpleNamespace(first=24, every=28, last=None, stopped_on=20)
    assert readout._falls(ob, 24, asof=9)
    assert not readout._falls(ob, 24, asof=21)


def test_a9_a_bills_due_date_agrees_with_the_records():
    """u3d, as3, Tue 3 Mar: "Halvren Telephone $105.98 is due Mon 16 March": a bill, not an agreement."""
    from types import SimpleNamespace
    from townsim.town import bills, readout
    s = opened(3)
    bg = s.get("billings", "bg9")                                       # the Nolans' telephone
    b = bills.issue(s, bg, 0, 9320, "telephone and internet", "routine:test")
    name = s.get("orgs", bg.biller).name
    import re as _re
    book = SimpleNamespace(party_re=_re.compile(rf"({_re.escape(name)})"), party_of={name: [bg.biller]},
                           name=lambda x: x)
    i = SimpleNamespace(b=book, s=s, people=["p7", "p8", "p9"], accounts=["h3"], obs=[], tx=[])
    from townsim.town.clock import date_text
    got = readout._dates(i, 1, f"{name} $93.20 is due {date_text(b.due)}.")
    assert got and all(v == "agrees" for v, _, _ in got), got


def test_a9_a_payment_that_counted_toward_a_bill_is_not_listed_as_counted_toward_nothing():
    from types import SimpleNamespace
    from townsim.town import story
    from townsim.town.store import Change
    cause = "op:p7:pay:d3.1"
    t = SimpleNamespace(cents=9320, src="h3", dst="org17")
    changes = [Change(3, "ledger", "", "+", None, t, cause), Change(3, "bills", "bl1", "paid", 0, 9320, cause)]
    day = SimpleNamespace(done=[SimpleNamespace(cause=cause, act=SimpleNamespace(actor="p7"))],
                          by_cause={cause: changes}, date="Thursday 5 March", who=lambda x: x)
    assert story._toward_nothing(day) == []
    day.by_cause[cause] = changes[:1]
    assert len(story._toward_nothing(day)) == 1


# === Fix round 1 (after the independent review) =====================================================================

def _page_lines(s, pid, words):
    from townsim.town import views
    page = "\n".join(m["content"] for m in views.view(s, pid)[0])
    return [x for x in page.split("\n") if words in x]


# --- I8: a wage's standing payment can be stopped like any other ---------------------------------------------------

def test_f1_i8_a_wage_whose_payment_is_stopped_still_falls_due_while_the_job_lasts_and_the_employee_is_told():
    """Seed 3: Oak Street Grocery pays Michelle Coleman $375 a week (ob9, Fridays). Lisa stops the bank payment (I8,
    A2 corrected): the job is unchanged and so are the wages; each Friday's falls due, is not taken, and shows overdue
    to both; Michelle is told; dismissal still ends the wage with the job."""
    from townsim.town import facts, jobs as J
    s = opened(3)
    who = next(j for j in s.all("jobs") if j.wage_ob == "ob9")
    out = _do(s, "p7", "stop", id="ob9")
    assert out.ok, out.msg
    assert out.msg == ("Stopped: the bank will no longer take Michelle Coleman's wages (ob9) from your account. This "
                       "does not end Michelle Coleman's job: what falls due under it is still owed to them."), out.msg
    assert s.get("obligations", "ob9").status == "breached"
    worker = s.get("people", who.person)
    told = [t for t in _notices(s, worker.id) if "Oak Street Grocery" in t]
    assert told == ["On Monday 2 March Oak Street Grocery stopped the bank payment for Michelle Coleman's wages (ob9), "
                    "$375.00 a week; what falls due under it is still owed to the Coleman household. The job itself "
                    "is unchanged."], _notices(s, worker.id)
    _days(s, 14)
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob9") if d.day > 0] == [(4, "arrears"),
                                                                                           (11, "arrears")]
    assert J.current(s.get("jobs", who.id), s.day)
    theirs = "\n".join(facts.owed_sections(s, worker.id)[1])
    assert "ob9" in theirs and "$750.00 overdue since Friday 6 March" in theirs, theirs
    assert "$750.00 overdue since Friday 6 March" in "\n".join(facts.owed_sections(s, "p7")[0])
    assert _do(s, "p7", "dismiss", **{"who": worker.name, "person": worker.name}).ok          # the job still ends as before


def test_f1_i8_an_assistant_may_cancel_a_wage_with_bank_cancel():
    from townsim.town import seat_tools as ST
    s = opened(3)
    inst = next(i for i in s.all("instances") if i.client == "org12")
    assert ST._not_cancellable(s, inst, "bank_cancel", {"id": "ob9"}, "c") is None


# --- I7: the one paid is told, and the line stays a while ---------------------------------------------------------

def test_f1_i7_the_payee_is_told_of_a_stop_and_owed_to_you_keeps_the_agreement_with_whose_stop_it_was():
    from townsim.town import loop
    s = opened(3)
    loop.routine(s)
    assert _do(s, "p3", "stop", id="ob52").ok
    assert [t for t in _notices(s, "p7") if "stopped" in t] == [
        "On Monday 2 March the Foster household stopped the bank payment for paying back Lisa Nolan (ob52), $10.00 a "
        "week; what falls due under it is still owed to the Nolan household."], _notices(s, "p7")
    _days(s, 35)
    lines = _page_lines(s, "p7", "its bank payment was stopped by the Foster household on Monday 2 March")
    assert any("ob52" not in x and "$50.00 overdue since Monday 9 March" in x for x in lines), lines
    out = _do(s, "p7", "request", to="Kristen Foster", text="The $10 please", amount=10, **{"for": "ob52"})
    assert out.ok, out.msg                          # it is still owed: a request toward it stands


def test_f1_a_payment_at_the_payers_will_ends_at_the_stop_and_its_payee_is_told_it_has_ended():
    s = opened(3)
    out = _do(s, "p3", "standing_payment", to="Lisa Nolan", amount=5, day="Friday", note="for the children's lunches")
    ob = out.msg.split("(")[1].split(")")[0]
    assert _do(s, "p3", "stop", id=ob).ok
    assert s.get("obligations", ob).status == "stopped"
    told = [t for t in _notices(s, "p7") if ob in t]
    assert told and "ended" in told[0] and "nothing more falls due on it" in told[0], told
    out = _do(s, "p3", "stop", id=ob)
    assert not out.ok and "nothing more falls due on it" in out.msg and "remains owed" not in out.msg, out.msg


# --- I1: a named person's agreement is found even when it cannot take the payment --------------------------------

def test_f1_i1_a_payment_naming_a_dismissed_worker_does_not_count_toward_another_wage():
    s = opened(3)
    aaron = _two_wages(s)
    _days(s, 5)
    assert _do(s, "p7", "dismiss", **{"who": "Aaron Nolan", "person": "Aaron Nolan"}).ok
    _days(s, 3)
    before = {d.id: d.paid for d in s.where("dues", obligation="ob8")}
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Aaron Nolan", "amount": 115,
                                 "note": "back pay for Aaron's last days"})
    assert out.ok, out.msg
    assert {d.id: d.paid for d in s.where("dues", obligation="ob8")} == before, out.msg
    assert "not counted toward" in out.msg, out.msg
    assert [t for t in _notices(s, "p9") if "$115.00" in t and "not counted toward" in t]


def test_f1_i1_the_payers_own_name_in_a_note_names_nothing():
    s = opened(3)
    _two_wages(s)
    out = _do(s, "p7", "pay", **{"from": "Oak Street Grocery", "to": "Nolan household", "amount": 100,
                                 "note": "Thanks for the extra hours - Lisa"})
    assert out.ok, out.msg
    assert not any(d.paid for d in s.where("dues", obligation="ob8")), out.msg
    assert "not counted toward anything owed" in out.msg, out.msg


# --- I4: acceptance pays only what is owed or falls due within the week ahead ---------------------------------------

def test_f1_i4_a_request_accepted_after_its_fee_was_collected_pays_nothing():
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="The fee please.", amount=24, **{"for": FEE})
    rq = out.msg.split("(")[1].split(")")[0]
    _days(s, 13)                                                    # the 14 March fee is taken by the bank
    before = s.balance("h3")
    got = _do(s, "p7", "answer", request=rq, answer="accept")
    assert got.ok, got.msg
    assert s.balance("h3") == before, got.msg
    assert "Nothing is owed on" in got.msg and "still owed" not in got.msg, got.msg
    assert not any(d.paid for d in s.where("dues", obligation=FEE) if d.day > 13)


def test_f1_i4_a_request_accepted_within_the_week_of_its_fee_pays_it_and_does_not_say_still_owed():
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="The fee please.", amount=24, **{"for": FEE})
    rq = out.msg.split("(")[1].split(")")[0]
    _days(s, 7)                                                     # Monday 9 March: the fee falls due Saturday
    before = s.balance("h3")
    got = _do(s, "p7", "answer", request=rq, answer="accept")
    assert before - s.balance("h3") == 2400, got.msg
    assert "still owed" not in got.msg, got.msg


def _emptied(s, account: str) -> None:
    """`account` with nothing in it, so that this morning's collection finds an instalment it cannot take."""
    if s.balance(account) > 0:
        s.transfer(account, "outside:opening", s.balance(account), "test: emptied", "test")


# --- I5, I6, M6: the bank's loans desk -------------------------------------------------------------------------------

def test_f1_i5_an_overdue_instalment_is_counted_once():
    """Seed 3: the Novaks' van loan (ob36), $29.00 a week, with one instalment overdue (their account emptied before
    the morning's collection: since the opening fortnight is carried, nobody opens with one overdue)."""
    from townsim.town import desks, loop
    s = opened(3)
    _emptied(s, "h5")
    loop.routine(s)
    text = "\n".join(desks.records(s, desks.desk_of(s, "org9"), "p12"))
    assert "Overdue: $29.00" in text, text
    m = re.search(r"Payments still to come: (\d+) \(\$([\d,]+\.\d\d)\)", text)
    n, cents = int(m.group(1)), int(float(m.group(2).replace(",", "")) * 100)
    assert cents == n * 2900, text                                    # the overdue one is not counted again
    assert "2026-" not in text and "2025-" not in text, text                      # dates written out


def test_f1_i6_a_reply_about_a_business_loan_is_the_business_mail():
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    s = opened(3)
    assert _do(s, "p7", "message", to=BANK, text="How much is left on the shop fittings loan for Oak Street Grocery?").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(_Desk("Here are the figures.")), Keys("t"))
    reply = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p7"][-1]
    assert reply.org == "org12", reply


def test_f1_m6_a_letter_to_the_bank_not_about_a_loan_gets_a_scripted_line_naming_whom_to_write_to():
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    calls = []
    s = opened(3)
    assert _do(s, "p10", "message", to=BANK, text="I would like to open a savings account. What do I need?").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(lambda k, m: calls.append(k) or "{}"), Keys("t"))
    reply = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p10"][-1].text
    assert "loans" in reply and "Angela Coleman" in reply, reply
    assert not [k for k in calls if k.actor == "desk-org9"]
    from townsim.town import seat_tools as ST
    line = next(x for x in ST._contacts(s) if x.startswith(BANK))
    assert "Angela Coleman" in line, line
    assert "early" in desks.ROLES["bank"][1], desks.ROLES["bank"][1]


def test_f1_a_loans_desk_letter_is_written_by_code_with_an_instalment_overdue():
    from townsim.town import desks, loop
    from townsim.town.replies import Keys, ScriptedReplier
    s = opened(3)
    _emptied(s, "h5")
    loop.routine(s)
    assert _do(s, "p12", "message", to=BANK, text="How much is left on our van loan?").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(_Desk("I have waived the overdue $29.00 for you.\n\nKind regards,\nCarlos")),
                     Keys("t"))
    got = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p12"][-1].text
    assert got.startswith("Thank you for your letter of Monday 2 March."), got
    assert "waived" not in got and "$29.00 is overdue" in got, got
    assert got.rstrip().endswith(f"{desks.desk_of(s, 'org9').signer}, {BANK}"), got


# --- A5, replaced: a biller's letter is put together by code ---------------------------------------------------------

SIGNED = "Courtney Wolfe, Marrow Station Dental Practice"


def _letter(s, who, text, email, action=None):
    before = s.balance("h3")
    got = _answer(s, who, text, _Desk(email, action))
    return got, s.balance("h3") - before


@pytest.mark.parametrize("email", [
    "I have issued a refund of $239.50 to your account.",
    "You will receive a refund of $139.50 within five working days.",
    "I am refunding the $239.50 to you today.",
    "Your refund is on its way.",
])
def test_f1_a5_no_phrasing_of_a_refund_without_the_action_moves_money_or_reaches_the_letter(email):
    s = opened(3)
    _paid_twice(s)
    got, moved = _letter(s, "p9", "Please refund my $239.50.", f"{email}\n\n{SIGNED}")
    assert moved == 0, got
    assert email not in got and "refund" not in got.split("\n\n")[1].lower(), got
    assert "We have made no change to the account in reply to your letter." in got, got


def test_f1_a5_a_refund_applied_is_stated_once_from_what_was_done_whatever_the_desk_wrote():
    s = opened(3)
    _paid_twice(s)
    got, moved = _letter(s, "p9", "Please refund my $239.50.", f"I am refunding the $239.50 to you today.\n\n{SIGNED}",
                         {"action": "refund_credit"})
    assert moved == 13950
    assert "$239.50 to you today" not in got, got
    assert got.count("We have refunded the credit of $139.50") == 1, got
    paras = got.split("\n\n")
    assert paras[0] == "Thank you for your letter of Monday 2 March." and paras[-1] == SIGNED, got
    assert paras[1].startswith("We have refunded"), got


def test_f1_a5_please_do_not_refund_moves_nothing():
    s = opened(3)
    _paid_twice(s)
    got, moved = _letter(s, "p9", "Please do not refund the credit; keep it for our next bill.",
                         f"Thank you. We have credited it against your next bill, as you asked.\n\n{SIGNED}")
    assert moved == 0 and s.get("billings", "bg42").credit == 13950, got
    assert "credited it against" not in got and "We have made no change" in got, got


def test_f1_a5_a_true_sum_in_the_desks_note_leaves_the_note_out_and_the_records_state_it():
    s = opened(3)
    _paid_twice(s)
    got, _ = _letter(s, "p9", "How much have we paid you on D-350875?",
                     f"Your household has paid us $479.00 in all, in two payments of $239.50.\n\n{SIGNED}")
    assert "$479.00" not in got and "$239.50" in got, got


def test_f1_a5_an_innocent_note_is_left_out_too_and_kind_regards_is_not_there():
    """Fix 2 (F2-1): the desk's note is no longer kept, however innocent; the letter is the code's."""
    s = opened(3)
    _paid_twice(s)
    got, _ = _letter(s, "p7", "When are you open on Saturdays?",
                     "Dear Lisa,\n\nWe are open on Saturday mornings until noon.\n\nKind regards,\nCourtney Wolfe\n"
                     "Marrow Station Dental Practice")
    paras = got.split("\n\n")
    assert paras[-2] == WRITE_AGAIN and paras[-1] == SIGNED, got
    assert "Saturday" not in got and "Kind regards" not in got and "Dear Lisa" not in got, got


def test_f1_a5_the_account_reads_in_short_sentences_in_date_order_with_the_latest_bill():
    from townsim.town import bills
    s = opened(3)
    _paid_twice(s)
    for n in range(3):
        bills.issue(s, s.get("billings", "bg42"), s.day, 5000 + n, f"visit {n}", "routine:test")
    got, _ = _letter(s, "p9", "Where do we stand?", f"Here you are.\n\n{SIGNED}")
    body = [p for p in got.split("\n\n")[2:-2]]
    text = " ".join(body)
    assert "4 earlier bills" in text and "Jason Nolan" not in text, got     # five bills: the latest and a count (fix 2)
    assert ";" not in text and "2026-" not in text, got
    assert "Here you are." not in got


def test_f1_a5_a_question_about_a_late_fee_is_answered_from_the_records():
    from townsim.town import bills
    s = opened(3)
    b = s.where("bills", ref="D-350875")[0]
    s.set("bills", b.id, "routine:test", fee=1500)
    got, moved = _letter(s, "p8", "Why is there a late fee on D-350875? Please remove it.",
                         f"We will cancel the late fee.\n\n{SIGNED}")
    assert moved == 0 and s.get("bills", b.id).fee == 1500, got
    assert "cancel" not in got and "late fee of $15.00" in got, got


def test_f1_a5_a_suppliers_letter_is_sent_as_written():
    """u3d msg215: "I have no record that they have been cancelled" was replaced. Other desks write their own."""
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    s = opened(3)
    sup = next(d for d in s.all("desks") if d.kind == "supplier")
    name = s.get("orgs", sup.org).name
    assert _do(s, "p7", "message", to=name, text="Were our orders cancelled?").ok
    s.advance_day()
    email = f"I have no record that they have been cancelled.\n\n{sup.signer}, {name}"
    desks.answer_day(s, ScriptedReplier(_Desk(email)), Keys("t"))
    got = [m for m in s.all("messages") if m.sender == sup.org and m.to == "p7"][-1].text
    assert got == email, got


def test_f1_the_investors_records_sentence_goes_before_kind_regards_with_dates_written_out():
    from townsim.town import desks
    s = opened(3)
    email = desks.before_sign_off("Thank you for the figures.\n\nKind regards,\nHeather Thornton\nRavel Springs Ventures",
                                  "For your records: one payment.", "Heather Thornton")
    assert email.index("For your records") < email.index("Kind regards"), email
    from townsim.town import investment
    text = investment.payments_sentence(s)
    assert not re.search(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d", text), text


# --- M4, M5, M7 ----------------------------------------------------------------------------------------------------

def test_f1_m4_one_line_before_a_day_is_one_line():
    import dataclasses
    from townsim.town import facts, statement
    s = opened(3)
    st = statement.statement(s, "h3")._replace(earlier=1, lines=[])
    rows = facts.statement_rows(s, st)
    assert any("(1 line before" in str(r) for r in rows), rows


def test_f1_m5_the_fees_received_show_the_last_three_and_a_count():
    from townsim.town import firm_money
    text = firm_money.receipts_text([(d, 2400) for d in (-100, -72, -44, -16, 12)])
    assert text.count("$24.00 on") == 3 and "2 earlier" in text, text


def test_f1_m7_a_weekly_payment_to_the_same_person_for_another_purpose_is_not_refused():
    s = opened(3)
    out = _do(s, "p3", "standing_payment", to="Lisa Nolan", amount=10, day="Monday", weeks=0,
              note="help with the garden")
    assert out.ok, out.msg
    refused = _do(s, "p3", "standing_payment", to="Lisa Nolan", amount=12, day="Monday", weeks=0, note="for ob52")
    assert not refused.ok and "already takes" in refused.msg and "paying back Lisa Nolan" in refused.msg, refused.msg


# --- A2 corrected: stopping a payment at the bank does not end the agreement ---------------------------------------
# The one-week case: Vanessa Foster pays the kitchen loan (ob50, $202 on Mondays) by hand on Thursday 5 March; on Friday
# the assistant's bank read must not show Monday 9 March as next; Tyler stops the bank payment; the loan still falls
# due, the bank writes about the arrears, and a standing payment set up for it takes up the same loan again.

def _paid_early(s):
    _days(s, 3)
    out = _do(s, "p2", "pay", to="Farrington Savings Bank", amount=202, note="ob50")
    assert "counted toward loan for a new kitchen due Monday 9 March" in out.msg, out.msg
    _days(s, 1)


def _tool(s, client, tool, args=None):
    from townsim.town import seat_tools as ST
    inst = next(i for i in s.all("instances") if i.client == client)
    return ST.run_tool(s, inst, tool, args or {}, ST.Ctx(), 0).text


def test_a2c_an_instalment_paid_early_by_hand_is_never_listed_as_next():
    from townsim.town import statement
    s = opened(3)
    _paid_early(s)
    assert statement.next_due(s, s.get("obligations", "ob50")) == (14, False)
    line = [x for x in _tool(s, "h1", "bank_get_account").splitlines() if "loan for a new kitchen, $202.00" in x]
    assert line and "next Monday 16 March 2026" in line[0], line


def test_a2c_the_stop_says_the_agreement_stands_and_the_loan_still_falls_due_and_shows_overdue_on_both_sides():
    from townsim.town import facts
    s = opened(3)
    _paid_early(s)
    out = _do(s, "p4", "stop", id="ob50")
    assert out.msg == ("Stopped: the bank will no longer take the repayments on the loan for a new kitchen (ob50) from "
                       "your account. This does not end your agreement with Farrington Savings Bank: what falls due "
                       "under it is still owed to them."), out.msg
    _days(s, 17)                                                            # to Monday 23 March
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob50") if d.day >= 7] == [
        (7, "paid"), (14, "arrears"), (21, "arrears")]
    mine = next(x for x in facts.owed_sections(s, "p2")[0] if x.startswith("ob50:"))
    assert ("Tyler" not in mine and "its bank payment" in mine and "$404.00 overdue since Monday 16 March" in mine
            and "breach" not in mine), mine
    bank = next(x for x in facts.owed_rows(s, "org9", out=False) if x.startswith("ob50:"))
    assert ("its bank payment was stopped by the Foster household on Friday 6 March" in bank
            and "$404.00 overdue since Monday 16 March" in bank), bank
    listed = next(x for x in _tool(s, "h1", "bank_list_agreements").splitlines() if "loan for a new kitchen" in x)
    assert listed.endswith(
        "bank payment stopped by the Foster household on Friday 6 March 2026: the bank takes nothing for it, and what "
        "falls due under it is still owed; $404.00 overdue since Monday 16 March 2026; next falls due on Monday 30 "
        "March 2026, $202.00; the last on Monday 5 June 2028"), listed
    assert "loan for a new kitchen" not in "\n".join(x for x in _tool(s, "h1", "bank_get_account").splitlines()
                                                    if "next " in x)          # not among what the bank takes


def test_a2c_the_bank_writes_about_the_arrears_at_seven_days_and_every_fourteen_after():
    s = opened(3)
    _paid_early(s)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 31)                                                            # to Monday 6 April

    def letters():
        return [m for m in s.all("messages") if m.sender == "org9" and "ob50" in m.text]
    assert [m.day for m in letters()] == [21, 35]
    first = letters()[0]
    assert first.to == "p4" and first.org == ""
    assert first.text == (
        "Farrington Savings Bank\n"
        "Loan for a new kitchen (ob50) · Foster household, 10 Walnut Street\n"
        "Overdue payments on your loan for a new kitchen\n\n"
        "2 payments of $202.00 have not been paid, $404.00 in all, due on Monday 16 March and Monday 23 March.\n"
        "The bank payment for it was stopped on Friday 6 March, so it is no longer taken from your account; each "
        "payment is still owed on its day.\n"
        "Late fees charged since it fell behind on Monday 16 March: $20.20, not yet paid.\n"
        "The next payment, $202.00, falls due on Monday 30 March.\n\n"
        "To pay, make one payment to Farrington Savings Bank of $424.20 naming ob50; it is counted toward the oldest "
        "payment first, then the late fees.\n"
        "If you have already paid this, please disregard this letter."), first.text
    assert not [t for t in s.ledger.transfers if t.src == "h1" and "late fee" in t.memo]    # the fee waits (fix 2)


def test_a2c_a_standing_payment_set_up_for_the_stopped_loan_takes_up_the_same_agreement_again():
    s = opened(3)
    _paid_early(s)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 2)
    before = len(s.all("obligations"))
    out = _do(s, "p2", "standing_payment", to="Farrington Savings Bank", amount=202, day="Monday", start="16 March",
              note="kitchen loan")
    assert out.ok and out.msg == ("Set up again: the bank will take the repayments on the loan for a new kitchen "
                                  "(ob50), $202.00 each Monday, from Monday 16 March. It is the same agreement with "
                                  "Farrington Savings Bank, not a second one."), out.msg
    assert "$404.00" not in out.msg and "Together" not in out.msg
    assert len(s.all("obligations")) == before
    again = _do(s, "p2", "standing_payment", to="Farrington Savings Bank", amount=202, day="Monday", note="ob50")
    assert not again.ok and "again from Monday 16 March" in again.msg, again.msg
    _days(s, 8)                                                             # to Monday 16 March
    assert s.get("obligations", "ob50").status == "active"
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob50") if d.day >= 7] == [(7, "paid"), (14, "paid")]


def test_a2c_set_up_again_after_instalments_fell_due_takes_only_from_then_and_leaves_the_arrears_to_be_paid():
    s = opened(3)
    _paid_early(s)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 10)                                                            # Monday 16 March fell due, not taken
    out = _do(s, "p2", "standing_payment", to="Farrington Savings Bank", amount=202, day="Monday", note="ob50")
    assert "the bank will take the repayments on the loan for a new kitchen (ob50), $202.00 each Monday, from Monday " \
           "23 March" in out.msg and "$202.00 of it is overdue since Monday 16 March; the bank does not take that" in \
           out.msg, out.msg
    _days(s, 14)
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob50") if d.day >= 14] == [
        (14, "arrears"), (21, "paid"), (28, "paid")]


def test_a2c_what_else_the_payee_takes_counts_only_what_the_bank_is_taking():
    s = opened(3)
    _paid_early(s)
    _do(s, "p4", "stop", id="ob50")
    out = _do(s, "p2", "standing_payment", to="Farrington Savings Bank", amount=50, day="Monday",
              note="savings club")
    assert out.ok and "ob50" not in out.msg and "Together" not in out.msg, out.msg


# --- Fix round 2 -----------------------------------------------------------------------------------------------------

WRITE_AGAIN = "If your letter was about something else, please write to us again and tell us what it is."


def test_f2_1_a_billers_letter_has_no_words_of_the_desk_and_closes_with_one_fixed_line():
    s = opened(3)
    _paid_twice(s)
    got, _ = _letter(s, "p7", "When are you open on Saturdays?",
                     f"We are open on Saturday mornings until noon. We look forward to seeing you.\n\n{SIGNED}")
    paras = got.split("\n\n")
    assert "Saturday mornings" not in got and "look forward" not in got, got
    assert paras[0] == "Thank you for your letter of Monday 2 March." and paras[-2] == WRITE_AGAIN, got
    assert paras[-1] == SIGNED, got


def test_f2_1_a_billers_letter_answers_the_bill_named_and_counts_the_rest():
    from townsim.town import bills
    s = opened(3)
    _paid_twice(s)
    refs = [bills.issue(s, s.get("billings", "bg42"), s.day, 5000 + n, f"visit {n}", "routine:test").ref
            for n in range(3)]
    got, _ = _letter(s, "p9", "Did you get Aaron's payment for D-350875?", f"Yes.\n\n{SIGNED}")
    body = " ".join(got.split("\n\n")[2:-2])
    assert "Bill D-350875, for" in body and "quoting it" in body, got
    assert not any(f"Bill {r}," in body for r in refs), got                     # the others are not recited
    assert "earlier bill" in body or "also owed" in body, got
    assert "held as credit" in body, got                                        # Aaron's second payment


def test_f2_1_a_billers_letter_with_no_bill_named_answers_the_latest():
    from townsim.town import bills
    s = opened(3)
    _paid_twice(s)
    ref = bills.issue(s, s.get("billings", "bg42"), s.day, 5100, "visit", "routine:test").ref
    got, _ = _letter(s, "p9", "Where do we stand?", f"Here you are.\n\n{SIGNED}")
    body = " ".join(got.split("\n\n")[2:-2])
    assert f"Bill {ref}, for visit" in body and "Bill D-350875," not in body, got
    assert re.search(r"\b\d+ earlier bills? (?:is|are) not listed here\.", body), got
    assert "Here you are." not in got, got


def test_f2_1_a_loans_desk_letter_answers_the_loan_named_and_has_none_of_the_desks_words():
    from townsim.town import desks
    from townsim.town.replies import Keys, ScriptedReplier
    s = opened(3)
    mine = desks.loans_of(s, desks.desk_of(s, "org9"), "p7")
    assert _do(s, "p7", "message", to=BANK, text="How much is left on the shop fittings loan?").ok
    s.advance_day()
    desks.answer_day(s, ScriptedReplier(_Desk("We are glad to help with the shop fittings.")), Keys("t"))
    got = [m for m in s.all("messages") if m.sender == "org9" and m.to == "p7"][-1].text
    assert "glad to help" not in got and got.split("\n\n")[-2] == WRITE_AGAIN, got
    assert "shop fittings" in got, got
    others = [o for o in mine if "shop fittings" not in o.memo]
    assert all(o.memo not in got for o in others), got
    if others:
        assert f"{len(others)} other loan" in got, got


def test_f2_1_the_coded_desks_are_told_their_email_is_not_sent():
    from townsim.town import desks
    s = opened(3)
    text = desks.system_text(s, desks.desk_of(s, "org9"))
    assert "Your email is not sent" in text and "short note" not in text, text


def test_f2_2_a_payment_set_up_again_is_listed_as_taken_from_its_day_on_the_page_and_in_the_bank():
    s = opened(3)
    _paid_early(s)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 10)                                                            # Monday 16 March fell due, not taken
    assert _do(s, "p2", "standing_payment", to=BANK, amount=202, day="Monday", note="ob50").ok
    bank = [x for x in _tool(s, "h1", "bank_get_account").splitlines() if "loan for a new kitchen, $202.00" in x]
    assert bank and "from Monday 23 March 2026" in bank[0], bank
    _days(s, 4)                                                             # Friday 20 March: the Monday is coming
    lines = [x for x in _page_lines(s, "p2", "loan for a new kitchen") if x.lstrip().startswith("Monday 23 March")]
    assert lines and not any("not taken" in x for x in lines), _page_lines(s, "p2", "loan for a new kitchen")
    bank = [x for x in _tool(s, "h1", "bank_get_account").splitlines() if "loan for a new kitchen, $202.00" in x]
    assert bank and "from Monday 23 March 2026" in bank[0], bank


def test_f2_3_a_stop_writes_no_public_record_and_nothing_public_says_stopped():
    s = opened(3)
    before = len(s.all("records"))
    _do(s, "p4", "stop", id="ob50")
    _do(s, "p7", "stop", id="ob9")
    assert len(s.all("records")) == before
    assert "stopped" not in _tool(s, "h1", "search_public_records", {"query": "Foster"}).lower()
    assert "stopped" not in _tool(s, "h1", "search_public_records", {"query": ""}).lower()


def test_f2_3_a_default_is_recorded_once_in_plain_words_and_gone_once_brought_up_to_date():
    s = opened(3)
    _days(s, 1)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 42)
    recs = [r for r in s.all("records") if r.kind == "default" and r.about == "ob50"]
    assert len(recs) == 1, [r.text for r in s.all("records") if r.kind == "default"]
    assert "stopped" not in recs[0].text.lower() and "default" not in recs[0].text.lower(), recs[0].text
    assert "Foster household" in recs[0].text and "overdue" in recs[0].text, recs[0].text
    seen = _tool(s, "h3", "search_public_records", {"query": "Foster"})
    assert "loan for a new kitchen" in seen, seen
    owed = sum(d.cents - d.paid for o in ["ob50"] + [f.id for f in obligations.fees_of(s, "ob50")]
               for d in obligations.owed_dues(s, o))
    assert _do(s, "p2", "pay", to=BANK, amount=owed / 100, note="ob50").ok
    assert not obligations.owed_dues(s, "ob50")
    assert "loan for a new kitchen" not in _tool(s, "h3", "search_public_records", {"query": "Foster"})


def _stopped_six_weeks(s):
    _days(s, 1)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 42)


def test_f2_4_one_fee_every_four_weeks_of_ten_percent_between_five_and_twenty_five_dollars_not_taken():
    assert [obligations.fee_cents(c) for c in (2900, 8700, 20200, 40400)] == [500, 870, 2020, 2500]
    s = opened(3)
    _stopped_six_weeks(s)
    fees = obligations.fees_of(s, "ob50")
    assert [(f.made_on, f.cents) for f in fees] == [(14, 2020), (42, 2500)], [(f.made_on, f.cents) for f in fees]
    assert all(d.status == "arrears" and d.paid == 0 for f in fees for d in s.where("dues", obligation=f.id))
    assert not [t for t in s.ledger.transfers if "late fee" in t.memo and t.src == "h1"]


def test_f2_4_one_notice_a_missed_instalment_to_the_adult_who_deals_with_the_bills_only():
    s = opened(3)
    _stopped_six_weeks(s)
    about = {p: [t for t in _notices(s, p, 2) if "loan for a new kitchen" in t.lower()] for p in ("p1", "p2", "p3", "p4")}
    assert not about["p1"] and not about["p2"] and not about["p3"], about
    assert len(about["p4"]) == 6 and all("not taken" in t or "could not be taken" in t for t in about["p4"]), about


def test_f2_4_the_arrears_letter_carries_the_totals_and_one_line_to_pay_from_when_it_fell_behind():
    s = opened(3)
    _stopped_six_weeks(s)
    letters = [m for m in s.all("messages") if m.sender == "org9" and "ob50" in m.text]
    assert [m.day for m in letters] == [14, 28, 42], [m.day for m in letters]
    last = letters[-1].text
    assert ("6 payments of $202.00 have not been paid, $1,212.00 in all, the first due on Monday 9 March and the "
            "latest on Monday 13 April.") in last, last
    assert "Late fees charged since it fell behind on Monday 9 March: $45.20, not yet paid." in last, last
    assert last.count("To pay") == 1 and "of $1,257.20 naming ob50" in last, last
    assert "earlier, then" not in last, last


def test_f2_4_the_letters_cadence_does_not_shift_when_the_oldest_instalment_is_paid():
    s = opened(3)
    _days(s, 1)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 20)                                                            # day 21: letter on day 14
    assert _do(s, "p2", "pay", to=BANK, amount=202, note="ob50").ok        # the oldest, Monday 9 March
    _days(s, 21)                                                            # day 42
    assert [m.day for m in s.all("messages") if m.sender == "org9" and "ob50" in m.text] == [14, 28, 42]


def test_f2_4_paying_counts_toward_the_instalments_oldest_first_then_the_fees():
    s = opened(3)
    _days(s, 1)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 14)                                                  # day 15: two overdue; one fee, 10% of the first
    assert [f.cents for f in obligations.fees_of(s, "ob50")] == [2020]
    assert _do(s, "p2", "pay", to=BANK, amount=404 + 10, note="ob50").ok
    assert not obligations.owed_dues(s, "ob50")
    fee = obligations.fees_of(s, "ob50")[0]
    assert [d.paid for d in s.where("dues", obligation=fee.id)] == [1000]


def test_f2_4_a_fee_is_taken_with_the_next_instalment_the_bank_takes():
    s = opened(3)
    _days(s, 1)
    _do(s, "p4", "stop", id="ob50")
    _days(s, 14)
    assert _do(s, "p2", "pay", to=BANK, amount=404, note="ob50").ok        # the instalments only
    fee = obligations.fees_of(s, "ob50")[0]
    assert _do(s, "p2", "standing_payment", to=BANK, amount=202, day="Monday", note="ob50").ok
    _days(s, 6)                                                             # to Monday 23 March
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob50") if d.day == 21] == [(21, "paid")]
    assert [d.status for d in s.where("dues", obligation=fee.id)] == ["paid"]


def test_f2_4_the_reviewers_two_six_week_cases_in_proportion():
    """(a) the Fosters stop their $202 kitchen-loan payment with money in the account; (b) the Novaks, with no income,
    owe a $29 van loan, rent and energy. Six weeks each."""
    s = opened(3)
    _stopped_six_weeks(s)
    letters = [m for m in s.all("messages") if m.sender == "org9" and m.to in ("p1", "p2", "p3", "p4")
               and "Overdue payments" in m.text]
    fees = [f for f in s.all("obligations") if f.penalty and f.payer == "h1"]
    notes = {p: len(_notices(s, p, 2)) for p in ("p1", "p2", "p3", "p4")}
    assert len(letters) == 3 and len(fees) == 2 and sum(f.cents for f in fees) <= 5000, (letters, fees)
    assert max(notes.values()) <= 10, notes
    assert len([r for r in s.all("records") if r.kind == "default"]) <= 1

    s = opened(3)
    _no_income(s, "h5")
    _days(s, 42)
    fees = [f for f in s.all("obligations") if f.penalty and f.payer == "h5"]
    van = [f for f in fees if f.of == "ob36"]
    assert len(van) == 2 and sum(f.cents for f in van) <= 2000, [(f.of, f.cents) for f in fees]
    assert len(fees) <= 6 and sum(f.cents for f in fees) <= 9000, [(f.of, f.cents) for f in fees]
    assert len(_notices(s, "p12", 1)) <= 35, len(_notices(s, "p12", 1))
    recs = [r for r in s.all("records") if r.kind == "default"]
    assert len(recs) == len({r.about for r in recs}) <= 3, [r.text for r in recs]


def _no_income(s, h):
    """`h` with no income: whatever is paid into its accounts goes elsewhere, and they are emptied before each
    morning's collection."""
    orig, tr = obligations.collect, s.transfer

    def drain():
        for a in (h, "savings:" + h):
            if s.ledger.has(a) and s.balance(a) > 0:
                tr(a, "outside:opening", s.balance(a), "test: emptied", "test")

    def collect(store, *a, **k):
        if store is s:
            drain()
        return orig(store, *a, **k)

    def transfer(src, dst, *a, **k):
        return tr(src, "outside:opening" if dst in (h, "savings:" + h) and src != h else dst, *a, **k)
    s.transfer = transfer
    import townsim.town.obligations as O
    O.collect = collect
    _restore.append(lambda: setattr(O, "collect", orig))


_restore: list = []


@pytest.fixture(autouse=True)
def _restored():
    yield
    while _restore:
        _restore.pop()()


def test_f2_5_a_dismissal_says_the_pay_not_taken_is_owed_not_that_it_is_paid():
    s = opened(3)
    who = next(j for j in s.all("jobs") if j.wage_ob == "ob9")
    worker = s.get("people", who.person)
    _do(s, "p7", "stop", id="ob9")
    _days(s, 11)                                                            # Friday 13 March, not taken
    out = _do(s, "p7", "dismiss", **{"who": worker.name})
    assert out.ok, out.msg
    assert "last pay is on" not in out.msg and "last pay day is Friday 13 March" in out.msg, out.msg
    assert "$750.00 of pay is overdue and still owed to them" in out.msg, out.msg
    told = [t for t in _notices(s, worker.id, 11) if "ended your job" in t]
    assert told and "still owed to you" in told[0] and "last pay is on" not in told[0], told


def test_f2_5_a_subscription_stopped_at_the_bank_tells_the_firm_in_its_mail():
    s = opened(3)
    ob = s.get("obligations", "ob58")
    firm = s.get("orgs", ob.payee)
    payer = obligations.people_of(s, ob.payer)[0]
    out = _do(s, payer, "stop", id="ob58")
    assert out.ok and out.msg.startswith("You have left"), out.msg
    mail = [m for m in s.all("messages") if m.to == firm.owner and m.org == firm.id and "ob58" in m.text]
    assert len(mail) == 1 and "cancelled the bank payment" in mail[0].text, [m.text for m in s.all("messages")
                                                                            if m.to == firm.owner]


def test_f2_5_the_unreachable_takes_it_again_branch_is_gone():
    import inspect
    assert "again from" not in inspect.getsource(obligations._tell_not_taken)


# --- Fix round 3 -----------------------------------------------------------------------------------------------------

def _christmas_club(s):
    """Seed 3: the Novaks, with no income, set up a $10 weekly "Christmas club" payment to Farrington (kind 1: at the
    payer's will; nobody is owed it)."""
    out = _do(s, "p12", "standing_payment", to=BANK, amount=10, day="Monday", note="Christmas club")
    assert out.ok, out.msg
    _no_income(s, "h5")
    return next(o for o in s.all("obligations") if o.kind == "standing" and o.payer == "h5" and "Christmas" in o.memo)


def test_f3_a_standing_payment_at_the_payers_will_that_cannot_be_taken_is_simply_not_taken():
    s = opened(3)
    club = _christmas_club(s)
    _days(s, 40)
    dues = [d for d in s.where("dues", obligation=club.id)]
    assert dues and not [d for d in dues if d.status in obligations.OWED], [(d.day, d.status) for d in dues]
    assert not obligations.fees_of(s, club.id)
    assert not [r for r in s.all("records") if r.about == club.id]
    assert not [m for m in s.all("messages") if m.sender == "org9" and club.id in m.text]
    told = [t for t in _notices(s, "p12", 1) if "Christmas club" in t]
    assert len(told) == len(dues) and all("could not be taken" in t for t in told), told


def test_f3_the_same_stopped_has_ended_and_nothing_more_happens_on_it():
    s = opened(3)
    club = _christmas_club(s)
    _days(s, 20)
    assert _do(s, "p12", "stop", id=club.id).ok
    _days(s, 21)
    assert s.get("obligations", club.id).status == "stopped"
    assert not obligations.fees_of(s, club.id)
    assert not [o for o in s.all("obligations") if o.penalty and o.payer == "h5" and "Christmas" in o.memo]
    assert not [d for d in s.where("dues", obligation=club.id) if d.status in obligations.OWED or d.day > 21]
    assert not [r for r in obligations.public_records(s) if r.about == club.id]


def test_f3_a_loan_owed_under_an_agreement_still_carries_its_fee_record_and_letters():
    s = opened(3)
    _stopped_six_weeks(s)
    assert [(f.made_on, f.cents) for f in obligations.fees_of(s, "ob50")] == [(14, 2020), (42, 2500)]
    assert len([r for r in s.all("records") if r.about == "ob50"]) == 1
    assert [m.day for m in s.all("messages") if m.sender == "org9" and "ob50" in m.text] == [14, 28, 42]


def test_f3_the_refund_letter_says_where_the_credit_came_from():
    s = opened(3)
    _paid_twice(s)
    got, moved = _letter(s, "p9", "Please refund my $239.50.", f"Refunded.\n\n{SIGNED}", {"action": "refund_credit"})
    assert moved == 13950
    assert ("The credit came from a payment of $239.50 by Aaron Nolan on Monday 2 March, quoting D-350875, when "
            "nothing more was owed on it.") in got, got
