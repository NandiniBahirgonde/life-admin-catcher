from datetime import date, time

from app.models import Kind
from app.rules import extract_with_rules

TODAY = date(2026, 12, 21)  # a Monday


def kinds(items):
    return [i.kind for i in items]


def test_trial_with_price_and_explicit_date():
    text = "Your free trial ends on January 4, 2027. After that you will be charged $11.99/month."
    items = extract_with_rules(text, TODAY)
    assert len(items) == 1
    assert items[0].kind == Kind.trial
    assert items[0].due_date == date(2027, 1, 4)


def test_bill_amount_and_slash_date():
    items = extract_with_rules("Amount due: $84.20. Payment due 01/03/2027.", TODAY)
    bill = [i for i in items if i.kind == Kind.bill][0]
    assert bill.due_date == date(2027, 1, 3)


def test_appointment_with_time_and_relative_day():
    items = extract_with_rules("Your advising appointment is next Tuesday at 2:30 pm in BYENG 210.", TODAY)
    assert items[0].kind == Kind.appointment
    assert items[0].due_date == date(2026, 12, 29)
    assert items[0].due_time == time(14, 30)


def test_yearless_date_in_the_past_rolls_to_next_year():
    items = extract_with_rules("Spring tuition payment due Jan 10.", TODAY)
    assert items[0].due_date == date(2027, 1, 10)


def test_dates_without_action_words_are_ignored():
    assert extract_with_rules("Posted on December 3, 2026 by the editor.", TODAY) == []


def test_tomorrow_and_in_n_days():
    items = extract_with_rules("Submit the form tomorrow.\nRegister by the deadline in 5 days.", TODAY)
    assert sorted(i.due_date for i in items) == [date(2026, 12, 22), date(2026, 12, 26)]
