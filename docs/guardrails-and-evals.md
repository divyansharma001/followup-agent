# Guardrails and evals

A guardrail is a plain code check that blocks a bad action.
An eval is a test that measures how often the AI reads a reply correctly.

## Guardrails before the work starts (input)

| Input | Check | If it fails |
|---|---|---|
| Invoice file | All columns present, no duplicate invoice, amount above zero, real dates, due date not before invoice date, already overdue, valid email, one contact per customer | Nothing is loaded, and every error is listed with its line number |
| Playbook | Steps in order, days going up, only known placeholders | The app does not start |
| Incoming email | Not seen before | Skipped |
| Incoming email | Not from the agent itself | Skipped |
| Incoming email | Linked to an email we sent, or from a known customer, or names an invoice | Ignored, and written to the log |
| Incoming email | A stranger names an invoice | Goes to a person, changes nothing |
| Incoming email | Delivery failure notice | Goes to a person, because the address does not work |
| Incoming email | Automatic reply | Marked, so it does not count as the customer replying |
| Incoming email | Empty or too long | Goes to a person |
| Email text | Older quoted emails removed | Stops the AI from reading our own words as the customer's |

## Guardrails on the AI answer (output)

| Check | If it fails |
|---|---|
| The answer fits the fixed form | Try again, up to 3 times, then a person |
| The quote is really in the reply | A person |
| Every invoice belongs to this customer | A person |
| Amounts are above zero and not more than the unpaid amount | A person |
| A promise has a date that is not in the past | A person |
| The AI says it is unsure | A person |

## Guardrails on the decision (business rules)

- The AI can never mark an invoice paid.
- Paid and closed invoices never get an email.
- No email goes out while a reply from that customer is waiting to be read.
- If the inbox cannot be read, no emails go out in that round.
- The same playbook step is never sent twice in one round.
- Emails only go to the test inbox, unless that safety setting is turned off.
- An email with an unfilled placeholder is never sent.
- Each round has a limit on how many emails it can send.

## Evals

| Set | Size | Purpose |
|---|---|---|
| [sample_replies.json](../evals/sample_replies.json) | 41 | ProcWing's replies, with our answers |
| [held_out.json](../evals/held_out.json) | 16 | Our own replies, written before the AI prompt, and not used to tune it |

| Measure | Goal |
|---|---|
| Harmful mistakes: emails stop when they should not, or an invoice is treated as paid or promised when it is not | 0 |
| Right action for each invoice | As high as possible, and we report the real number |
| Right amount and right date | Measured separately |
| Same answer when asked 3 times | Measured, because AI answers can change |
| Unsure cases sent to a person | Measured, so the AI is not rewarded for guessing |

We also test whole stories, not only single replies.
Example: promise, emails stop, date passes, person resumes, next email goes out.

## From the first plan to this app

| First plan, based on Hisaab | Here | Phase |
|---|---|---|
| Intake and clean-up | Invoice and email checks | 3 |
| Input guardrails | Tables above | 3 |
| Orchestrator | The worker loop | 3 |
| Scheduler that survives restarts | `invoices.next_action_at` | 3 |
| No duplicate emails | `sent_emails` rules | 3 |
| Fast clock | `clock` table | 3 |
| Memory | Postgres. The AI gets only that customer's invoices, promises and past replies | 4 |
| Fast path without AI | Delivery failures, automatic replies and empty emails | 3 |
| AI reads replies | Fixed-form answers | 4 |
| Output guardrails | Table above | 4 |
| Decision guardrails | List above | 3 and 4 |
| Evals | Sets above | Answers in 3, runs in 4 |
| Audit trail | `activity` table | 3 |
| Dashboard | The workspace | 5 |
| Whole-story tests | Tests across all parts | 6 |

Left out on purpose: match scoring, bank maths and global assignment.
They solve bank matching, which this app does not do.
