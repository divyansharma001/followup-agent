import { type FormEvent, useEffect, useRef, useState } from "react";
import { post, type SetupState } from "./api";
import { Button, Field, Problem } from "./ui";

/** The three connection forms. Set up and Settings both use them. */
interface FormProps { setup: SetupState; first?: string | null; onDone: () => Promise<unknown> }

function useSend() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return { busy, error, setError, send };
}

const secret = { type: "password", autoComplete: "off", spellCheck: false } as const;

export function MailForm(props: FormProps) {
  const [by, setBy] = useState(props.setup.mail.by ?? "composio");
  return (
    <>
      {props.setup.started && <p className="hint">Replies to emails already sent still go to the old account.</p>}
      {by === "composio"
        ? <Composio {...props} onSwitch={() => setBy("password")} />
        : <AppPassword {...props} onSwitch={() => setBy("composio")} />}
    </>
  );
}

function Composio({ setup, first, onDone, onSwitch }: FormProps & { onSwitch: () => void }) {
  const [key, setKey] = useState("");
  const [accounts, setAccounts] = useState<{ id: string; email: string }[] | null>(null);
  const [link, setLink] = useState<{ url: string; account_id: string } | null>(null);
  const { busy, error, setError, send } = useSend();
  const saved = setup.mail.by === "composio";
  const done = useRef(onDone);
  done.current = onDone;

  const check = (e: FormEvent) => {
    e.preventDefault();
    if (!key.trim() && !saved) return setError("Enter your Composio API key.");
    void send(async () => {
      const found = (await post<{ accounts: { id: string; email: string }[] }>("/setup/mail/composio", { key })).accounts;
      if (!found.length) setLink(await post("/setup/mail/composio/link", { key }));
      setAccounts(found);
    });
  };
  const use = (account_id: string) => send(async () => {
    await post("/setup/mail/composio/finish", { key, account_id });
    await onDone();
  });

  // The person signs in on another tab, so keep asking until it is done.
  useEffect(() => {
    if (!link) return;
    let stop = false;
    let timer = 0;
    const ask = async () => {
      try {
        const { connected } = await post<{ connected: boolean }>("/setup/mail/composio/finish", { key, account_id: link.account_id });
        if (stop) return;
        if (connected) return void done.current();
        timer = window.setTimeout(ask, 2500);
      } catch (e) {
        if (stop) return;
        setLink(null);
        setAccounts(null);
        setError((e as Error).message);
      }
    };
    timer = window.setTimeout(ask, 2500);
    return () => { stop = true; clearTimeout(timer); };
  }, [link, key, setError]);

  if (link) return (
    <div className="form">
      <p>Sign in with the Gmail account the agent should send from. This page moves on by itself when you are done.</p>
      <div className="buttons">
        <a className="button button-main" href={link.url} target="_blank" rel="noopener noreferrer">Sign in with Google</a>
        <span className="waiting" role="status">Waiting for you to sign in</span>
      </div>
      <button type="button" className="text-button" onClick={() => { setLink(null); setAccounts(null); }}>Go back</button>
    </div>
  );

  if (accounts) return (
    <div className="form">
      <p>These Gmail accounts are already connected in Composio. Which one should the agent send from?</p>
      <ul className="accounts">
        {accounts.map((a) => <li key={a.id}><span>{a.email}</span><Button disabled={busy} onClick={() => use(a.id)}>Use this one</Button></li>)}
      </ul>
      {error && <Problem>{error}</Problem>}
      <button type="button" className="text-button" disabled={busy}
        onClick={() => send(async () => setLink(await post("/setup/mail/composio/link", { key })))}>Connect a different account</button>
    </div>
  );

  return (
    <form className="form" onSubmit={check}>
      <Field label="Composio API key" hint={saved
        ? `Leave empty to keep the key${setup.mail.key_end ? ` ending in ${setup.mail.key_end}` : " you saved"}.`
        : <>It starts with ak_. In <a href="https://platform.composio.dev" target="_blank" rel="noopener noreferrer">Composio</a>, go to Settings, Project Settings, API Keys.</>}>
        {(id, h) => <input id={id} {...secret} aria-describedby={h} value={key} onChange={(e) => setKey(e.target.value)} />}
      </Field>
      {(error ?? first) && <Problem>{error ?? first}</Problem>}
      <div className="buttons">
        <Button kind="main" type="submit" disabled={busy}>{busy ? "Checking the key" : "Connect Gmail"}</Button>
        <button type="button" className="text-button" onClick={onSwitch}>Use an app password instead</button>
      </div>
    </form>
  );
}

