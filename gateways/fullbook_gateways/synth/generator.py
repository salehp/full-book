"""Seeded generator for the whole book.

`generate_book(seed, as_of)` always returns the same book for the same inputs.
Six households come from `fixed.py`. The rest are drawn from the seed. Each
household has its own random stream, so one household never shifts another.

Transactions cover 24 monthly windows that end on the as-of date. Window 0 is
the month ending on the as-of date, window 23 is the oldest.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from ..shapes import (
    Commitment,
    Consent,
    Goal,
    LifeEvent,
    Person,
    Portfolio,
    Profile,
)
from ..text import shift_months
from .fixed import fixed_households
from .model import (
    AccountRow,
    Book,
    CdSpec,
    CommitmentSpec,
    FlowSpec,
    GoalSpec,
    HouseholdSpec,
    LifeEventSpec,
    MemberSpec,
    OneOffSpec,
    TransactionRow,
)
from .names import CITIES, FIRMS, FIRST_NAMES, OCCUPATIONS, SPENDING_LINES, SURNAMES, TRANSFER_CATEGORY

HOUSEHOLD_COUNT = 60
MONTHS = 24
RANDOM_COVERED = 19  # plus HH-0055 makes 20 covered, 40 uncovered
AFFLUENT_FROM_CENTS = 250_000_00
OTHER_ADVISORS = ("advisor-1", "advisor-2", "advisor-3")

# What the uncovered, randomly drawn households look like. 35 in total.
UNCOVERED_ARCHETYPES = ["outside_flows"] * 9 + ["maturing_cd"] * 8 + ["idle_cash"] * 8 + ["quiet"] * 10

PORTFOLIOS = [
    Portfolio(
        portfolio_id="MP-CON",
        name="Conservative Income",
        risk_band="conservative",
        expected_return=0.040,
        volatility=0.055,
        fee_pct=0.0050,
        min_investment=10_000,
        on_shelf=True,
        disclosures=[
            "The value of investments can fall as well as rise.",
            "Expected return is a planning assumption, not a promise.",
            "A fee of 0.50% a year is taken from the portfolio.",
        ],
    ),
    Portfolio(
        portfolio_id="MP-BAL",
        name="Balanced Growth",
        risk_band="balanced",
        expected_return=0.056,
        volatility=0.095,
        fee_pct=0.0050,
        min_investment=10_000,
        on_shelf=True,
        disclosures=[
            "The value of investments can fall as well as rise.",
            "Expected return is a planning assumption, not a promise.",
            "A fee of 0.50% a year is taken from the portfolio.",
            "Suitable only for money that can stay invested for five years or more.",
        ],
    ),
    Portfolio(
        portfolio_id="MP-GRO",
        name="Long-Term Growth",
        risk_band="growth",
        expected_return=0.068,
        volatility=0.140,
        fee_pct=0.0050,
        min_investment=25_000,
        on_shelf=True,
        disclosures=[
            "The value of investments can fall as well as rise.",
            "Expected return is a planning assumption, not a promise.",
            "A fee of 0.50% a year is taken from the portfolio.",
            "Suitable only for money that can stay invested for ten years or more.",
        ],
    ),
    Portfolio(
        portfolio_id="MP-THM",
        name="Thematic Opportunities",
        risk_band="growth",
        expected_return=0.085,
        volatility=0.220,
        fee_pct=0.0095,
        min_investment=50_000,
        on_shelf=False,
        disclosures=[
            "This portfolio is not on the approved shelf. It may not be recommended.",
            "The value of investments can fall as well as rise.",
            "It holds a small number of themes and can lose value quickly.",
        ],
    ),
]


def generate_book(seed: int, as_of: date) -> Book:
    fixed = fixed_households(as_of)
    household_ids = [f"HH-{n:04d}" for n in range(1, HOUSEHOLD_COUNT + 1)]
    random_ids = [h for h in household_ids if h not in fixed]

    # Book-level choices: who is covered, which archetype, which surname and city.
    book_rng = random.Random(f"{seed}:book")
    shuffled = random_ids[:]
    book_rng.shuffle(shuffled)
    covered = set(shuffled[:RANDOM_COVERED])
    archetypes = UNCOVERED_ARCHETYPES[:]
    book_rng.shuffle(archetypes)
    archetype_of = dict(zip([h for h in random_ids if h not in covered], archetypes, strict=True))
    surnames = _surnames(book_rng, len(random_ids), taken={s.surname for s in fixed.values()})

    specs: list[HouseholdSpec] = []
    for household_id in household_ids:
        if household_id in fixed:
            specs.append(fixed[household_id])
            continue
        rng = random.Random(f"{seed}:{household_id}:spec")
        specs.append(
            _random_spec(
                household_id=household_id,
                surname=surnames.pop(0),
                archetype=archetype_of.get(household_id, "covered"),
                advisor_id=rng.choice(OTHER_ADVISORS) if household_id in covered else None,
                rng=rng,
                as_of=as_of,
            )
        )

    profiles: list[Profile] = []
    accounts: list[AccountRow] = []
    pending: list[tuple[date, str, int, dict]] = []  # transactions before they get an id
    for spec in specs:
        rng = random.Random(f"{seed}:{spec.household_id}:rows")
        household_accounts = _accounts(spec, as_of, rng, first_number=len(accounts) + 1)
        accounts.extend(household_accounts)
        profiles.append(_profile(spec, household_accounts))
        checking = household_accounts[0].account_id
        for order, row in enumerate(_transactions(spec, as_of, rng)):
            pending.append((row["date"], spec.household_id, order, {**row, "account_id": checking}))

    pending.sort(key=lambda item: item[:3])
    transactions = [
        TransactionRow(transaction_id=f"TX-{number:07d}", household_id=household_id, **row)
        for number, (_, household_id, _, row) in enumerate(pending, start=1)
    ]
    return Book(
        seed=seed,
        as_of=as_of,
        profiles=profiles,
        accounts=accounts,
        transactions=transactions,
        portfolios=[p.model_copy() for p in PORTFOLIOS],
        firms=list(FIRMS),
    )


# ---- drawing a household from the seed --------------------------------------


def _surnames(rng: random.Random, count: int, taken: set[str]) -> list[str]:
    """Unique household surnames. About one in six is double-barrelled."""
    pool = [s for s in SURNAMES if s not in taken]
    rng.shuffle(pool)
    names: list[str] = []
    while len(names) < count:
        first = pool.pop()
        if rng.random() < 0.16:
            first = f"{first}-{pool.pop()}"
        names.append(first)
    return names


# Yearly return after fees of the on-shelf portfolio for each risk band.
RETURN_BY_RISK = {p.risk_band: p.expected_return - p.fee_pct for p in PORTFOLIOS if p.on_shelf}


def _on_track(
    years: int,
    cash: int,
    invested: int,
    invested_return: float,
    yearly_saving: int,
    payouts: list[tuple[int, int]],
) -> float:
    """Roughly what the household will hold at this bank at retirement, in cents.

    Cash and saving grow at 2% a year. Each payout is (cents, years from now).
    """
    pot = cash * 1.02**years + invested * (1 + invested_return) ** years
    pot += yearly_saving * (1.02**years - 1) / 0.02
    for amount, after in payouts:
        if after <= years:
            pot -= amount * 1.02 ** (years - after)
    return max(pot, 100_000_00)


def _round_to(amount: float, step: int) -> int:
    """Dollars rounded to a step, returned as cents."""
    return int(round(amount / step) * step) * 100


def _random_spec(
    household_id: str,
    surname: str,
    archetype: str,
    advisor_id: str | None,
    rng: random.Random,
    as_of: date,
) -> HouseholdSpec:
    quiet = archetype == "quiet"
    covered = archetype == "covered"
    age = rng.randint(34, 68)
    retired = age >= 66
    spending = _round_to(rng.uniform(4_500, 14_000), 50)

    flows: list[FlowSpec] = []
    if archetype == "outside_flows" or (covered and rng.random() < 0.2):
        firms = rng.sample(FIRMS, 2 if rng.random() < 0.2 else 1)
        for firm in firms:
            months = MONTHS if rng.random() < 0.7 else rng.randint(8, 20)
            flows.append(FlowSpec(firm.name, _round_to(rng.uniform(600, 2_800), 50), months))

    # Income covers spending and the outside transfers, with some left over.
    cover = rng.uniform(0.95, 1.2) if retired else rng.uniform(1.3, 1.75)
    income = int(spending * cover) + sum(f.monthly_cents for f in flows)
    first_names = rng.sample(FIRST_NAMES, 5)
    occupations = rng.sample(OCCUPATIONS, 2)
    has_partner = rng.random() < 0.7
    primary_share = rng.uniform(0.52, 0.66) if has_partner else 1.0
    primary_pay = int(income * primary_share)
    members = [MemberSpec(first_names[0], age, "primary", "Retired" if retired else occupations[0], primary_pay)]
    if has_partner:
        partner_age = max(30, age + rng.randint(-5, 5))
        members.append(
            MemberSpec(
                first_names[1],
                partner_age,
                "partner",
                "Retired" if partner_age >= 66 else occupations[1],
                income - primary_pay,
            )
        )
    child_ages = sorted(
        (rng.randint(1, 21) for _ in range(rng.choice([0, 0, 1, 2, 2, 3]) if age < 58 else 0)),
        reverse=True,
    )
    for first_name, child_age in zip(first_names[2:], child_ages, strict=False):
        members.append(MemberSpec(first_name, child_age, "dependent"))

    # Cash. Quiet households sit near six months of spending. Idle-cash ones sit far above it.
    if quiet:
        liquid = int(spending * rng.uniform(5.0, 7.2))
    elif archetype == "idle_cash":
        liquid = spending * 6 + int(rng.uniform(60_000, 240_000) * 100)
    else:
        liquid = int(spending * rng.uniform(6.5, 10.0))
    checking = int(spending * rng.uniform(0.8, 2.2))

    cds: list[CdSpec] = []
    if archetype == "maturing_cd":
        cds.append(
            CdSpec(
                _round_to(rng.uniform(40_000, 160_000), 1_000),
                as_of + timedelta(days=rng.randint(6, 58)),
                round(rng.uniform(0.036, 0.046), 4),
            )
        )
    elif rng.random() < 0.25:
        cds.append(
            CdSpec(
                _round_to(rng.uniform(20_000, 90_000), 1_000),
                as_of + timedelta(days=rng.randint(90, 500)),
                round(rng.uniform(0.036, 0.046), 4),
            )
        )

    brokerage = retirement = 0
    if covered:
        if rng.random() < 0.9:
            brokerage = int(rng.uniform(80_000, 600_000) * 100)
        if rng.random() < 0.7:
            retirement = int(rng.uniform(60_000, 500_000) * 100)
    elif not quiet and rng.random() < 0.3:
        retirement = int(rng.uniform(20_000, 120_000) * 100)

    relationship_years = rng.uniform(1, 6) if quiet else rng.uniform(2, 24)
    relationship_since = as_of - timedelta(days=int(relationship_years * 365.25))
    stale = rng.random() < 0.06
    kyc_reviewed_on = as_of - timedelta(days=rng.randint(380, 700) if stale else rng.randint(20, 340))

    commitments: list[CommitmentSpec] = []
    if not quiet and rng.random() < 0.22:
        label = rng.choice(
            ["Home renovation, final payment", "Wedding costs", "Tax bill", "Car purchase", "School fees"]
        )
        commitments.append(
            CommitmentSpec(
                label,
                _round_to(rng.uniform(8_000, 60_000), 500),
                as_of + timedelta(days=rng.randint(30, 330)),
            )
        )

    risk_tolerance = rng.choice(["conservative", "balanced", "balanced", "growth"])
    goals: list[GoalSpec] = []
    school_age = [(n, a) for n, a in zip(first_names[2:], child_ages, strict=False) if a < 17]
    if school_age:
        child_name, child_age = school_age[0]
        goals.append(
            GoalSpec(
                "education",
                f"University for {child_name}",
                _round_to(rng.uniform(60_000, 180_000), 5_000),
                date(as_of.year + 18 - child_age, 8, 15),
            )
        )
    if not quiet and rng.random() < 0.15:
        goals.append(
            GoalSpec(
                "home",
                "Deposit for a second home",
                _round_to(rng.uniform(80_000, 250_000), 5_000),
                date(as_of.year + rng.randint(3, 8), 3, 31),
            )
        )
    if age >= 60 and rng.random() < 0.3:
        goals.append(
            GoalSpec(
                "legacy",
                "Leave a gift to family",
                _round_to(rng.uniform(100_000, 400_000), 10_000),
                date(as_of.year + rng.randint(15, 25), 12, 31),
            )
        )
    if not retired:
        # The retirement target sits near what the household is on track for at
        # this bank, so a plan can move the chance of meeting it either way.
        retire_age = max(rng.choice([62, 65, 65, 67]), age + 2)
        years = retire_age - age
        on_track = _on_track(
            years=years,
            cash=liquid + sum(cd.balance_cents for cd in cds),
            invested=brokerage + retirement,
            invested_return=RETURN_BY_RISK[risk_tolerance],
            # Pay rose 3% a year ago, so the 24-month average is a little lower.
            yearly_saving=round(income * 0.985 - spending - sum(f.monthly_cents for f in flows)) * 12,
            payouts=[
                (g.target_cents, max(1, g.target_date.year - as_of.year))
                for g in goals
                if g.kind in ("education", "home")
            ]
            + [(c.amount_cents, 1) for c in commitments],
        )
        goals.insert(
            0,
            GoalSpec(
                "retirement",
                f"Retire at {retire_age}",
                _round_to(on_track / 100 * rng.uniform(0.94, 1.04), 10_000),
                date(as_of.year + years, 6, 30),
            ),
        )

    life_events: list[LifeEventSpec] = []
    one_offs: list[OneOffSpec] = []
    if not quiet and rng.random() < 0.3:
        kind, label = rng.choice(
            [
                ("job_change", "Started a new job"),
                ("new_child", "New child in the household"),
                ("marriage", "Got married"),
                ("inheritance", "Received an inheritance"),
                ("business_sale", "Sold a share in a business"),
                ("retirement_approaching", "Told the branch retirement is planned"),
            ]
        )
        months_ago = rng.randint(1, 10)
        life_events.append(LifeEventSpec(kind, label, shift_months(as_of, -months_ago)))
        if kind in ("inheritance", "business_sale"):  # the money shows up in the account too
            one_offs.append(
                OneOffSpec(
                    months_ago=months_ago,
                    amount_cents=_round_to(rng.uniform(40_000, 220_000), 500),
                    category=kind,
                    counterparty="Estate settlement" if kind == "inheritance" else "Business sale proceeds",
                    description="Inheritance received" if kind == "inheritance" else "Proceeds from a business sale",
                )
            )

    declared = None
    if flows and rng.random() < 0.3:
        declared = _round_to(rng.uniform(50_000, 400_000), 1_000)
    if covered:
        last_contact = as_of - timedelta(days=rng.randint(10, 150))
    elif rng.random() < 0.5:
        last_contact = as_of - timedelta(days=rng.randint(200, 1_200))
    else:
        last_contact = None

    return HouseholdSpec(
        household_id=household_id,
        surname=surname,
        city=rng.choice(CITIES),
        advisor_id=advisor_id,
        relationship_since=relationship_since,
        members=members,
        risk_tolerance=risk_tolerance,
        kyc_reviewed_on=kyc_reviewed_on,
        checking_cents=checking,
        savings_cents=max(liquid - checking, 1_000_00),
        monthly_spending_cents=spending,
        cds=cds,
        brokerage_cents=brokerage,
        retirement_cents=retirement,
        mortgage_cents=int(rng.uniform(120_000, 620_000) * 100) if rng.random() < 0.6 else 0,
        credit_card_cents=int(rng.uniform(400, 9_000) * 100) if rng.random() < 0.75 else 0,
        flows=flows,
        one_offs=one_offs,
        goals=goals,
        commitments=commitments,
        life_events=life_events,
        marketing_opt_out=rng.random() < 0.08,
        wealth_data_use=rng.random() < 0.93,
        declared_external_assets_cents=declared,
        vulnerable_flag=rng.random() < 0.03,
        last_contact_on=last_contact,
    )


# ---- turning a spec into rows -------------------------------------------------


def _accounts(spec: HouseholdSpec, as_of: date, rng: random.Random, first_number: int) -> list[AccountRow]:
    """Accounts for one household. Checking is always first."""
    span = max((as_of - spec.relationship_since).days - 200, 30)

    def later() -> date:
        return spec.relationship_since + timedelta(days=rng.randint(20, span))

    drafts: list[tuple[str, str, int, float | None, date | None, date]] = [
        ("checking", "Everyday Checking", spec.checking_cents, 0.001, None, spec.relationship_since),
        ("savings", "High-Yield Savings", spec.savings_cents, 0.0185, None, later()),
    ]
    for cd in spec.cds:
        drafts.append(
            (
                "cd",
                "12-Month Certificate of Deposit",
                cd.balance_cents,
                cd.rate,
                cd.maturity_date,
                shift_months(cd.maturity_date, -12),
            )
        )
    if spec.brokerage_cents:
        drafts.append(("brokerage", "Managed Brokerage Account", spec.brokerage_cents, None, None, later()))
    if spec.retirement_cents:
        drafts.append(("retirement", "Individual Retirement Account", spec.retirement_cents, None, None, later()))
    if spec.mortgage_cents:
        drafts.append(("mortgage", "Home Mortgage", spec.mortgage_cents, 0.0615, None, later()))
    if spec.credit_card_cents:
        drafts.append(("credit_card", "Rewards Credit Card", spec.credit_card_cents, 0.2199, None, later()))
    return [
        AccountRow(
            account_id=f"ACC-{first_number + index:05d}",
            household_id=spec.household_id,
            kind=kind,
            name=name,
            balance_cents=balance,
            interest_rate=rate,
            maturity_date=maturity,
            liquid=kind in ("checking", "savings"),
            opened_on=opened,
        )
        for index, (kind, name, balance, rate, maturity, opened) in enumerate(drafts)
    ]


def _profile(spec: HouseholdSpec, accounts: list[AccountRow]) -> Profile:
    number = spec.household_id.split("-")[1]
    assets = sum(a.balance_cents for a in accounts if a.kind not in ("mortgage", "credit_card"))
    return Profile(
        household_id=spec.household_id,
        name=f"The {spec.surname} household",
        city=spec.city,
        segment="affluent" if assets >= AFFLUENT_FROM_CENTS else "mass_affluent",
        advisor_id=spec.advisor_id,
        covered=spec.advisor_id is not None,
        relationship_since=spec.relationship_since,
        members=[
            Person(name=f"{m.first_name} {spec.surname}", age=m.age, role=m.role, occupation=m.occupation)
            for m in spec.members
        ],
        risk_tolerance=spec.risk_tolerance,
        kyc_reviewed_on=spec.kyc_reviewed_on,
        goals=[
            Goal(
                goal_id=f"GOAL-{number}-{i}",
                kind=g.kind,
                label=g.label,
                target_amount=g.target_cents / 100,
                target_date=g.target_date,
                priority=i,
            )
            for i, g in enumerate(spec.goals, start=1)
        ],
        commitments=[
            Commitment(
                commitment_id=f"CMT-{number}-{i}", label=c.label, amount=c.amount_cents / 100, due_date=c.due_date
            )
            for i, c in enumerate(spec.commitments, start=1)
        ],
        life_events=[
            LifeEvent(event_id=f"EVT-{number}-{i}", kind=e.kind, label=e.label, date=e.date)
            for i, e in enumerate(spec.life_events, start=1)
        ],
        consent=Consent(marketing_opt_out=spec.marketing_opt_out, wealth_data_use=spec.wealth_data_use),
        declared_external_assets=(
            None if spec.declared_external_assets_cents is None else spec.declared_external_assets_cents / 100
        ),
        vulnerable_flag=spec.vulnerable_flag,
        last_contact_on=spec.last_contact_on,
    )


def _transactions(spec: HouseholdSpec, as_of: date, rng: random.Random) -> list[dict]:
    """24 months of transactions for one household, oldest window first."""
    # Each line falls on the same day of every window, as real bills and pay do.
    earners = [m for m in spec.members if m.monthly_pay_cents > 0]
    pay_offsets = [rng.randint(0, 27) for _ in earners]
    line_offsets = [rng.randint(0, 27) for _ in SPENDING_LINES]
    flow_offsets = [rng.randint(0, 27) for _ in spec.flows]

    # This household's own split of spending across the lines.
    raw = [weight * rng.uniform(0.9, 1.1) for _, weight, _, _ in SPENDING_LINES]
    weights = [w / sum(raw) for w in raw]
    housing_cents = round(spec.monthly_spending_cents * weights[0])

    rows: list[dict] = []
    for window in range(MONTHS - 1, -1, -1):
        window_end = shift_months(as_of, -window)

        for member, offset in zip(earners, pay_offsets, strict=False):
            pay = member.monthly_pay_cents
            if not spec.exact and window >= 12:
                pay = round(pay * 0.97)  # a pay rise a year ago
            retired = member.occupation == "Retired"
            rows.append(
                {
                    "date": window_end - timedelta(days=offset),
                    "amount_cents": pay,
                    "category": "pension" if retired else "salary",
                    "counterparty": "Pension provider" if retired else "Employer payroll",
                    "description": f"{'Pension income' if retired else 'Salary'} for {member.first_name}",
                }
            )

        month_total = spec.monthly_spending_cents
        if not spec.exact:
            month_total = round(month_total * rng.uniform(0.92, 1.08))
        amounts = [housing_cents]
        for weight in weights[1:-1]:
            amounts.append(round(month_total * weight * rng.uniform(0.9, 1.1)))
        amounts.append(month_total - sum(amounts))  # the last line makes the month exact
        for (category, _, counterparty, description), offset, amount in zip(
            SPENDING_LINES, line_offsets, amounts, strict=True
        ):
            rows.append(
                {
                    "date": window_end - timedelta(days=offset),
                    "amount_cents": -amount,
                    "category": category,
                    "counterparty": counterparty,
                    "description": description,
                }
            )

        for flow, offset in zip(spec.flows, flow_offsets, strict=False):
            if window < flow.months:
                rows.append(
                    {
                        "date": window_end - timedelta(days=offset),
                        "amount_cents": -flow.monthly_cents,
                        "category": TRANSFER_CATEGORY,
                        "counterparty": flow.firm,
                        "description": f"Monthly transfer to {flow.firm}",
                    }
                )

    for one_off in spec.one_offs:
        rows.append(
            {
                "date": shift_months(as_of, -one_off.months_ago),
                "amount_cents": one_off.amount_cents,
                "category": one_off.category,
                "counterparty": one_off.counterparty,
                "description": one_off.description,
            }
        )
    return rows
