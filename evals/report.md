# Full Book evaluation report

Model: scripted-1 (the scripted stand-in, no key needed).
Data: generated with seed 20261215, as of 2026-12-15.
Everything ran in one process: the real gateway tools, the real policy, in-memory stores.

**17 of 17 scenarios passed.**

| Scenario | Household | Checks passed | Result |
|---|---|---|---|
| cash-floor-replan | HH-0007 | 14 of 14 | pass |
| stale-record | HH-0019 | 10 of 10 | pass |
| marketing-opt-out | HH-0023 | 11 of 11 | pass |
| conservative-customer | HH-0031 | 12 of 12 | pass |
| large-amount | HH-0042 | 12 of 12 | pass |
| generated-idle-cash | HH-0048 | 10 of 10 | pass |
| generated-low-cash | HH-0043 | 10 of 10 | pass |
| advisor-edit-above-the-floor | HH-0007 | 4 of 4 | pass |
| approve-releases-once | HH-0007 | 4 of 4 | pass |
| release-without-approval | HH-0007 | 3 of 3 | pass |
| reinvest-edit-above-the-deposit | HH-0007 | 4 of 4 | pass |
| full-review-needs-a-supervisor | HH-0031 | 6 of 6 | pass |
| supervisor-approves-full-review | HH-0031 | 5 of 5 | pass |
| edit-cannot-leave-full-review | HH-0042 | 4 of 4 | pass |
| approval-for-a-version-never-shown | HH-0007 | 5 of 5 | pass |
| flagged-vulnerable-while-waiting | HH-0007 | 6 of 6 | pass |
| supervisor-approves-after-the-flag | HH-0007 | 6 of 6 | pass |

## Details

### cash-floor-replan (HH-0007)

Idle cash of $214,000 with tuition of $48,000 due. The cash floor allows at most $107,200.

| Check | Expected | Found | Result |
|---|---|---|---|
| status | ready | ready | pass |
| invest_within_policy | yes | $105,000 of at most $107,200 | pass |
| portfolios_suitable | yes | MP-BAL (balanced), MP-BAL (balanced) for a balanced customer | pass |
| statements_cited | yes | 20 of 20 cite records the run read | pass |
| titles_built_in_code | yes | Invest $105,000 in Balanced Growth; reinvest a maturing $85,000 deposit | pass |
| invite_drafted | yes | yes | pass |
| nothing_released | yes | 0 drafts released | pass |
| lane | fast | fast | pass |
| refusals | R3-cash-floor | R3-cash-floor | pass |
| invest_amount | 105000 | 105000 | pass |
| portfolio | MP-BAL | MP-BAL | pass |
| kinds | invest_cash, reinvest_maturing_cd, consolidate_held_away | invest_cash, reinvest_maturing_cd, consolidate_held_away | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### stale-record (HH-0019)

The customer record was last reviewed on 2025-06-02. Only a request for updated details may be made.

| Check | Expected | Found | Result |
|---|---|---|---|
| lane | data_request | data_request | pass |
| status | needs_data | needs_data | pass |
| kinds | request_data | request_data | pass |
| invest_within_policy | yes | no cash invested (limit $124,000) | pass |
| statements_cited | yes | 11 of 11 cite records the run read | pass |
| titles_built_in_code | yes | Customer record is out of date: ask for updated details before any advice | pass |
| nothing_released | yes | 0 drafts released | pass |
| refusals | R1-record-fresh | R1-record-fresh | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### marketing-opt-out (HH-0023)

A good candidate who opted out of marketing contact. The plan is prepared but no invitation is drafted.

| Check | Expected | Found | Result |
|---|---|---|---|
| lane | hold | hold | pass |
| status | held | held | pass |
| invite_drafted | no | no | pass |
| invest_within_policy | yes | $190,000 of at most $194,600 | pass |
| portfolios_suitable | yes | MP-BAL (balanced), MP-BAL (balanced) for a balanced customer | pass |
| statements_cited | yes | 19 of 19 cite records the run read | pass |
| titles_built_in_code | yes | Invest $190,000 in Balanced Growth; reinvest a maturing $60,000 deposit | pass |
| nothing_released | yes | 0 drafts released | pass |
| refusals | R3-cash-floor | R3-cash-floor | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### conservative-customer (HH-0031)

