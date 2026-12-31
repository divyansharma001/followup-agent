-- Follow-Up Agent tables.
-- Money is whole paise (1 rupee = 100 paise). Never decimals, so sums are exact.
-- "business" dates and times come from the app clock, which can run fast.
-- created_at columns are real time.

CREATE TYPE invoice_status AS ENUM (
  'chasing', 'promised', 'disputed', 'waiting_confirmation',
  'needs_decision', 'paid', 'closed'
);

CREATE TYPE reply_action AS ENUM ('promise', 'dispute', 'says_paid', 'request', 'other');

CREATE TYPE attention_type AS ENUM (
  'says_paid',        -- confirm the money arrived
  'dispute',          -- customer says something is wrong
  'promise_passed',   -- promised date went by unpaid
  'no_reply',         -- playbook ended, customer never replied
  'no_clear_answer',  -- playbook ended, customer replied but settled nothing
  'unread_reply',     -- the agent could not read the reply safely
  'send_failed',      -- the email could not be delivered
  'request',          -- a person must do something, chasing continues
  'unmatched_reply'   -- the agent could not tell which invoice it is about
);

-- One row. Lets business time run fast, pause and jump, and survive a restart.
CREATE TABLE clock (
  id               INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  real_anchor      TIMESTAMPTZ NOT NULL DEFAULT now(),
  business_anchor  TIMESTAMPTZ NOT NULL,
  seconds_per_day  INT NOT NULL CHECK (seconds_per_day > 0),
  paused           BOOLEAN NOT NULL DEFAULT false
);

-- What a person set in the workspace. These win over .env.
CREATE TABLE settings (
  name   TEXT PRIMARY KEY,
  value  TEXT NOT NULL
);

-- One row. How far into the agent's inbox we have read.
CREATE TABLE inbox_position (
  id           INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  account      TEXT NOT NULL,   -- a different account starts from its own end
  uid_validity BIGINT NOT NULL,
  last_uid     BIGINT NOT NULL
);

-- One row. The workspace shows it, so a stopped agent is never a surprise.
CREATE TABLE agent_health (
  id       INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  seen_at  TIMESTAMPTZ NOT NULL,
  problem  TEXT
);

CREATE TABLE customers (
  id             INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name           TEXT NOT NULL UNIQUE,
  contact_name   TEXT NOT NULL,
  contact_email  TEXT NOT NULL
);

CREATE TABLE invoices (
  invoice_no     TEXT PRIMARY KEY,
  customer_id    INT NOT NULL REFERENCES customers,
  amount_paise   BIGINT NOT NULL CHECK (amount_paise > 0),
  invoice_date   DATE NOT NULL,
  due_date       DATE NOT NULL,
  status         invoice_status NOT NULL DEFAULT 'chasing',
  -- Where this invoice is in the playbook.
  round          INT NOT NULL DEFAULT 1 CHECK (round > 0),
  steps_sent     INT NOT NULL DEFAULT 0 CHECK (steps_sent >= 0),
  -- When the next email, or the end-of-playbook check, is due.
  next_action_at TIMESTAMPTZ,
  close_note     TEXT,
  -- Only an invoice being chased may have something scheduled.
  CHECK ((status = 'chasing') = (next_action_at IS NOT NULL)),
  CHECK (status <> 'closed' OR (close_note IS NOT NULL AND length(trim(close_note)) > 0))
);
CREATE INDEX ON invoices (next_action_at) WHERE next_action_at IS NOT NULL;
CREATE INDEX ON invoices (customer_id);

CREATE TABLE sent_emails (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  invoice_no    TEXT NOT NULL REFERENCES invoices,
  round         INT NOT NULL,
  step          INT NOT NULL,
  message_id    TEXT NOT NULL UNIQUE,   -- ours, used to match the reply
  to_email      TEXT NOT NULL,
  subject       TEXT NOT NULL,
  body          TEXT NOT NULL,
  -- 'sending' is saved before we contact Gmail.
  -- 'cancelled' means the invoice changed before a retry.
  status        TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'failed', 'cancelled')),
  business_at   TIMESTAMPTZ NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  -- The same email can never be recorded twice.
  UNIQUE (invoice_no, round, step)
);

