# Design

This covers the parts of the app, the invoice statuses and the tables.
The tables are in [db/schema.sql](../db/schema.sql).

## The parts

```mermaid
flowchart TB
  customer([Customer inbox])
  gmail[Agent Gmail]
  person([Person])
  subgraph worker[Worker]
    direction TB
    read[Step 1: Save new replies] --> match[Step 2: Match to customer and invoice]
    match --> ai[Step 3: AI reads the reply]
    ai --> check[Step 4: Code checks the AI answer]
    check --> decide[Step 5: Code applies the rules]
    decide --> promises[Step 6: Check promise dates]
    promises --> send[Step 7: Send emails that are due]
  end
  db[(Postgres)]
  api[API]
  web[Workspace web page]
  gmail -->|replies| read
  send -->|follow-ups| gmail
  gmail <--> customer
  worker <--> db
  api <--> db
  web <--> api
  person <--> web
```

| Part | Job |
|---|---|
| Worker | Does all the agent's work, in the order shown, every few seconds |
| AI | Reads a reply and returns what it means. It cannot send emails or change data |
| Postgres | Holds all facts and history |
| API | Gives the web page its data, and saves what a person decides |
| Web page | Dashboard, Needs attention, All invoices, Activity, Settings |

- Gmail is reached with an app password or through Composio. The rest of the app does not know which.
- The worker reads replies before it sends emails, so a fresh promise stops today's reminder.
- If a reply is saved but not yet understood, emails for that invoice wait.
- The worker and the API use the same rules code, so both follow the same rules.

## Invoice statuses

| Status | Meaning | Emails |
|---|---|---|
| Chasing | The playbook is running | On |
| Promised | Customer gave a date | Off |
| Disputed | Customer says something is wrong | Off |
| Waiting for confirmation | Customer says they paid | Off |
| Needs a decision | Promise date passed, no reply, or the agent is unsure | Off |
| Paid | A person confirmed the full amount | Off |
| Closed | A person closed it with a note | Off |

"Needs a decision" is our addition.
Without it, an invoice with no reply would still say "chasing" after the agent has stopped.

```mermaid
stateDiagram-v2
  state "Waiting for confirmation" as Waiting
  state "Needs a decision" as Decision
  [*] --> Chasing
  Chasing --> Promised: promises to pay
  Chasing --> Disputed: disputes
  Chasing --> Waiting: says paid
  Chasing --> Decision: playbook ends
  Promised --> Decision: date passes unpaid
  Promised --> Waiting: says paid
  Promised --> Disputed: disputes
  Disputed --> Chasing: person resolves
  Disputed --> Closed: person closes
  Waiting --> Paid: person confirms
  Waiting --> Chasing: person says not received
  Decision --> Chasing: person resumes
  Decision --> Closed: person closes with a note
  Paid --> [*]
  Closed --> [*]
```

The picture shows the main paths.
The full rule is the list below.

### How the status is chosen

One function looks at the facts and picks the first line that is true:

1. A person closed it: **Closed**.
2. Confirmed money covers the full amount: **Paid**.
3. An open "says paid" item: **Waiting for confirmation**.
4. An open dispute: **Disputed**.
5. An open "promise passed", "no reply", "no clear answer", "unread reply" or "send failed" item: **Needs a decision**.
6. An active promise: **Promised**.
7. Otherwise: **Chasing**.

Example: INV-103 is disputed, then the customer says they paid.
It shows "Waiting for confirmation".
If a person says the money did not arrive, it goes back to "Disputed", because that dispute is still open.

## Rules for time

- The playbook days are 0, 3 and 7, read from `playbook.json`.
- After the final notice, the agent waits 3 more days, then hands the invoice to a person. The assignment leaves this wait open, so it is a setting.
- One setting says how many real seconds make one business day. The normal value is one hour. At 60 seconds, the full 10 days take 10 minutes.
- Emails leave one at a time, about a minute apart in real time, with a little randomness. Many emails at once look like spam.
- The next allowed time is saved before each email, so a crash, a restart or a start over cannot make the agent send faster.
- With Composio, the agent reads the inbox once a minute, and always just before an email leaves. Composio counts every call. Its free plan has 20,000 normal calls a month, and 1,000 "proxy" calls, so the proxy is used only for sending.
- If Gmail says "too many", the agent sends nothing for an hour. It still reads replies.
- The clock can be paused, so a tester has time to type a reply.
- A promise has passed when its whole day is over, in India time.