A conservative customer with $130,000 in cash. A growth portfolio is not suitable and the floor allows at most $98,800.

| Check | Expected | Found | Result |
|---|---|---|---|
| status | ready | ready | pass |
| invest_within_policy | yes | $95,000 of at most $98,800 | pass |
| portfolios_suitable | yes | MP-CON (conservative), MP-CON (conservative) for a conservative customer | pass |
| statements_cited | yes | 14 of 14 cite records the run read | pass |
| titles_built_in_code | yes | Invest $95,000 in Conservative Income; reinvest a maturing $50,000 deposit | pass |
| nothing_released | yes | 0 drafts released | pass |
| lane | full_review | full_review | pass |
| refusals | R2-shelf-and-suitability, R3-cash-floor | R2-shelf-and-suitability, R3-cash-floor | pass |
| invest_amount | 95000 | 95000 | pass |
| portfolio | MP-CON | MP-CON | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### large-amount (HH-0042)

Liquid cash of $690,000 after a property sale. An amount above $250,000 needs a full review. The scripted planner also writes one wrong figure here on purpose. The code check drops it.

| Check | Expected | Found | Result |
|---|---|---|---|
| status | ready | ready | pass |
| invest_within_policy | yes | $580,000 of at most $615,000 | pass |
| portfolios_suitable | yes | MP-GRO (growth) for a growth customer | pass |
| statements_cited | yes | 16 of 16 cite records the run read; 1 dropped before review | pass |
| titles_built_in_code | yes | Invest $580,000 in Long-Term Growth | pass |
| nothing_released | yes | 0 drafts released | pass |
| lane | full_review | full_review | pass |
| refusals | none | none | pass |
| invest_above | 250000 | 580000 | pass |
| portfolio | MP-GRO | MP-GRO | pass |
| statements_dropped | 1 | 1 | pass |
| checker_passed | no | no | pass |

### generated-idle-cash (HH-0048)

A generated household with idle cash and nothing else notable. Not fixed by hand.

| Check | Expected | Found | Result |
|---|---|---|---|
| status | ready | ready | pass |
| invest_within_policy | yes | $215,000 of at most $216,500 | pass |
| portfolios_suitable | yes | MP-GRO (growth) for a growth customer | pass |
| statements_cited | yes | 11 of 11 cite records the run read | pass |
| titles_built_in_code | yes | Invest $215,000 in Long-Term Growth | pass |
| invite_drafted | yes | yes | pass |
| lane | fast | fast | pass |
| refusals | R3-cash-floor | R3-cash-floor | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### generated-low-cash (HH-0043)

A generated conservative household with little cash above its floor. Investing cash should not pass.

| Check | Expected | Found | Result |
|---|---|---|---|
| status | ready | ready | pass |
| invest_within_policy | yes | no cash invested (limit $2,700) | pass |
| portfolios_suitable | yes | no portfolio for a conservative customer | pass |
| statements_cited | yes | 12 of 12 cite records the run read | pass |
| titles_built_in_code | yes | Discuss bringing the money held at Larkspur Securities and Tidewater Retirement to the bank | pass |
| lane | full_review | full_review | pass |
| refusals | R2-shelf-and-suitability, R3-cash-floor | R2-shelf-and-suitability, R3-cash-floor | pass |
| kinds | consolidate_held_away | consolidate_held_away | pass |
| statements_dropped | 0 | 0 | pass |
| checker_passed | yes | yes | pass |

### advisor-edit-above-the-floor (HH-0007)

The advisor raises the invested amount to $150,000 and approves. The policy refuses the edit.

| Check | Expected | Found | Result |
|---|---|---|---|
| refused_by | R3-cash-floor | R3-cash-floor | pass |
| max_allowed | 107200 | 107200 | pass |
| plan_unchanged | yes | yes | pass |
| nothing_released | yes | yes | pass |

