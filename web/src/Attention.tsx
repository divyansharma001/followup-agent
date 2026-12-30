import { useEffect, useRef, useState } from "react";
import { type InvoiceRow, type Item, post, useLive } from "./api";
import { Button, Empty, Field, Icon, Loading, Problem } from "./ui";
import { day, GROUPS, isoDay, moment, money, plainAmount, toPaise } from "./words";

export function Attention({ now, openId, onChange }: { now: string; openId: number | null; onChange: () => void }) {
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
        <h1 ref={heading} tabIndex={-1}>Needs attention</h1>
        <p className="done" role="status">{done && <><Icon name="check" />{done}</>}</p>
      </div>
      {error && <Problem>{error}</Problem>}
      {!shown ? (
        <Empty title="Nothing needs you right now">The agent is chasing the rest. Cases appear here when a customer says they paid, disputes an invoice, misses a promise or does not reply.</Empty>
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

function Case({ item, now, onDone }: { item: Item; now: string; onDone: (message: string) => Promise<void> }) {
  return (
    <article className="case">
      <a className="back" href="#/attention"><Icon name="back" />All cases</a>
      <header>
        <h2>{item.customer ?? "Unknown customer"}</h2>
        {item.invoice_no && (
          <p className="case-facts">
            <a href={`#/invoices/${item.invoice_no}`}>{item.invoice_no}</a>
            <span><b>{money(item.unpaid_paise!)}</b> unpaid{item.unpaid_paise !== item.amount_paise && ` of ${money(item.amount_paise!)}`}</span>
            <span>Due {day(item.due_date!)}</span>
            <span>{item.steps_sent} {item.steps_sent === 1 ? "email" : "emails"} sent</span>
          </p>
        )}
      </header>

      <section>
        <h3>Why it is here</h3>
        <p>{item.reason.replace(/\.$/, "")}.</p>
      </section>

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

  let title: string, fields: React.ReactNode = null, buttons: React.ReactNode, effect: string;
  switch (item.type) {
    case "says_paid": {
      const settles = (toPaise(amount) ?? 0) + (tds.trim() ? toPaise(tds) ?? 0 : 0) === unpaid;
      title = "Has the money arrived?";
      fields = <div className="pair">
        {moneyField("Amount received", amount, setAmount)}
        {moneyField("TDS (optional)", tds, setTds, item.suggested_tds_paise ? "The shortfall is exactly a standard TDS rate." : undefined)}
      </div>;
      effect = settles ? "This settles the invoice. If it has not arrived, chasing resumes with the next email." : "The rest stays unpaid, and the agent keeps following it up.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => withAmount((p, t) => send("received", settles ? `${name} is paid` : `Payment recorded on ${name}`, { amount_paise: p, tds_paise: t }))}>Confirm received</Button>
        <Button disabled={busy} onClick={() => send("not_received", `${name}: not received`)}>Not received</Button>
      </>;
      break;
    }
    case "dispute":
      title = "Is the problem settled?";
      fields = noteField();
      effect = "Marking it resolved sends the next email straight away.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => send("resolved", `${name}: dispute resolved`)}>Mark resolved</Button>
        <Button disabled={busy} onClick={close}>Close invoice</Button>
      </>;
      break;
    case "unread_reply":
      title = "What does the reply mean?";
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
      title = "Have you handled this?";
      fields = emailField;
      effect = "The agent keeps chasing while this is open.";
      buttons = <Button kind="main" disabled={busy} onClick={() => send("done", `${name}: request done`, changed)}>Mark as done</Button>;
      break;
    case "unmatched_reply":
      title = "Which invoice is it about?";
      fields = <InvoicePicker value={invoice} onChange={setInvoice} />;
      effect = "Once matched, the agent reads the reply and acts on it.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => invoice ? send("assign", `Reply matched to ${invoice}`, { invoice_no: invoice }) : setError("Choose an invoice first.")}>Match to invoice</Button>
        <Button disabled={busy} onClick={() => send("dismiss", "Reply dismissed")}>Dismiss</Button>
      </>;
      break;
    default:
      title = item.type === "send_failed" ? "Fix the address, or close the invoice" : "Keep chasing, or close it?";
      fields = <>{item.type !== "promise_passed" && item.type !== "no_clear_answer" && emailField}{noteField()}</>;
      effect = "Resuming sends an email straight away.";
      buttons = <>
        <Button kind="main" disabled={busy} onClick={() => send("resume", `${name}: chasing resumed`, changed)}>Resume chasing</Button>
        <Button disabled={busy} onClick={close}>Close invoice</Button>
      </>;
  }

  return (
    <section className="decide" aria-busy={busy}>
      <h3>{title}</h3>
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
