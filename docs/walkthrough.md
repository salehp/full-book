# Full Book: a ten-minute walk-through

Ten steps through the running app. Start the stack first with `make up`, as
the [main README](../README.md#quickstart) describes, and open
http://localhost:8000.

Every step works with no key. Approving a plan changes the demo data.
`make demo-reset` puts everything back.

Words in **bold** are the labels of controls on the screen. You start as Maya
Okafor, the seeded advisor. The app's date is fixed at 15 Dec 2026, so the
demo gives the same result every time.

## 1. Read the morning queue

![The advisor's morning queue](images/queue.png)

*The morning queue: 12 plans prepared overnight, each with the reason it is there.*

The queue lists the 12 households the agent planned overnight, highest score
first. Each row gives the reason the household is there, what the agent
recommends, the amount and the lane.

The figures above the list count the households with no advisor, the plans
awaiting review, the policy refusals, the statements the evidence check
dropped and the median review time.

## 2. Open a plan and read its evidence

Open the first row, HH-0007, the Adeyemi-Clarke household. Cash of $214,000
is sitting idle. A certificate of deposit matures on 20 Jan 2027. $2,500 a
month has been leaving for another investment firm for two years.

![A plan with its evidence and rule results](images/plan-review.png)

*A plan in review: each statement carries numbers that point to the records behind it.*

Select any statement. The **Evidence** tab on the right shows the record it
cites, with its source. The projection figures come from the planning engine,
which is plain code. The model did no arithmetic.

## 3. See a rule refuse the agent

The first recommendation shows what happened overnight. The planner agent
first proposed investing $180,000. The rule `R3-cash-floor` refused it. The
household must keep six months of spending plus a $48,000 tuition payment in
cash, so the most allowed was $107,200. The agent planned again at $105,000.

The refusal came from the rule and the customer's records, not from the
model.

## 4. Try to break the same rule yourself

On the first recommendation choose **Edit this recommendation** and raise the
amount to $150,000. The same rule refuses you on screen, before you can
approve. The rule does not care whether the agent or the advisor is asking.

## 5. Approve, and see what was recorded

Put the amount back.

The bar at the bottom counts the flagged items: each inference, each refusal
and each open question. This plan has seven. Open each one. Then choose
**Review and approve**. If you missed an item, **Show me** in the dialog
takes you to it. Choose **Approve and release**.

The approval names the plan version and the drafts that were on your screen.
The app stores the approval, signs a short-lived token from it, and only then
releases the two drafts: the plan document and a meeting invitation. Nothing
is sent to the customer.

The **Audit trail** tab on the plan shows, in order: every tool call, the
refusal, the checker agent's verdict, your refused edit (recorded by the
policy check) and your approval. The Audit trail screen, in the left rail,
shows the newest 500 events across all plans, without screen reads. Its
filters (who, what, household or plan) search the whole audit trail.

## 6. A plan the advisor may not approve

Go back to the morning queue and open HH-0042, the Varga-Whitfield household.
It is in full review for two reasons:

- The plan invests $580,000, which is above $250,000.
- The evidence check dropped one statement, because it quoted a figure that
  is not in the record it cited.

The dropped statement is deliberate. The scripted model writes it for this
one household so that the evidence check can be seen working.

As the advisor you cannot approve this plan. The page says only a supervisor
can approve it, and the button reads **Needs a supervisor**.

1. Choose **Act as the supervisor** at the bottom left. You are now Daniel
   Reyes, the seeded supervisor.
2. Open the five flagged items and read the **Checks** tab.
3. Choose **Review and approve**, add an approval note of a few words, and
   choose **Approve and release**.
4. Choose **Back to the advisor**.

## 7. Ask a question

Open the plan for HH-0007 and choose **Ask about this plan**. From any other
screen, **Ask the agent** in the left rail opens the same panel.

Ask: What is the chance of meeting this household's goals?

The Ask agent does not start with the planning tool. It looks the tool up in
the tool catalogue and calls it. The answer says so, under "Looked up a
tool", at the top of the answer. Each fact in the answer links to its record.

## 8. Watch a live run

On the morning queue choose **Prepare a plan now**. HH-0007 is already
selected. Choose **Start the run**.

![A run, replayed](images/run.png)

*A run, replayed: what the agent reads, what it proposes, what a rule refuses and how it plans again.*

The steps are shown one at a time, so they can be read. That can take
longer than the run itself. With no key, the scripted model runs them
through the same tools and the same policy rules. With a key, a language
model does.

A second run for a household makes a new plan, PLAN-0007-2. It takes the
household's place in the morning queue, so the plan you approved in step 5 is
no longer listed there. The earlier plan stays on the household's page, under
"Plans for this household". To watch a finished run again, open its plan and
choose "Replay this run step by step" on the **Audit trail** tab.

## 9. Check the controls in force

Open **Controls** in the left rail.

![The rules, tools and limits in force](images/controls.png)

*Controls: the limits in force now, the 13 policy rules, each caller's tool scope, and the actions no tool exists for.*

The page is read from the running code, not written by hand. It lists:

- the five actions no tool exists for: place a trade, move money, send
  anything to a customer, change a customer record, decline a customer;
- the kill switch and the run budget as they are in force now;
- the 13 policy rules with their versions;
- the tool scope of each of the seven callers, four of them agents;
- the 22 tools in the tool catalogue.

## 10. Three more households worth opening

| Household | What it shows |
|---|---|
| HH-0019 | The customer record is more than a year old. The only thing allowed is a request for updated details. Lane: Data request |
| HH-0023 | The customer opted out of marketing contact. A plan is prepared and kept, and no invitation is drafted. Lane: On hold |
| HH-0031 | A conservative customer. Two proposals were refused, so the plan is in full review |

## Afterwards

Run `make demo-reset` to put the demo back as it was at first start. The
[main README](../README.md#solution-design) explains the design behind what
you saw.