function AppPassword({ setup, first, onDone, onSwitch }: FormProps & { onSwitch: () => void }) {
  const [email, setEmail] = useState(setup.mail.email);
  const [password, setPassword] = useState("");
  const { busy, error, send } = useSend();
  const save = (e: FormEvent) => {
    e.preventDefault();
    void send(async () => { await post("/setup/mail/password", { email, password }); await onDone(); });
  };
  return (
    <form className="form" onSubmit={save}>
      <Field label="Gmail address">{(id) => <input id={id} type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Field label="App password" hint={<>Not your normal password. Turn on 2-step verification, then <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer">make an app password</a>.</>}>
        {(id, h) => <input id={id} {...secret} aria-describedby={h} value={password} onChange={(e) => setPassword(e.target.value)} />}
      </Field>
      {(error ?? first) && <Problem>{error ?? first}</Problem>}
      <div className="buttons">
        <Button kind="main" type="submit" disabled={busy}>{busy ? "Signing in" : "Check and connect"}</Button>
        <button type="button" className="text-button" onClick={onSwitch}>Use Composio instead</button>
      </div>
    </form>
  );
}

export function InboxForm({ setup, first, onDone }: FormProps) {
  const [email, setEmail] = useState(setup.inbox.email);
  const { busy, error, send } = useSend();
  const save = (e: FormEvent) => {
    e.preventDefault();
    void send(async () => { await post("/setup/inbox", { email }); await onDone(); });
  };
  return (
    <form className="form" onSubmit={save}>
      <Field label="Email address" hint={`This inbox plays all ${setup.file.customers} customers, so no real customer gets an email. Use a second account that you can open, not the agent's.`}>
        {(id, h) => <input id={id} type="email" autoComplete="off" aria-describedby={h} value={email} onChange={(e) => setEmail(e.target.value)} />}
      </Field>
      {(error ?? first) && <Problem>{error ?? first}</Problem>}
      <div className="buttons"><Button kind="main" type="submit" disabled={busy}>Save test inbox</Button></div>
    </form>
  );
}

export function AIForm({ first, onDone }: FormProps) {
  const [key, setKey] = useState("");
  const { busy, error, send } = useSend();
  const save = (e: FormEvent) => {
    e.preventDefault();
    void send(async () => { await post("/setup/ai", { key }); await onDone(); });
  };
  return (
    <form className="form" onSubmit={save}>
      <Field label="OpenRouter or OpenAI key" hint="We ask it to read one easy reply, to be sure it works.">
        {(id, h) => <input id={id} {...secret} aria-describedby={h} value={key} onChange={(e) => setKey(e.target.value)} />}
      </Field>
      {(error ?? first) && <Problem>{error ?? first}</Problem>}
      <div className="buttons"><Button kind="main" type="submit" disabled={busy}>{busy ? "Checking the key" : "Check and save"}</Button></div>
    </form>
  );
}

const DAY_LENGTHS: [number, string][] = [
  [30, "30 seconds"], [60, "1 minute, quick demo"], [300, "5 minutes"], [3600, "1 hour"], [86400, "24 hours, real time"],
];
export const dayLength = (seconds: number) =>
  DAY_LENGTHS.find(([s]) => s === seconds)?.[1].split(",")[0] ?? `${seconds} seconds`;

export function DayLength({ value, onChange }: { value: number; onChange: (seconds: number) => void }) {
  const options = DAY_LENGTHS.some(([s]) => s === value) ? DAY_LENGTHS : [[value, dayLength(value)] as [number, string], ...DAY_LENGTHS];
  return (
    <Field label="One business day lasts">
      {(id) => <select id={id} value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {options.map(([s, label]) => <option key={s} value={s}>{label}</option>)}
      </select>}
    </Field>
  );
}

const GAPS: [number, string][] = [[5, "5 seconds, quick demo"], [30, "30 seconds"], [60, "1 minute"], [120, "2 minutes"], [300, "5 minutes"]];
export const gapLength = (seconds: number) => GAPS.find(([s]) => s === seconds)?.[1].split(",")[0] ?? `${seconds} seconds`;

/** How long this many emails take, one at a time. */
export const sendingTime = (emails: number, gap: number) => {
  const minutes = Math.max(1, Math.round((Math.max(0, emails - 1) * gap) / 60));
  return minutes === 1 ? "1 minute" : minutes < 100 ? `${minutes} minutes` : `${Math.round(minutes / 6) / 10} hours`;
};

export function EmailGap({ value, onChange }: { value: number; onChange: (seconds: number) => void }) {
  const options = GAPS.some(([s]) => s === value) ? GAPS : [[value, gapLength(value)] as [number, string], ...GAPS];
  return (
    <Field label="Time between emails" hint="Real time, a little more or less each time. Slower is safer for your Gmail.">
      {(id, h) => <select id={id} aria-describedby={h} value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {options.map(([s, label]) => <option key={s} value={s}>{label}</option>)}
      </select>}
    </Field>
  );
}

export const aiName = (model: string) => model.split("/").at(-1)!.replace(/^gpt/, "GPT");
