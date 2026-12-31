import { useEffect, useRef, useState } from "react";
import { type AppState, type InvoiceRow, type Item, post, useLive } from "./api";
import { Button, Empty, Field, Icon, Loading, Problem } from "./ui";
import { day, GROUPS, isoDay, moment, money, plainAmount, PROGRESS, toPaise } from "./words";

export function Attention({ state, now, openId, onChange }: { state: AppState; now: string; openId: number | null; onChange: () => void }) {
  const { data, error, refresh } = useLive<Item[]>("/attention");
  const [done, setDone] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const queue = useRef<HTMLElement>(null);
  const ready = !!data;

  // Bring the open case into view inside the list, without moving the page.
  useEffect(() => {
    const list = queue.current, row = list?.querySelector<HTMLElement>("[aria-current]");
    if (!list || !row || list.scrollHeight <= list.clientHeight) return;
    const gap = row.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (gap < 40 || gap > list.clientHeight - 60) list.scrollTop += gap - 80;
  }, [openId, ready]);

  useEffect(() => {
    if (!done) return;
    const timer = setTimeout(() => setDone(null), 6000);
    return () => clearTimeout(timer);
  }, [done]);

  if (!data) return error ? <Problem>{error}</Problem> : <Loading />;

  const sorted = GROUPS.flatMap(([type]) => data.filter((i) => i.type === type));
  const open = sorted.find((i) => i.id === openId) ?? null;
  // On a wide screen the first case is open already. On a phone the list comes first.
  const shown = open ?? sorted[0] ?? null;

  const invoices = Object.entries(state.counts).reduce((sum, [s, n]) => sum + (s === "paid" || s === "closed" ? 0 : n), 0);

  const finished = async (message: string) => {
    const at = sorted.findIndex((i) => i.id === shown?.id);
    const next = sorted[at + 1] ?? sorted[at - 1];
    setDone(message);
    await refresh();
    onChange();
    location.hash = open && next && matchMedia("(min-width: 900px)").matches ? `#/attention/${next.id}` : "#/attention";
    heading.current?.focus();
  };

  return (
    <>
      <div className="page-head">
        <h1 ref={heading} tabIndex={-1}>{!data.length ? "Nothing needs you right now" : data.length === 1 ? "1 thing needs you" : `${data.length} things need you`}</h1>
        <p className="lead">{money(state.unpaid_paise)} is unpaid across {invoices} invoices.{!!state.counts.chasing && (data.length ? " The agent is chasing the rest." : " The agent is chasing them.")}</p>
        <p className="done" role="status">{done && <><Icon name="check" />{done}</>}</p>
      </div>
      {error && <Problem>{error}</Problem>}
      <Progress counts={state.counts} />
      {!shown ? (
        <Empty title="Your list is clear">Cases appear here when a customer says they paid, disputes an invoice, misses a promise or does not reply.</Empty>
      ) : (
        <div className={`desk${open ? " desk-open" : ""}`}>
          <nav className="queue" ref={queue} aria-label="Cases">
            {GROUPS.map(([type, title]) => {
              const items = sorted.filter((i) => i.type === type);
              return items.length > 0 && (
                <section key={type}>
                  <h2>{title}<span className="count">{items.length}</span></h2>
                  <ul>
                    {items.map((i) => (
                      <li key={i.id}>
                        <a href={`#/attention/${i.id}`} aria-current={i.id === shown.id ? "true" : undefined}>
                          <span className="queue-name">{i.customer ?? i.from_email}</span>
                          <span className="queue-money">{i.unpaid_paise !== null && money(i.unpaid_paise)}</span>
                          <span className="queue-what">{i.invoice_no ? `${i.invoice_no}: ` : ""}{i.reply_text || i.reason}</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </nav>
          <Case key={shown.id} item={shown} now={now} onDone={finished} />
        </div>
      )}
    </>
  );
}

function Progress({ counts }: { counts: AppState["counts"] }) {
  const parts = PROGRESS.filter(([s]) => counts[s]);
  return (
    <div className="progress">
      <div className="bar" aria-hidden="true">{parts.map(([s]) => <span key={s} className={`fill-${s}`} style={{ flexGrow: counts[s] }} />)}</div>
      <ul>{parts.map(([s, words]) => <li key={s}><i className={`fill-${s}`} /><b>{counts[s]}</b> {words}</li>)}</ul>
    </div>
  );
}

/** Each case is one plain question. */
function question(i: Item): string {
  const who = i.customer ?? "this customer";
  switch (i.type) {
    case "says_paid": return `Did ${money(i.claimed_paise ?? i.unpaid_paise ?? 0)} arrive from ${who}?`;
    case "dispute": return `Is the problem with ${who} settled?`;
    case "promise_passed": return `${who} missed the promised date. Keep chasing?`;
    case "no_reply": return `${who} never replied. Keep chasing?`;
    case "no_clear_answer": return `${who} gave no clear answer. Keep chasing?`;
    case "unread_reply": return `What does ${who} mean?`;
    case "send_failed": return `The email to ${who} could not be delivered`;
    case "unmatched_reply": return "Which invoice is this reply about?";
    case "request": return `Can you handle this for ${who}?`;
  }
}

function Case({ item, now, onDone }: { item: Item; now: string; onDone: (message: string) => Promise<void> }) {
  return (
    <article className="case">
      <a className="back" href="#/attention"><Icon name="back" />All cases</a>
      <header>
        <h2>{question(item)}</h2>
        {item.invoice_no && (
          <p className="case-facts">
            <a href={`#/invoices/${item.invoice_no}`}>{item.invoice_no}</a>
            <span><b>{money(item.unpaid_paise!)}</b> unpaid{item.unpaid_paise !== item.amount_paise && ` of ${money(item.amount_paise!)}`}</span>
            <span>Due {day(item.due_date!)}</span>
            <span>{item.steps_sent} {item.steps_sent === 1 ? "email" : "emails"} sent</span>
          </p>
        )}
      </header>

      <p className="why"><b>Why it is here:</b> {item.reason.replace(/\.$/, "")}.</p>

      <section>
        <h3>What the customer said</h3>
        {item.replied_at ? (
          <figure className="said">
            <blockquote>{item.reply_text || item.reply_full || "This email has no text."}</blockquote>
            {!!item.attachments?.length && <p className="files"><Icon name="clip" />{item.attachments.join(", ")}. Open the inbox to see it.</p>}
            <figcaption>{item.from_email}, {moment(item.replied_at)}</figcaption>
          </figure>
        ) : <p className="muted">Nothing. They have not replied.</p>}
      </section>

      <Decide item={item} now={now} onDone={onDone} />
    </article>
  );
}

function Decide({ item, now, onDone }: { item: Item; now: string; onDone: (message: string) => Promise<void> }) {
  const unpaid = item.unpaid_paise ?? 0;
  const [amount, setAmount] = useState(plainAmount(item.type === "says_paid" ? item.claimed_paise ?? unpaid : unpaid));
  const [tds, setTds] = useState(item.suggested_tds_paise ? plainAmount(item.suggested_tds_paise) : "");
  const [note, setNote] = useState("");
  const [date, setDate] = useState("");
  const [email, setEmail] = useState("");
  const [invoice, setInvoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noteBox = useRef<HTMLTextAreaElement>(null);
  const name = item.invoice_no ?? "Reply";

  const send = async (action: string, message: string, more: object = {}) => {
    setBusy(true);
    setError(null);
    try {
      await post(`/attention/${item.id}`, { action, note, ...more });
      await onDone(message);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  const close = () => {
    if (!note.trim()) {
      setError("Write a short note first, so others know why this was closed.");
      noteBox.current?.focus();
      return;
    }
    void send("close", `${name} closed`);
  };
  const withAmount = (then: (paise: number, tdsPaise: number) => void) => {
    const paise = toPaise(amount), tdsPaise = tds.trim() ? toPaise(tds) : 0;
    if (!paise || tdsPaise === null) return setError("Enter the amount in rupees, such as 1,30,280.");
    then(paise, tdsPaise);
  };

  const noteField = (label = "Note", hint = "Needed only if you close the invoice.") => (
    <Field label={label} hint={hint}>
      {(id, h) => <textarea id={id} ref={noteBox} rows={2} maxLength={1000} aria-describedby={h} value={note} onChange={(e) => setNote(e.target.value)} />}
    </Field>
  );
  const moneyField = (label: string, value: string, set: (v: string) => void, hint?: string) => (
    <Field label={label} hint={hint}>
      {(id, h) => <span className="rupee"><input id={id} inputMode="decimal" aria-describedby={h} value={value} onChange={(e) => set(e.target.value)} /></span>}
    </Field>
  );
  const emailField = (
    <Field label="New contact email (optional)" hint={`Emails now go to ${item.contact_email}`}>
      {(id, h) => <input id={id} type="email" aria-describedby={h} value={email} onChange={(e) => setEmail(e.target.value)} />}
    </Field>
  );
  const changed = email.trim() ? { new_email: email.trim() } : {};

  let fields: React.ReactNode = null, buttons: React.ReactNode, effect: string;
  switch (item.type) {
    case "says_paid": {
      const settles = (toPaise(amount) ?? 0) + (tds.trim() ? toPaise(tds) ?? 0 : 0) === unpaid;
      fields = <div className="pair">
        {moneyField("Amount received", amount, setAmount)}
        {moneyField("TDS (optional)", tds, setTds, item.suggested_tds_paise ? "The shortfall is exactly a standard TDS rate." : undefined)}
      </div>;
      effect = settles ? "This settles the invoice. If it has not arrived, chasing resumes with the next email." : "The rest stays unpaid, and the agent keeps following it up.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => withAmount((p, t) => send("received", settles ? `${name} is paid` : `Payment recorded on ${name}`, { amount_paise: p, tds_paise: t }))}>Yes, it arrived</Button>
        <Button disabled={busy} onClick={() => send("not_received", `${name}: not received`)}>Not received</Button>
      </>;
      break;
    }
    case "dispute":
      fields = noteField();
      effect = "Marking it resolved sends the next email straight away.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => send("resolved", `${name}: dispute resolved`)}>Mark resolved</Button>
        <Button disabled={busy} onClick={close}>Close invoice</Button>
      </>;
      break;
    case "unread_reply":
      fields = <>
        <div className="pair">
          <Field label="Promised date">{(id) => <input id={id} type="date" min={isoDay(now)} value={date} onChange={(e) => setDate(e.target.value)} />}</Field>
          {moneyField("Promised amount", amount, setAmount)}
        </div>
        {noteField()}
      </>;
      effect = "If it is not a promise, resume chasing or close the invoice.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => date ? withAmount((p) => send("promise", `Promise recorded on ${name}`, { amount_paise: p, promised_date: date })) : setError("Choose the promised date.")}>Record promise</Button>
        <Button disabled={busy} onClick={() => send("resume", `${name}: chasing resumed`)}>Resume chasing</Button>
        <Button disabled={busy} onClick={close}>Close invoice</Button>
      </>;
      break;
    case "request":
      fields = emailField;
      effect = "The agent keeps chasing while this is open.";
      buttons = <Button kind="main" disabled={busy} onClick={() => send("done", `${name}: request done`, changed)}>Mark as done</Button>;
      break;
    case "unmatched_reply":
      fields = <InvoicePicker value={invoice} onChange={setInvoice} />;
      effect = "Once matched, the agent reads the reply and acts on it.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => invoice ? send("assign", `Reply matched to ${invoice}`, { invoice_no: invoice }) : setError("Choose an invoice first.")}>Match to invoice</Button>
        <Button disabled={busy} onClick={() => send("dismiss", "Reply dismissed")}>Dismiss</Button>
      </>;
      break;
    default:
      fields = <>{item.type !== "promise_passed" && item.type !== "no_clear_answer" && emailField}{noteField()}</>;
      effect = "Resuming sends an email straight away.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => send("resume", `${name}: chasing resumed`, changed)}>Resume chasing</Button>
        <Button disabled={busy} onClick={close}>Close invoice</Button>
      </>;
  }

  return (
    <section className="decide" aria-label="Decide" aria-busy={busy}>
      {fields}
      {error && <Problem>{error}</Problem>}
      <div className="buttons">{buttons}</div>
      <p className="hint">{effect}{["promise_passed", "no_reply", "no_clear_answer"].includes(item.type) && <> Did the money arrive? <a href={`#/invoices/${item.invoice_no}`}>Record a payment</a>.</>}</p>
    </section>
  );
}

function InvoicePicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { data } = useLive<InvoiceRow[]>("/invoices", 60000);
  return (
    <Field label="Invoice">
      {(id) => (
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose an invoice</option>
          {data?.map((i) => <option key={i.invoice_no} value={i.invoice_no}>{i.invoice_no}, {i.customer}, {money(i.unpaid_paise)}</option>)}
        </select>
      )}
    </Field>
  );
}