CREATE TABLE replies (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  message_id    TEXT NOT NULL UNIQUE,   -- the same reply is never handled twice
  in_reply_to   TEXT,
  customer_id   INT REFERENCES customers,
  from_email    TEXT NOT NULL,
  subject       TEXT NOT NULL,
  body          TEXT NOT NULL,          -- full original text
  new_text      TEXT NOT NULL,          -- without the quoted older emails
  attachments   TEXT[] NOT NULL DEFAULT '{}',  -- file names only
  automatic     BOOLEAN NOT NULL DEFAULT false,
  status        TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'done', 'failed')),
  attempts      INT NOT NULL DEFAULT 0,
  retry_at      TIMESTAMPTZ,            -- real time of the next AI try
  matched_by    TEXT CHECK (matched_by IN ('thread', 'invoice_no', 'sender', 'person')),
  ai_output     JSONB,                  -- exactly what the AI returned
  business_at   TIMESTAMPTZ NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON replies (status) WHERE status = 'new';

-- Which invoice a reply was matched to, before the AI reads it.
CREATE TABLE reply_invoices (
  reply_id      INT NOT NULL REFERENCES replies,
  invoice_no    TEXT NOT NULL REFERENCES invoices,
  PRIMARY KEY (reply_id, invoice_no)
);
CREATE INDEX ON reply_invoices (invoice_no);

-- What each reply means for each invoice. One reply can have many rows.
CREATE TABLE reply_actions (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  reply_id      INT NOT NULL REFERENCES replies,
  invoice_no    TEXT NOT NULL REFERENCES invoices,
  action        reply_action NOT NULL,
  amount_paise  BIGINT CHECK (amount_paise > 0),
  action_date   DATE,
  reason        TEXT NOT NULL,
  quote         TEXT NOT NULL           -- the customer's own words
);
CREATE INDEX ON reply_actions (invoice_no);

CREATE TABLE promises (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  invoice_no    TEXT NOT NULL REFERENCES invoices,
  reply_id      INT NOT NULL REFERENCES replies,
  amount_paise  BIGINT NOT NULL CHECK (amount_paise > 0),
  promised_date DATE NOT NULL,
  -- What should still be unpaid once this promise is kept.
  unpaid_after_paise BIGINT NOT NULL CHECK (unpaid_after_paise >= 0),
  status        TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'kept', 'passed', 'replaced', 'cancelled'))
);
CREATE INDEX ON promises (promised_date) WHERE status = 'active';

-- Money a person has confirmed. The agent never writes here by itself.
CREATE TABLE payments (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  invoice_no    TEXT NOT NULL REFERENCES invoices,
  amount_paise  BIGINT NOT NULL CHECK (amount_paise > 0),
  tds_paise     BIGINT NOT NULL DEFAULT 0 CHECK (tds_paise >= 0),
  note          TEXT,
  business_at   TIMESTAMPTZ NOT NULL
);
CREATE INDEX ON payments (invoice_no);

-- The "Needs attention" list.
CREATE TABLE attention_items (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  type          attention_type NOT NULL,
  invoice_no    TEXT REFERENCES invoices,
  reply_id      INT REFERENCES replies,
  reason        TEXT NOT NULL,
  opened_at     TIMESTAMPTZ NOT NULL,
  resolved_at   TIMESTAMPTZ,
  resolution    TEXT,                   -- what the person chose
  note          TEXT,
  -- Only an unmatched reply may have no invoice.
  CHECK (invoice_no IS NOT NULL OR type = 'unmatched_reply'),
  CHECK ((resolved_at IS NULL) = (resolution IS NULL))
);
-- At most one open item of each kind per invoice. Requests can stack up.
CREATE UNIQUE INDEX one_open_item_per_type ON attention_items (invoice_no, type)
  WHERE resolved_at IS NULL AND type <> 'request';

-- Everything that happened, and why.
CREATE TABLE activity (
  id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  invoice_no    TEXT REFERENCES invoices,
  reply_id      INT REFERENCES replies,
  actor         TEXT NOT NULL CHECK (actor IN ('agent', 'person')),
  event         TEXT NOT NULL,
  reason        TEXT NOT NULL CHECK (length(trim(reason)) > 0),
  business_at   TIMESTAMPTZ NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON activity (invoice_no, id);

-- History can be added to, never changed.
CREATE FUNCTION block_activity_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'activity rows cannot be changed or deleted';
END $$;
CREATE TRIGGER activity_is_add_only BEFORE UPDATE OR DELETE ON activity
  FOR EACH ROW EXECUTE FUNCTION block_activity_change();
