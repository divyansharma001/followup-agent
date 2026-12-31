import { type ReactNode, useState } from "react";
import { Failure, post, type SetupState, type SetupStep, useLive } from "./api";
import { aiName, AIForm, DayLength, InboxForm, MailForm } from "./connections";
import { Button, Field, Head, Icon, Loading, Problem, Tile } from "./ui";
import { day, money } from "./words";

type Step = SetupStep | "review";

export function Setup({ onStart }: { onStart: () => Promise<void> }) {
  const { data: setup, error, refresh } = useLive<SetupState>("/setup", 5000);
  const [chosen, setChosen] = useState<Step | null>(null);
  const [problem, setProblem] = useState<{ step: Step; text: string } | null>(null);
  if (!setup) return error ? <Problem>{error}</Problem> : <Loading rows={4} />;

  const open: Step = chosen ?? (!setup.mail.ready ? "mail" : !setup.inbox.ready ? "inbox" : !setup.ai.ready ? "ai" : "review");
  const done = async () => { await refresh(); setChosen(null); setProblem(null); };
  const failed = (e: Error) => {
    const step = e instanceof Failure ? e.step : undefined;
    const at: Step = step && step !== "file" ? step : "review";
    setProblem({ step: at, text: e.message });
    setChosen(at === "review" ? null : at);
  };
  const form = { setup, onDone: done, first: problem?.step === open ? problem.text : null };
  const steps: { id: Step; title: string; ready: boolean; summary: string; body: ReactNode }[] = [
    { id: "mail", title: "Connect the Gmail it sends from", ready: setup.mail.ready, summary: setup.mail.email, body: <MailForm {...form} /> },
    { id: "inbox", title: "Choose a test inbox", ready: setup.inbox.ready, summary: `All ${setup.file.customers} customers go to ${setup.inbox.email}`, body: <InboxForm {...form} /> },
    { id: "ai", title: "Add the AI that reads replies", ready: setup.ai.ready, summary: `${aiName(setup.ai.model)}${setup.ai.key_end ? `, key ending in ${setup.ai.key_end}` : ""}`, body: <AIForm {...form} /> },
    { id: "review", title: "Review and start", ready: false, summary: "", body: <Review {...form} onStart={onStart} onFail={failed} /> },
  ];

  return (
    <>
      <Head title="Set up your agent" lead="Connect four things. Nothing is sent until you press Start." search={false} />
      {error && <Problem>{error}</Problem>}
      {setup.file.problem && <Problem>{setup.file.problem}</Problem>}
      <div className="setup">
      <ol className="steps card">
        {steps.map((s, n) => {
          const now = s.id === open;
          return (
            <li key={s.id} className={now ? "step step-now" : s.ready ? "step step-done" : "step"} aria-current={now ? "step" : undefined}>
              <span className="mark">{s.ready && !now ? <Icon name="check" /> : n + 1}</span>
              <div className="step-head">
                <h2>{s.title}</h2>
                {s.ready && !now && <p>{s.summary}</p>}
              </div>
              {s.ready && !now && <button type="button" className="text-button" aria-label={`Change: ${s.title}`} onClick={() => { setChosen(s.id); setProblem(null); }}>Change</button>}
              {s.ready && now && <button type="button" className="text-button" onClick={() => { setChosen(null); setProblem(null); }}>Cancel</button>}
              {now && <div className="step-body">{s.body}</div>}
            </li>
          );
        })}
      </ol>
      <Plan setup={setup} />
      </div>
    </>
  );
}

/** What pressing Start will do. */
function Plan({ setup }: { setup: SetupState }) {
  const last = setup.steps.at(-1)!;
  return (
    <aside className="plan">
      <section className="agent">
        <div><p>To collect</p><h2>{money(setup.file.total_paise)}</h2><span>{setup.file.invoices} overdue invoices from {setup.file.customers} customers</span></div>
      </section>
      <section className="card pad">
        <h2>What the agent will do</h2>
        <ol className="timeline">
          {setup.steps.map((s) => <li key={s.day}><Tile icon="mail" tone="lilac" /><span><b>{s.name}</b><small>{s.day ? `Day ${s.day}, if not paid` : "As soon as you press Start"}</small></span></li>)}
          <li><Tile icon="person" tone="peach" /><span><b>You decide</b><small>Day {last.day + setup.wait_days}, if there is no reply</small></span></li>
        </ol>
        <p className="hint">It reads replies all the time. A promise, a dispute or "we paid" stops the emails.</p>
      </section>
    </aside>
  );
}

function Review({ setup, first, onDone, onStart, onFail }: {
  setup: SetupState; first: string | null; onDone: () => Promise<void>; onStart: () => Promise<void>; onFail: (e: Error) => void;
}) {
  const [busy, setBusy] = useState(false);
  const save = (body: object) => post("/setup/timing", body).then(onDone, onFail);
  const start = async () => {
    setBusy(true);
    try { await post("/setup/start", {}); await onStart(); } catch (e) { onFail(e as Error); setBusy(false); }
  };
  return (
    <div className="form form-wide">
      {setup.preview && (
        <figure className="preview">
          <figcaption>The first email, to {setup.inbox.example}</figcaption>
          <h3>{setup.preview.subject}</h3>
          <p>{setup.preview.body}</p>
        </figure>
      )}
      <div className="pair">
        <DayLength value={setup.seconds_per_day} onChange={(s) => save({ seconds_per_day: s })} />
        {setup.start_date && (
          <Field label="The clock starts on">
            {(id) => <select id={id} value={setup.start_now ? "now" : "date"} onChange={(e) => save({ start_now: e.target.value === "now" })}>
              <option value="date">{day(setup.start_date!)}, fits the sample replies</option>
              <option value="now">Today</option>
            </select>}
          </Field>
        )}
      </div>
      {first && <Problem>{first}</Problem>}
      <div className="buttons">
        <Button kind="main" disabled={busy || !setup.file.invoices} onClick={start}>{busy ? "Checking the connections" : `Start and send ${setup.file.invoices} emails`}</Button>
      </div>
    </div>
  );
}
