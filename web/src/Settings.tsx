import { type FormEvent, type ReactNode, useState } from "react";
import { type AppState, post, type SetupState, useLive } from "./api";
import { AIForm, aiName, dayLength, DayLength, EmailGap, gapLength, InboxForm, MailForm } from "./connections";
import { Button, Field, Head, Icon, type IconName, Loading, Problem, Tile, type Tone, useClock } from "./ui";
import { moment } from "./words";

type Row = "mail" | "inbox" | "ai" | "timing" | "over";

export function Settings({ state, onChange }: { state: AppState; onChange: () => Promise<void> }) {
  const { data: setup, error, refresh } = useLive<SetupState>("/setup", 5000);
  const [open, setOpen] = useState<Row | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  if (!setup) return error ? <Problem>{error}</Problem> : <Loading />;

  const done = (message: string) => async () => { await Promise.all([refresh(), onChange()]); setOpen(null); setSaved(message); };
  const row = (id: Row, icon: IconName, tone: Tone, title: string, text: ReactNode, button: string, body: ReactNode) => (
    <section className="setting card">
      <Tile icon={icon} tone={tone} />
      <div><h2>{title}</h2><p>{text}</p></div>
      <Button aria-expanded={open === id} aria-label={open === id ? `Cancel: ${title}` : `${button}: ${title}`}
        onClick={() => { setOpen(open === id ? null : id); setSaved(null); }}>{open === id ? "Cancel" : button}</Button>
      {open === id && <div className="setting-body">{body}</div>}
    </section>
  );
  const days = setup.steps.map((s) => s.day).join(", ").replace(/, (\d+)$/, " and $1");

  return (
    <>
      <Head title="Settings" lead="Changes work from the agent's next round, a few seconds later." done={saved} />
      {error && <Problem>{error}</Problem>}
      <div className="settings">
      {row("mail", "mail", "lilac", "Gmail", `${setup.mail.email}, ${setup.mail.by === "composio" ? "through Composio" : "with an app password"}`, "Change",
        <MailForm setup={setup} onDone={done("Gmail connected")} />)}
      {row("inbox", "inbox", "lime", "Test inbox", `All ${setup.file.customers} customers go to ${setup.inbox.email}`, "Change",
        <InboxForm setup={setup} onDone={done("Test inbox saved")} />)}
      {row("ai", "spark", "sand", "AI", `${aiName(setup.ai.model)}${setup.ai.key_end ? `, key ending in ${setup.ai.key_end}` : ""}`, "Replace key",
        <AIForm setup={setup} onDone={done("AI key saved")} />)}
      {row("timing", "calendar", "peach", "Follow-up timing", `Emails go out on day ${days}. A person takes over ${setup.wait_days} ${setup.wait_days === 1 ? "day" : "days"} after the last one. Emails leave one at a time, about ${gapLength(setup.seconds_between_emails)} apart.`, "Change",
        <Timing setup={setup} onDone={done("Timing saved")} />)}
      <Clock state={state} onChange={onChange} />
      {row("over", "restart", "rose", "Start over", "Deletes every reply, decision and history. Your connections stay.", "Start over",
        <StartOver onDone={onChange} />)}
      </div>
    </>
  );
}

function Timing({ setup, onDone }: { setup: SetupState; onDone: () => Promise<void> }) {
  const [seconds, setSeconds] = useState(setup.seconds_per_day);
  const [gap, setGap] = useState(setup.seconds_between_emails);
  const [wait, setWait] = useState(String(setup.wait_days));
  const [error, setError] = useState<string | null>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!/^\d{1,2}$/.test(wait.trim()) || Number(wait) > 60) return setError("Enter a whole number of days, from 0 to 60.");
    try { await post("/setup/timing", { seconds_per_day: seconds, seconds_between_emails: gap, wait_days: Number(wait) }); await onDone(); }
    catch (x) { setError((x as Error).message); }
  };
  return (
    <form className="form" onSubmit={save}>
      <EmailGap value={gap} onChange={setGap} />
      <DayLength value={seconds} onChange={setSeconds} />
      <Field label="Days to wait after the last email" hint="Then a person takes over. It applies to last emails sent from now on.">
        {(id, h) => <input id={id} inputMode="numeric" aria-describedby={h} value={wait} onChange={(e) => setWait(e.target.value)} />}
      </Field>
      {error && <Problem>{error}</Problem>}
      <div className="buttons"><Button kind="main" type="submit">Save timing</Button></div>
    </form>
  );
}

function Clock({ state, onChange }: { state: AppState; onChange: () => Promise<void> }) {
  const { busy, error, toggle, skip } = useClock(state, onChange);
  return (
    <section className="setting card">
      <Tile icon="clock" tone="lilac" />
      <div>
        <h2>Test clock</h2>
        <p className="clock-face">{moment(state.now!)}. {state.paused ? "Paused, so you have time to write a reply." : `One day lasts ${dayLength(state.seconds_per_day!)}.`}</p>
      </div>
      <div className="buttons">
        <Button disabled={busy} onClick={toggle}><Icon name={state.paused ? "play" : "pause"} />{state.paused ? "Start clock" : "Pause"}</Button>
        <Button disabled={busy} onClick={skip}><Icon name="skip" />Skip a day</Button>
      </div>
      {error && <div className="setting-body"><Problem>{error}</Problem></div>}
    </section>
  );
}

function StartOver({ onDone }: { onDone: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    try { await post("/setup/start-over", {}); await onDone(); } catch (e) { setError((e as Error).message); setBusy(false); }
  };
  return (
    <div className="form">
      <p>This cannot be undone. Emails already sent stay in Gmail. You will see the Set up page, and nothing is sent until you press Start again.</p>
      {error && <Problem>{error}</Problem>}
      <div className="buttons"><Button kind="danger" disabled={busy} onClick={go}>{busy ? "Waiting for the agent to finish" : "Delete and start over"}</Button></div>
    </div>
  );
}
