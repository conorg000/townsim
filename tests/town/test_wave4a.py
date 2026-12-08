"""Wave 4, Part A: records (A1 to A9). Each test was written before the code it tests, from what the reader of run
u3d-base found (seed 3): the engine's own records and text started disputes nobody in the town caused."""

from __future__ import annotations

import re

import pytest

from town.test_in_use import opened
from townsim.town import jobs, obligations
from townsim.town.acts import Act, apply_act
from townsim.town.obligations import money


def _do(s, who, op, **args):
    return apply_act(s, Act(who, who, op, args), 0)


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


def test_a2_an_agreement_its_payer_stops_opens_no_new_dues_and_no_page_shows_it_overdue():
    """Seed 3: the Fosters pay back Lisa Nolan $10 every Monday (ob52). Kristen Foster stops it after the opening
    morning's $10 is taken; two Mondays later nothing more has fallen due on it and nobody's page shows it overdue."""
    from townsim.town import facts, loop, views
    s = opened(3)
    loop.routine(s)
    out = _do(s, "p3", "stop", id="ob52")
    assert out.ok, out.msg
    _days(s, 15)
    assert [(d.day, d.status) for d in s.where("dues", obligation="ob52") if d.status != "void"] == [(0, "paid")]
    assert facts.arrears(s, "ob52")[0] == 0
    for pid in ("p3", "p7"):
        page = "\n".join(m["content"] for m in views.view(s, pid)[0])
        lines = [x for x in page.split("\n") if x.startswith("ob52:")]
        assert all("overdue since" not in x and "next owed" not in x and "next due" not in x for x in lines), lines


def test_a2_a_payment_after_the_stop_is_an_ordinary_payment_and_says_so():
    from townsim.town import loop
    s = opened(3)
    loop.routine(s)
    _do(s, "p3", "stop", id="ob52")
    _days(s, 7)
    out = _do(s, "p3", "pay", to="Lisa Nolan", amount=10, **{"for": "ob52"})
    assert out.ok, out.msg
    assert "Nothing was counted toward paying back Lisa Nolan: it was stopped on Monday 2 March." in out.msg, out.msg
    assert not any(d.day > 0 and d.paid for d in s.where("dues", obligation="ob52"))


def test_a2_what_was_owed_before_the_stop_stays_owed_and_is_not_taken_by_itself():
    """Stopped on the opening morning before its $10 was taken: that $10 stays owed and can be paid, but the bank no
    longer takes it, and nothing more falls due."""
    s = opened(3)
    _do(s, "p3", "stop", id="ob52")
    _days(s, 14)
    dues = {d.day: d.status for d in s.where("dues", obligation="ob52")}
    assert dues == {0: "arrears"}, dues
    out = _do(s, "p3", "pay", to="Lisa Nolan", amount=10, **{"for": "ob52"})
    assert "counted toward paying back Lisa Nolan due Monday 2 March" in out.msg, out.msg


def test_a2_with_lane_b_a_wage_is_not_stopped_by_stop_but_ends_with_the_job():
    s = opened(3)
    out = _do(s, "p7", "stop", id="ob9")
    assert not out.ok
    assert "is wages for Michelle Coleman's job at Oak Street Grocery" in out.msg and "dismiss" in out.msg and "set_staff_pay" in out.msg, out.msg
    assert s.get("obligations", "ob9").status == "active"


# --- A3: a request tied to an agreement cannot ask more than is owed on it -------------------------------------------

def test_a3_a_request_tied_to_a_fee_cannot_ask_more_than_is_owed_on_it_and_is_told_how_to_ask_untied():
    """Seed 3, rq58: Tara Meyer asked Lisa Nolan for $300 against the Nolan household's $24 fee (ob58 at the opening).
    The refusal names the sum owed on it and how to ask for money that is not toward it."""
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="Please settle the $300 owing.", amount=300,
              **{"for": "ob58"})
    assert not out.ok
    assert "$24.00" in out.msg and "ob58" in out.msg and "at most" in out.msg, out.msg
    assert "without naming it" in out.msg, out.msg
    ok = _do(s, "p10", "request", to="Lisa Nolan", text="Please pay the fee.", amount=24, **{"for": "ob58"})
    assert ok.ok, ok.msg


def test_a3_the_payers_view_of_a_request_names_what_it_is_toward_and_the_account_it_would_be_paid_from():
    from townsim.town import views
    s = opened(3)
    out = _do(s, "p10", "request", to="Jason Nolan", text="Please pay the fee.", amount=24, **{"for": "ob58"})
    assert out.ok, out.msg
    page = "\n".join(m["content"] for m in views.view(s, "p8")[0])
    assert re.search(r"They ask you for \$24\.00 toward Wrenfold Assistant subscription \(\w+\), paid from the Nolan "
                     r"household account\.", page), page[-1500:]


def test_a3_accepting_pays_no_more_than_is_owed_on_it_then():
    s = opened(3)
    out = _do(s, "p10", "request", to="Lisa Nolan", text="Please pay the fee.", amount=24, **{"for": "ob58"})
    rq = out.msg.split("(")[1].split(")")[0]
    s.set("dues", obligations.ensure_due(s, "ob58", 12, "routine:test").id, "routine:test", paid=1000)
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
    out = _do(s, "p10", "request", to="Jason Nolan", text="Please pay the fee.", amount=24, **{"for": "ob58"})
    rq = out.msg.split("(")[1].split(")")[0]
    assert _do(s, "p8", "answer", request=rq, answer="accept").ok
    assert firm_money.fees_from(s, sub) == 2400
    assert product.fees_received(s, pr) == before + 2400
    assert product.fees_received(s, pr, 0) == 2400
    assert f"fees received $24.00 ($24.00 on {date_text(0)})" in product.client_line(s, pr, sub)
    assert f"{money(before + 2400)} in all" in in_use.client_records(s)
