import { useEffect, useState } from "react";
import { Activity } from "./Activity";
import { type AppState, useLive } from "./api";
import { Attention } from "./Attention";
import { dayLength } from "./connections";
import { Dashboard } from "./Dashboard";
import { Invoice } from "./Invoice";
import { Invoices } from "./Invoices";
import { Settings } from "./Settings";
import { Setup } from "./Setup";
import { Icon, type IconName, Loading, useClock } from "./ui";
import { shortDay, time, weekDay } from "./words";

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

const PAGES: { id: string; label: string; short: string; icon: IconName }[] = [
  { id: "home", label: "Dashboard", short: "Home", icon: "home" },
  { id: "attention", label: "Needs attention", short: "Decide", icon: "inbox" },
  { id: "invoices", label: "All invoices", short: "Invoices", icon: "file" },
  { id: "activity", label: "Activity", short: "Activity", icon: "pulse" },
  { id: "settings", label: "Settings", short: "Settings", icon: "gear" },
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
  <svg className="logo" viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="9" /><path d="M7 9.5h14V19H7zM7.5 10l6.5 5 6.5-5" /></svg>
);

function Workspace() {
  const [page, id, name] = useRoute();
  const { data: state, error, refresh } = useLive<AppState>("/state", 2000);
  const tab = PAGES.some((p) => p.id === page) ? page! : "home";

  const trouble = error
    ?? (state?.agent === "stopped" ? "The agent has stopped. No emails are being sent or read. Start the worker again."
      : state?.agent === "problem" ? `${state.problem}.` : null);

  if (!state) return <main className="alone"><Logo />{trouble ? <p role="alert">{trouble}</p> : <p className="sr" role="status">Loading</p>}</main>;

  // Before the first start there is only one page, so there is no menu.
  if (!state.loaded) return (
    <div className="first-run">
      <p className="brand"><Logo />Follow-up</p>
      {trouble && <div className="banner" role="alert">{trouble}</div>}
      <main><Setup onStart={async () => { await refresh(); location.hash = "#/home"; }} /></main>
    </div>
  );

  return (
    <div className="shell">
      <header className="side">
        <a className="brand" href={`#/${tab}`}><Logo />Follow-up</a>
        <nav aria-label="Pages">
          {PAGES.map((p) => (
            <a key={p.id} href={`#/${p.id}`} aria-current={tab === p.id ? "page" : undefined}>
              <Icon name={p.icon} /><span className="long">{p.label}</span><span className="short" aria-hidden="true">{p.short}</span>{p.id === "attention" && !!state.attention && <span className="badge">{state.attention}</span>}
            </a>
          ))}
        </nav>
        <Status state={state} onChange={refresh} />
      </header>
      <div className="page">
        {trouble && <div className="banner" role="alert">{trouble}{state.agent === "problem" && !error && <> <a href="#/settings">Open settings</a></>}</div>}
        <main>
          {tab === "invoices" ? id ? (id === "of" ? <Invoices key={name} customer={decodeURIComponent(name ?? "")} /> : <Invoice key={id} number={decodeURIComponent(id)} />) : <Invoices />
            : tab === "activity" ? <Activity />
            : tab === "settings" ? <Settings state={state} onChange={refresh} />
            : !state.now ? <Loading />
            : tab === "attention" ? <Attention state={state} now={state.now} openId={Number(id) || null} onChange={refresh} />
            : <Dashboard state={state} now={state.now} />}
        </main>
      </div>
    </div>
  );
}

function Status({ state, onChange }: { state: AppState; onChange: () => Promise<void> }) {
  const clock = useClock(state, onChange);
  const next = !state.next_email_at ? "No emails planned"
    : state.next_email_at <= state.now! ? "Sending emails now" : `Next email ${shortDay(state.next_email_at)}`;
  return (
    <div className="status">
      <small>Test clock{state.paused ? ", paused" : ""}</small>
      <strong>{weekDay(state.now!)}</strong>
      <span>{time(state.now!)}<span className="status-more">. {state.paused ? next : `A day lasts ${dayLength(state.seconds_per_day!)}`}</span></span>
      <div>
        <button type="button" disabled={clock.busy} onClick={clock.toggle}><Icon name={state.paused ? "play" : "pause"} />{state.paused ? "Start" : "Pause"}</button>
        <button type="button" disabled={clock.busy} aria-label="Skip 1 day" onClick={clock.skip}><Icon name="skip" />1 day</button>
      </div>
      {clock.error && <p role="alert">{clock.error}</p>}
    </div>
  );
}