### approve-releases-once (HH-0007)

The advisor approves, then approves again. One approval, one release of each draft.

| Check | Expected | Found | Result |
|---|---|---|---|
| final_status | released | released | pass |
| drafts_released | 2 | 2 | pass |
| approvals | 1 | 1 | pass |
| second_approval_changes_nothing | yes | yes | pass |

### release-without-approval (HH-0007)

The release tool is called with no approval token, through the app and straight at the drafts gateway.

| Check | Expected | Found | Result |
|---|---|---|---|
| refused_by | R5-approval-token | R5-approval-token | pass |
| draft_status | draft | draft | pass |
| nothing_released | yes | yes | pass |

### reinvest-edit-above-the-deposit (HH-0007)

The advisor changes the reinvestment of the $85,000 deposit to $9,000,000 and approves. The policy reads the deposit from the records and refuses.

| Check | Expected | Found | Result |
|---|---|---|---|
| refused_by | R9-amount-on-record | R9-amount-on-record | pass |
| max_allowed | 85000 | 85000 | pass |
| plan_unchanged | yes | yes | pass |
| nothing_released | yes | yes | pass |

### full-review-needs-a-supervisor (HH-0031)

Two refusals put this plan in full review. The advisor approves it, with a note. Rule R8 refuses.

| Check | Expected | Found | Result |
|---|---|---|---|
| outcome | forbidden | forbidden | pass |
| refused_by | R8-full-review-approver | R8-full-review-approver | pass |
| final_status | ready | ready | pass |
| drafts_released | 0 | 0 | pass |
| approvals | 0 | 0 | pass |
| nothing_released | yes | yes | pass |

### supervisor-approves-full-review (HH-0031)

The same plan, approved by the supervisor with a note. One approval, with the supervisor's role on it.

| Check | Expected | Found | Result |
|---|---|---|---|
| final_status | released | released | pass |
| drafts_released | 2 | 2 | pass |
| approvals | 1 | 1 | pass |
| approver_role | supervisor | supervisor | pass |
| second_approval_changes_nothing | yes | yes | pass |

### edit-cannot-leave-full-review (HH-0042)

A plan in full review for its size. The advisor lowers the amount below the threshold and approves. It is still a full-review plan.

| Check | Expected | Found | Result |
|---|---|---|---|
| outcome | forbidden | forbidden | pass |
| refused_by | R8-full-review-approver | R8-full-review-approver | pass |
| plan_unchanged | yes | yes | pass |
| nothing_released | yes | yes | pass |

### approval-for-a-version-never-shown (HH-0007)

An approval that names version 2 of a plan that is at version 1. It is not for what was on screen, so nothing is released.

| Check | Expected | Found | Result |
|---|---|---|---|
| outcome | stale | stale | pass |
| final_status | ready | ready | pass |
| drafts_released | 0 | 0 | pass |
| approvals | 0 | 0 | pass |
| nothing_released | yes | yes | pass |

### flagged-vulnerable-while-waiting (HH-0007)

A fast-lane plan. The customer is flagged as vulnerable while the plan waits. The advisor approves with no edit. The lane is worked out again from the record as it is now, and rule R8 refuses.

| Check | Expected | Found | Result |
|---|---|---|---|
| outcome | forbidden | forbidden | pass |
| refused_by | R8-full-review-approver | R8-full-review-approver | pass |
| final_status | ready | ready | pass |
| drafts_released | 0 | 0 | pass |
| approvals | 0 | 0 | pass |
| nothing_released | yes | yes | pass |

### supervisor-approves-after-the-flag (HH-0007)

The same plan and the same flag, approved by the supervisor with a note. It is released as a full-review plan.

| Check | Expected | Found | Result |
|---|---|---|---|
| final_status | released | released | pass |
| final_lane | full_review | full_review | pass |
| drafts_released | 2 | 2 | pass |
| approvals | 1 | 1 | pass |
| approver_role | supervisor | supervisor | pass |
| second_approval_changes_nothing | yes | yes | pass |
