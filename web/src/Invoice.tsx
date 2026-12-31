import { useState } from "react";
import { type InvoiceDetail, post, useLive } from "./api";
import { Button, Field, Head, Icon, Loading, Pill, Problem } from "./ui";
import { day, moment, money, plainAmount, toPaise } from "./words";

const PROMISE: Record<string, string> = { active: "Open", kept: "Kept", passed: "Date passed", replaced: "Replaced by a newer one", cancelled: "Cancelled" };

export function Invoice({ number }: { number: string }) {
  const { data: i, error, refresh } = useLive<InvoiceDetail>(`/invoices/${encodeURIComponent(number)}`);
  if (!i) return error ? <><a className="back back-always" href="#/invoices"><Icon name="back" />All invoices</a><Problem>{error}</Problem></> : <Loading />;

  const letters = [
    ...i.emails.filter((e) => e.status === "sent").map((e) => ({ key: `e${e.id}`, at: e.business_at, ours: true, who: `To ${e.to_email}`, subject: e.subject, text: e.body, files: [] as string[] })),
    ...i.replies.map((r) => ({ key: `r${r.id}`, at: r.business_at, ours: false, who: `From ${r.from_email}${r.automatic ? " (automatic)" : ""}`, subject: r.subject, text: r.new_text || "This email has no text.", files: r.attachments })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  const ended = i.status === "paid" || i.status === "closed";

  return (
    <>
      <a className="back back-always" href="#/invoices"><Icon name="back" />All invoices</a>
      <Head title={i.invoice_no} extra={<Pill status={i.status} />} lead={`${i.customer}, due ${day(i.due_date)}`} />
      {error && <Problem>{error}</Problem>}
      {i.open_items.map((o) => (
        <p key={o.id} className="notice">{o.reason.replace(/\.$/, "")}. <a href={`#/attention/${o.id}`}>Decide now</a></p>
      ))}

      <dl className="facts card">
        <div><dt>Customer</dt><dd>{i.customer}</dd></div>
        <div><dt>Contact</dt><dd>{i.contact_name}<small>{i.contact_email}</small></dd></div>
        <div><dt>Unpaid</dt><dd>{money(i.unpaid_paise)}{i.unpaid_paise !== i.amount_paise && <small>of {money(i.amount_paise)}</small>}</dd></div>
        <div><dt>Due</dt><dd>{day(i.due_date)}</dd></div>
        <div><dt>Emails sent</dt><dd>{i.steps_sent} of {i.total_steps}{i.round > 1 && <small>round {i.round}</small>}</dd></div>
      </dl>
      {i.close_note && <p className="notice">Closed: {i.close_note}</p>}

      <div className="split">
        <div>
          <section className="card pad">
            <h2>Emails</h2>
            {!letters.length && <p className="muted">No emails yet.</p>}
            {letters.map((l) => (
              <article key={l.key} className={`letter ${l.ours ? "letter-ours" : "letter-theirs"}`}>
                <header><strong>{l.ours ? "Agent" : i.contact_name}</strong><time>{moment(l.at)}</time><small>{l.who}</small></header>
                <h3>{l.subject || "No subject"}</h3>
                <p>{l.text}</p>
                {!!l.files.length && <p className="files"><Icon name="clip" />{l.files.join(", ")}</p>}
              </article>
            ))}
          </section>
        </div>
        <div>
          {!!i.promises.length && <section className="card pad">
            <h2>Promises</h2>
            <ul className="lines">{i.promises.map((p, n) => <li key={n}><span>{money(p.amount_paise)} by {day(p.promised_date)}</span><small>{PROMISE[p.status]}</small></li>)}</ul>
          </section>}
          {(!!i.payments.length || !ended) && <section className="card pad">
            <h2>Payments</h2>
            {!!i.payments.length && <ul className="lines">{i.payments.map((p, n) => <li key={n}><span>{money(p.amount_paise)}{!!p.tds_paise && ` + ${money(p.tds_paise)} TDS`}{p.note && <em>{p.note}</em>}</span><small>{moment(p.business_at)}</small></li>)}</ul>}
            {!ended && <Pay key={i.unpaid_paise} number={i.invoice_no} unpaid={i.unpaid_paise} onDone={refresh} />}
          </section>}
          <section className="card pad">
            <h2>Activity</h2>
            <ol className="trail">
              {i.activity.map((a) => (
                <li key={a.id}><strong>{a.event}</strong><time>{moment(a.business_at)}</time><p>{a.reason}</p>{a.actor === "person" && <small>By a person</small>}</li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </>
  );
}

function Pay({ number, unpaid, onDone }: { number: string; unpaid: number; onDone: () => Promise<void> }) {
  const [amount, setAmount] = useState(plainAmount(unpaid));
  const [tds, setTds] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const paise = toPaise(amount), tdsPaise = tds.trim() ? toPaise(tds) : 0;
    if (!paise || tdsPaise === null) return setError("Enter the amount in rupees, such as 1,30,280.");
    setBusy(true);
    setError(null);
    try { await post(`/invoices/${number}/payments`, { amount_paise: paise, tds_paise: tdsPaise }); await onDone(); }
    catch (x) { setError((x as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <details className="pay">
      <summary>Record a payment</summary>
      <form onSubmit={save}>
        <div className="pair">
          <Field label="Amount received">{(id) => <span className="rupee"><input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></span>}</Field>
          <Field label="TDS (optional)">{(id) => <span className="rupee"><input id={id} inputMode="decimal" value={tds} onChange={(e) => setTds(e.target.value)} /></span>}</Field>
        </div>
        {error && <Problem>{error}</Problem>}
        <Button kind="main" type="submit" disabled={busy}>Save payment</Button>
      </form>
    </details>
  );
}
