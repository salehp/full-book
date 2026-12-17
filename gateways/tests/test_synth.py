"""The generator: the same seed and date always give the same book."""

from __future__ import annotations

from collections import Counter
from datetime import date

from conftest import AS_OF, SEED

from fullbook_gateways.calc.cashflow import window_of
from fullbook_gateways.synth import MONTHS, generate_book
from fullbook_gateways.synth.names import FIRMS
from fullbook_gateways.text import shift_months


def test_same_seed_and_date_give_identical_bytes(book):
    again = generate_book(SEED, AS_OF)
    assert again.to_json() == book.to_json()
    assert again.fingerprint() == book.fingerprint()


def test_another_seed_or_date_gives_another_book(book):
    assert generate_book(SEED + 1, AS_OF).fingerprint() != book.fingerprint()
    assert generate_book(SEED, date(2026, 12, 16)).fingerprint() != book.fingerprint()


def test_hand_fixed_households_do_not_depend_on_the_seed(book):
    other = generate_book(SEED + 1, AS_OF)

    def liquid(b, household_id):
        return sum(a.balance_cents for a in b.accounts if a.household_id == household_id and a.liquid)

    for household_id in ("HH-0007", "HH-0019", "HH-0023", "HH-0031", "HH-0042", "HH-0055"):
        assert liquid(other, household_id) == liquid(book, household_id)


def test_book_size_and_coverage(book):
    assert len(book.profiles) == 60
    assert [p.household_id for p in book.profiles] == [f"HH-{n:04d}" for n in range(1, 61)]
    assert sum(1 for p in book.profiles if not p.covered) == 40
    assert all(p.covered == (p.advisor_id is not None) for p in book.profiles)
    assert len({p.name for p in book.profiles}) == 60


def test_ids_are_unique_and_well_formed(book):
    account_ids = [a.account_id for a in book.accounts]
    transaction_ids = [t.transaction_id for t in book.transactions]
    assert account_ids == [f"ACC-{n:05d}" for n in range(1, len(account_ids) + 1)]
    assert transaction_ids == [f"TX-{n:07d}" for n in range(1, len(transaction_ids) + 1)]
    known_accounts = {(a.account_id, a.household_id) for a in book.accounts}
    assert all((t.account_id, t.household_id) in known_accounts for t in book.transactions)


def test_transactions_cover_24_months_ending_on_the_as_of_date(book):
    start = shift_months(AS_OF, -MONTHS)
    assert all(start < t.date <= AS_OF for t in book.transactions)
    assert max(t.date for t in book.transactions) == AS_OF
    windows = Counter((t.household_id, window_of(AS_OF, t.date)) for t in book.transactions)
    for profile in book.profiles:
        assert all(windows[(profile.household_id, w)] > 0 for w in range(MONTHS)), profile.household_id


def test_every_household_has_checking_and_savings(book):
    for profile in book.profiles:
        kinds = [a.kind for a in book.accounts if a.household_id == profile.household_id]
        assert kinds[:2] == ["checking", "savings"]


def test_outside_firms_are_the_invented_ones(book):
    firm_names = {f.name for f in FIRMS}
    assert firm_names == {"Larkspur Securities", "Tidewater Retirement", "Quillmere Invest"}
    transfers = {t.counterparty for t in book.transactions if t.category == "investment_transfer"}
    assert transfers <= firm_names


def test_portfolios(book):
    by_id = {p.portfolio_id: p for p in book.portfolios}
    assert list(by_id) == ["MP-CON", "MP-BAL", "MP-GRO", "MP-THM"]
    assert [by_id[i].name for i in by_id] == [
        "Conservative Income",
        "Balanced Growth",
        "Long-Term Growth",
        "Thematic Opportunities",
    ]
    assert [by_id[i].risk_band for i in by_id] == ["conservative", "balanced", "growth", "growth"]
    assert all(by_id[i].on_shelf and by_id[i].fee_pct == 0.005 for i in ("MP-CON", "MP-BAL", "MP-GRO"))
    assert by_id["MP-THM"].on_shelf is False


def test_uncovered_households_spread_across_the_reasons_to_plan(book):
    """Some send money to outside firms, some have a deposit maturing soon, some hold idle cash, some are quiet."""
    from fullbook_gateways.calc.scorecard import score_household
    from fullbook_gateways.domains.scoring import features_for

    uncovered = {p.household_id for p in book.profiles if not p.covered}
    features = [f for f in features_for(book) if f.household_id in uncovered]
    assert sum(1 for f in features if f.monthly_outside_flow > 0) >= 8
    assert sum(1 for f in features if f.maturing_within_60_days > 0) >= 8
    assert sum(1 for f in features if f.idle_cash >= 50_000_00) >= 8
    assert sum(1 for f in features if score_household(f).band == "low") >= 8
