# Follow-Up Agent

An agent that chases overdue invoices by email.
It sends the reminders, reads the replies, and acts on them.
A person steps in only when a decision is needed.

- It chases the 43 invoices in [invoices.csv](invoices.csv), using the steps in [playbook.json](playbook.json).
- It uses a real Gmail account to send and read emails.
- It has a web page, the workspace, where a person sees what needs a decision and acts on it.

## How to run it

### What you need

- Docker.
- A Gmail account for the agent.
- A second, different email account that plays the customers. It must accept `+` addresses, as Gmail does.
- An AI key from OpenRouter or OpenAI.

### 1. Start the app

```sh
docker compose up --build
```

Then open http://localhost:8080.

### 2. Set it up in the browser

The page asks for four things, and tries each one before it moves on:

1. **Gmail:** the account the agent sends from. There are two ways to connect it:
   - **Composio:** paste your Composio project key (it starts with `ak_`, and is under Project Settings, API Keys), then sign in on Google's page. The key must be allowed to use "proxy execute". The free plan is enough for about two weeks of running day and night: the agent looks for replies once a minute, because Composio counts every look.
   - **App password:** turn on 2-step verification, then make a password at https://myaccount.google.com/apppasswords.
2. **Test inbox:** the second account. `you@gmail.com` becomes `you+sharma.traders@gmail.com` and so on, one address per customer.
3. **AI key:** from OpenRouter or OpenAI.
4. **Review:** see the first email and choose how fast time runs.

Nothing is sent until you press **Start**.
Then the first 43 emails go out one at a time, about a minute apart, so your Gmail does not look like a spammer.
If Gmail still asks the agent to slow down, it sends nothing for an hour and says so on the page.

One business day takes an hour.
To see more at once, press "1 day" in the side menu to skip ahead.
**For a quick demo**, choose 5 seconds between emails and 1 minute per business day before you press Start.
The full cycle then takes about 20 minutes.

You can change all of this later in Settings.
If you prefer a file, copy [.env.example](.env.example) to `.env` before you start the app.

### 3. Reply as a customer

1. In the side menu, pause the test clock (on a phone it is in Settings), so you have time to type.
2. Open the customer inbox and reply to any reminder. [sample_replies.md](sample_replies.md) has 41 replies to copy.
3. Watch "Needs attention" and "Activity". The agent reads the reply within a minute (within seconds with an app password), even while the clock is paused.
4. Start the clock again, or skip a day, to see what happens next.

The clock starts on 21 December 2026, because the sample replies use dates close to it.

### Clock commands

Settings has these too, as buttons.

| Command | What it does |
|---|---|
| `docker compose exec worker python -m app.cli status` | Shows the business date and the invoice counts |
| `docker compose exec worker python -m app.cli pause` | Stops the clock |
| `docker compose exec worker python -m app.cli resume` | Starts it again |
| `docker compose exec worker python -m app.cli skip 3` | Jumps 3 days ahead |
| `docker compose exec worker python -m app.cli speed 30` | Makes one day take 30 seconds |

To stop, run `docker compose down`.
To clear the history but keep your connections, use "Start over" in Settings.
To delete everything, keys included, run `docker compose down -v`.

## How it works

```mermaid
flowchart LR
  inbox([Customer inbox]) --> read[Save and match the reply]
  read --> ai[AI says what it means]
  ai --> check[Code checks the answer]
  check --> rules[Code applies the rules]
  rules --> send[Send emails that are due]
  send --> inbox
  rules --> person([Person decides in the workspace])
  person --> rules
```

The worker does this loop every few seconds.
Everything is saved in Postgres, so it can stop and start without losing its place.

**The main idea: the AI only reads. Code decides.**

| The customer | The agent |
|---|---|
| Promises to pay | Records the date and amount, and stops chasing. If the date passes unpaid, a person gets it |
| Disputes the invoice | Records the reason, stops chasing, and a person gets it |
| Says they have paid | Stops chasing, and a person confirms the money |
| Says anything else | Logs it and keeps chasing |
| Never replies | A person gets it 3 days after the final notice |

- **Matching:** first by email thread, then by invoice number, then by sender. If none fits, a person chooses the invoice.
- **One reply, many invoices:** each invoice in a reply gets its own action.
- **Unsure answers:** a made-up quote, wrong invoice, wrong amount or wrong date is never acted on. A person gets the reply.
- **Money:** only a person can mark an invoice paid.
- **No double emails:** each email is saved before it is sent. After a crash, the agent looks in the Sent folder before it tries again.
- **Order:** replies are read before emails are sent, so a promise made now stops a reminder due now.

## Where things are

| Path | What it is |
|---|---|
| `backend/app/worker.py` | The loop |
| `backend/app/mailbox.py`, `composio.py` | The two ways to reach Gmail |
| `backend/app/inbox.py`, `outbox.py` | Matching replies, and sending emails |
| `backend/app/understand.py` | The AI prompt, and the checks on its answer |
| `backend/app/act.py`, `lifecycle.py` | The rules, and how the status is chosen |
| `backend/app/people.py`, `api.py` | What each workspace button does |
| `backend/app/setup.py` | Connecting the accounts, Start and Start over |
| `web/` | The workspace page |
| `db/schema.sql` | The tables |

More detail:

- [Design](docs/design.md): the parts, statuses and rules.
- [The right action for all 41 replies](docs/reply-decisions.md): what we decided, and why.
- [Checks and AI scores](docs/guardrails-and-evals.md): every safety check, and how well the AI reads.

## Tests

```sh
docker compose --profile test run --build --rm tests
```

- They use a separate database, a local mail server and a pretend Composio. They never touch Gmail and need no AI key.
- The whole-story tests run all 41 sample replies until every invoice is paid or closed.

To score the real AI on the 41 sample replies, put `LLM_API_KEY` in `.env`, then run:

```sh
docker compose --profile evals run --build --rm evals sample
```

GPT-4.1-mini got 41 of 41 right.
It also got 32 of 32 right on two sets of replies that we kept apart from the prompt.

## Choices we made

- **Test inbox only:** the agent refuses to email any address outside `CUSTOMER_INBOX`.
- **"Stop emailing me":** the money is still owed, so chasing goes on, and a person sees the request.
- **Second email:** if the customer already replied, the follow-up does not say "we haven't heard back". We added this text to `playbook.json`.
- **Extra status:** "Needs a decision" shows that the agent has stopped and is waiting for a person.

## Known limits

- The workspace has no login, so it opens only on the computer that runs it. Other websites cannot use it.
- Keys typed into the workspace are saved in its database as plain text. The page only ever shows their last 4 characters.
- Attachments are not read. A person can open them in Gmail.
- If a dispute ends in a credit note, the invoice amount is not lowered. A person closes the invoice instead.
- Gmail limits how many emails an account can send per day. One full cycle sends up to 129.