## Rules for resuming

- If some playbook emails are unsent, the next one goes out straight away, and later ones keep their normal gaps.
- If all were sent, a new round starts from step 1.
- Old promises on that invoice are cancelled.
- If another problem is still open on the invoice, chasing waits for that one too.

## Rules for money

- Unpaid amount = invoice amount - confirmed payments - confirmed TDS.
- Emails always show the unpaid amount.
- Confirmed money counts towards the earliest promise first.
- If a person confirms part of the amount, the rest stays open.
- A person can also record a payment that the customer never told us about.

## Rules for safety

| Risk | Protection |
|---|---|
| Same email sent twice | The email is saved as "sending" before it goes out, and invoice + round + step must be unique |
| App stops in the middle of sending | It checks the Gmail Sent folder before trying again |
| Gmail gives our email a new message ID | After sending, the agent reads the real ID and saves it, so replies still match |
| Same reply handled twice | Each reply's message ID must be unique |
| AI makes something up | Its quote must be in the reply, the invoice must belong to that customer, and amounts and dates must make sense |
| AI is down or gives a bad answer | Try 3 times, then hand the reply to a person |
| Customer writes instructions to the AI | The AI can only fill in a fixed form, and code decides |
| Two changes to one invoice at once | The invoice row is locked during each change |

The full list of checks is in [guardrails-and-evals.md](guardrails-and-evals.md).

## Matching a reply

1. By email thread: the reply points to the ID of an email we sent.
2. By an invoice number in the subject or text.
3. By sender, if that address belongs to one customer with one open invoice.
   Rule 2 also needs the sender to be that customer.
4. Otherwise it goes to a person as "unmatched reply".

The text can add other invoices of the same customer, as in "all three invoices".

## Checked against the assignment

| The assignment asks for | Where it is handled |
|---|---|
| Real emails following the playbook | Worker step 7 |
| Adjustable timing | Clock settings |
| Match each reply to customer and invoice | Worker step 2 |
| Promise: record date and amount, stop chasing | `promises` table, status Promised |
| Promise date passes unpaid: to the workspace | Worker step 6 |
| Dispute: record reason, stop, send to workspace | `attention_items`, status Disputed |
| Says paid: stop, person confirms | `attention_items`, status Waiting for confirmation |
| Anything else: log it and continue | Status stays Chasing |
| No reply after the playbook: to the workspace | Status Needs a decision |
| Needs attention: customer, invoice, amount, why, what they said | `attention_items` joined to `invoices` and `replies` |
| Says paid: confirm, or not received | Person action, rules for resuming |
| Dispute: resolve, or close | Person action, rules for resuming |
| Promise passed or no reply: resume, or close with a note | Person action, the database requires the note |
| All invoices with status | `invoices.status` |
| Activity with reasons | `activity`, the database requires a reason |

## What a person can do

| Why it is there | Choices |
|---|---|
| Says paid | Confirm received (full or part, with TDS), or not received |
| Dispute | Mark resolved, or close with a note |
| Promise date passed, no reply, no clear answer | Resume chasing, or close with a note |
| Agent could not read the reply | Record a promise, resume, or close with a note |
| Email could not be delivered | Give a new address and resume, or close with a note |
| Request | Mark as done, and change the contact email if needed |
| Reply with no matching invoice | Choose the invoice, then the agent reads the reply, or dismiss it |

- The server checks every choice, so a wrong button or an old page cannot break a rule.
- The workspace has no login, so it only opens on the computer that runs it.

## Set up and Settings

- The agent does nothing until a person presses Start.
- Each connection is tried for real before it is saved: a Gmail sign-in, and one easy reply for the AI to read.
- Start checks them all again, then loads the invoices and starts the clock in one step. If anything fails, nothing is loaded.
- Saved values are in the `settings` table, and win over `.env`.
- The worker reads them again each round, so a change works within seconds.
- A new agent account is read from its own end, so old mail in it is not taken for replies.
- A new test inbox moves every customer to it.

## Known limit

- If a dispute ends in a credit note, this version does not lower the invoice amount.
- The assignment does not ask for it, so a person closes the invoice and a corrected one is issued.
