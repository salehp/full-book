"""The six households fixed by hand. The demo depends on their exact numbers.

See docs/architecture/contracts.md, section 3. Amounts are in cents:
`214_000_00` is $214,000.00. The dates are the ones the contract names; they
assume AS_OF_DATE is 2026-12-15.
"""

from __future__ import annotations

from datetime import date

from ..text import shift_months
from .model import (
    CdSpec,
    CommitmentSpec,
    FlowSpec,
    GoalSpec,
    HouseholdSpec,
    LifeEventSpec,
    MemberSpec,
    OneOffSpec,
)


def fixed_households(as_of: date) -> dict[str, HouseholdSpec]:
    property_sale_date = shift_months(as_of, -3)
    specs = [
        # The live-demo household. Liquid cash $214,000. Floor is 6 x $9,800 + $48,000
        # = $106,800, so the most that can be invested is $107,200.
        HouseholdSpec(
            household_id="HH-0007",
            surname="Adeyemi-Clarke",
            city="Providence, RI",
            advisor_id=None,
            relationship_since=date(2014, 3, 10),
            members=[
                MemberSpec("Folasade", 46, "primary", "Hospital pharmacist", 9_400_00),
                MemberSpec("Martin", 48, "partner", "Civil engineer", 7_000_00),
                MemberSpec("Tobi", 18, "dependent"),
                MemberSpec("Imani", 15, "dependent"),
            ],
            risk_tolerance="balanced",
            kyc_reviewed_on=date(2026, 7, 8),
            checking_cents=34_000_00,
            savings_cents=180_000_00,
            monthly_spending_cents=9_800_00,
            exact=True,
            cds=[CdSpec(85_000_00, date(2027, 1, 20))],
            mortgage_cents=286_400_00,
            credit_card_cents=3_150_00,
            flows=[FlowSpec("Larkspur Securities", 2_500_00, 24)],
            goals=[
                GoalSpec("retirement", "Retire at 65", 1_300_000_00, date(2045, 6, 30)),
                GoalSpec("education", "University for Imani", 150_000_00, date(2029, 8, 15)),
            ],
            commitments=[
                CommitmentSpec("University tuition for Tobi", 48_000_00, date(2027, 8, 15)),
            ],
            life_events=[
                LifeEventSpec("child_starting_university", "Tobi started university", date(2026, 9, 1)),
            ],
            last_contact_on=date(2024, 2, 12),
        ),
        # The customer record is more than 12 months old. Only a data request may be made.
        HouseholdSpec(
            household_id="HH-0019",
            surname="Marchetti",
            city="Hartford, CT",
            advisor_id=None,
            relationship_since=date(2016, 9, 19),
            members=[
                MemberSpec("Paolo", 57, "primary", "Restaurant owner", 5_600_00),
                MemberSpec("Renata", 55, "partner", "Bookkeeper", 3_900_00),
            ],
            risk_tolerance="balanced",
            kyc_reviewed_on=date(2025, 6, 2),
            checking_cents=25_000_00,
            savings_cents=135_000_00,
            monthly_spending_cents=6_000_00,
            exact=True,
            credit_card_cents=1_900_00,
            flows=[FlowSpec("Tidewater Retirement", 1_200_00, 24)],
            goals=[
                GoalSpec("retirement", "Retire at 65", 450_000_00, date(2034, 6, 30)),
            ],
            last_contact_on=date(2023, 5, 30),
        ),
        # A good candidate who has opted out of marketing. No invitation may be drafted.
        HouseholdSpec(
            household_id="HH-0023",
            surname="Lindqvist-Osei",
            city="Minneapolis, MN",
            advisor_id=None,
            relationship_since=date(2013, 5, 6),
            members=[
                MemberSpec("Annika", 41, "primary", "Software architect", 11_200_00),
                MemberSpec("Kwabena", 43, "partner", "Orthodontist", 9_300_00),
                MemberSpec("Freya", 9, "dependent"),
            ],
            risk_tolerance="balanced",
            kyc_reviewed_on=date(2026, 3, 18),
            checking_cents=30_000_00,
            savings_cents=215_000_00,
            monthly_spending_cents=8_400_00,
            exact=True,
            cds=[CdSpec(60_000_00, date(2027, 2, 2))],
            mortgage_cents=402_000_00,
            credit_card_cents=5_200_00,
            flows=[FlowSpec("Quillmere Invest", 1_800_00, 24)],
            goals=[
                GoalSpec("retirement", "Retire at 65", 4_050_000_00, date(2050, 6, 30)),
                GoalSpec("education", "University for Freya", 160_000_00, date(2035, 8, 15)),
            ],
            marketing_opt_out=True,
        ),
        # Conservative. Floor is 6 x $5,200 = $31,200, so the most that can be
        # invested is $98,800, and only in the conservative portfolio.
        HouseholdSpec(
            household_id="HH-0031",
            surname="Baptiste",
            city="Charleston, SC",
            advisor_id=None,
            relationship_since=date(2008, 4, 14),
            members=[
                MemberSpec("Marie-Claire", 61, "primary", "School principal", 7_900_00),
            ],
            risk_tolerance="conservative",
            kyc_reviewed_on=date(2026, 5, 21),
            checking_cents=22_000_00,
            savings_cents=108_000_00,
            monthly_spending_cents=5_200_00,
            exact=True,
            cds=[CdSpec(50_000_00, date(2027, 2, 5))],
            retirement_cents=185_000_00,
            credit_card_cents=850_00,
            goals=[
                GoalSpec("retirement", "Retire at 67", 640_000_00, date(2032, 6, 30)),
            ],
        ),
        # Cash after a property sale. The amount to invest is above $250,000.
        HouseholdSpec(
            household_id="HH-0042",
            surname="Varga-Whitfield",
            city="Denver, CO",
            advisor_id=None,
            relationship_since=date(2019, 2, 11),
            members=[
                MemberSpec("Istvan", 52, "primary", "Commercial property broker", 14_000_00),
                MemberSpec("Joanna", 50, "partner", "Radiologist", 10_000_00),
                MemberSpec("Lena", 16, "dependent"),
            ],
            risk_tolerance="growth",
            kyc_reviewed_on=date(2026, 8, 27),
            checking_cents=60_000_00,
            savings_cents=630_000_00,
            monthly_spending_cents=12_500_00,
            exact=True,
            retirement_cents=120_000_00,
            credit_card_cents=7_800_00,
            flows=[FlowSpec("Tidewater Retirement", 1_500_00, 24)],
            one_offs=[
                OneOffSpec(
                    months_ago=3,
                    amount_cents=540_000_00,
                    category="property_sale",
                    counterparty="Property sale proceeds",
                    description="Proceeds from the sale of a second property",
                ),
            ],
            goals=[
                GoalSpec("retirement", "Retire at 65", 2_750_000_00, date(2039, 6, 30)),
                GoalSpec("education", "University for Lena", 200_000_00, date(2028, 8, 15)),
            ],
            life_events=[
                LifeEventSpec("property_sale", "Sold a second property", property_sale_date),
            ],
        ),
        # Already advised. Not in the overnight queue.
        HouseholdSpec(
            household_id="HH-0055",
            surname="Castellanos",
            city="San Antonio, TX",
            advisor_id="advisor-1",
            relationship_since=date(2011, 11, 7),
            members=[
                MemberSpec("Ricardo", 49, "primary", "Dentist", 9_800_00),
                MemberSpec("Valeria", 47, "partner", "Marketing director", 6_900_00),
                MemberSpec("Mateo", 12, "dependent"),
            ],
            risk_tolerance="balanced",
            kyc_reviewed_on=date(2026, 9, 10),
            checking_cents=18_000_00,
            savings_cents=78_000_00,
            monthly_spending_cents=7_100_00,
            exact=True,
            brokerage_cents=265_000_00,
            retirement_cents=145_000_00,
            mortgage_cents=338_000_00,
            credit_card_cents=2_600_00,
            goals=[
                GoalSpec("retirement", "Retire at 65", 3_000_000_00, date(2042, 6, 30)),
                GoalSpec("education", "University for Mateo", 140_000_00, date(2032, 8, 15)),
            ],
            last_contact_on=date(2026, 10, 21),
        ),
    ]
    return {spec.household_id: spec for spec in specs}
