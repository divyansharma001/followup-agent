import { useEffect, useState } from "react";
import { Activity } from "./Activity";
import { type AppState, useLive } from "./api";
import { Attention } from "./Attention";
import { Invoice } from "./Invoice";
import { Invoices } from "./Invoices";
import { Settings } from "./Settings";
import { Setup } from "./Setup";
import { Empty, Loading } from "./ui";
import { moment, shortDay } from "./words";

function useRoute() {
  const read = () => location.hash.replace(/^#\/?/, "").split("/");
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const change = () => { setRoute(read()); scrollTo(0, 0); };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return route;
}

const PAGES = [
  { id: "attention", label: "Needs attention" },
  { id: "invoices", label: "All invoices" },
  { id: "activity", label: "Activity" },
  { id: "settings", label: "Settings" },
];

export function App() {
  // Google sends the person back here in a new tab.
  const back = new URLSearchParams(location.search);
  return back.get("gmail") === "done" ? <BackFromGoogle status={back.get("status")} /> : <Workspace />;
}

function BackFromGoogle({ status }: { status: string | null }) {
  const failed = status && status !== "success";
  return (
    <main className="alone">
      <Logo />
      <h1>{failed ? "Gmail is not connected" : "You are signed in"}</h1>
      <p className="muted">{failed ? "The sign-in did not finish. Close this tab and try again." : "Close this tab and go back to the agent."}</p>
    </main>
  );
}

const Logo = () => (
  <svg className="logo" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" /><path d="M7 9.5h14V19H7zM7.5 10l6.5 5 6.5-5" /></svg>
);

function Workspace() {
  const [page, id] = useRoute();
  const { data: state, error, refresh } = useLive<AppState>("/state", 2000);
  const tab = !state?.loaded ? "setup" : PAGES.some((p) => p.id === page) ? page! : "attention";
  const pages = state?.loaded ? PAGES : state ? [{ id: "setup", label: "Set up" }] : [];

  const trouble = error
    ?? (state?.agent === "stopped" ? "The agent has stopped. No emails are being sent or read. Start the worker again."
      : state?.agent === "problem" ? `${state.problem}.` : null);

  return (
    <div className="shell">
      <header className="side">
        <a className="brand" href={`#/${tab}`}><Logo />Follow-up agent</a>
        <nav aria-label="Pages">
          {pages.map((p) => (
            <a key={p.id} href={`#/${p.id}`} aria-current={tab === p.id ? "page" : undefined}>
              {p.label}{p.id === "attention" && !!state?.attention && <span className="badge">{state.attention}</span>}
            </a>
          ))}
        </nav>
        {state && <Status state={state} />}
      </header>
      <div className="page">
        {trouble && <div className="banner" role="alert">{trouble}{state?.loaded && state.agent === "problem" && !error && <> <a href="#/settings">Open settings</a></>}</div>}
        <main>
          {!state ? <Loading />
            : tab === "setup" ? <Setup onStart={async () => { await refresh(); location.hash = "#/attention"; }} />
            : tab === "invoices" ? (id ? <Invoice key={id} number={decodeURIComponent(id)} /> : <Invoices />)
            : tab === "activity" ? <Activity />
            : tab === "settings" ? <Settings state={state} onChange={refresh} />
            : state.now ? <Attention state={state} now={state.now} openId={Number(id) || null} onChange={refresh} />
            : <Empty title="One moment">The invoices are loading.</Empty>}
        </main>
      </div>
    </div>
  );
}

function Status({ state }: { state: AppState }) {
  if (!state.loaded) return <div className="status"><strong>Not started</strong><span>No emails sent</span></div>;
  const bad = state.agent === "stopped" || state.agent === "problem";
  const next = !state.next_email_at ? "No emails planned"
    : state.next_email_at <= state.now! ? "Sending emails now" : `Next email ${shortDay(state.next_email_at)}`;
  return (
    <div className="status">
      <strong><i className={bad ? "dot dot-bad" : state.paused ? "dot dot-wait" : "dot"} />
        {bad ? "Agent needs help" : state.agent === "starting" ? "Agent is starting" : state.paused ? "Clock is paused" : "Agent is running"}</strong>
      <span className="status-mail" title={state.agent_email}>{state.agent_email}</span>
      <span>{moment(state.now!)}</span>
      <span>{next}</span>
    </div>
  );
}
