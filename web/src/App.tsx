import { useEffect, useState } from "react";
import { Activity } from "./Activity";
import { type AppState, post, useLive } from "./api";
import { Attention } from "./Attention";
import { Invoice } from "./Invoice";
import { Invoices } from "./Invoices";
import { Button, Empty, Icon, Loading, Problem } from "./ui";
import { day, time } from "./words";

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

export function App() {
  const [page, id] = useRoute();
  const { data: state, error, refresh } = useLive<AppState>("/state", 2000);
  const tab = page === "invoices" || page === "activity" ? page : "attention";

  const tabs = [
    { id: "attention", label: "Needs attention", count: state?.attention },
    { id: "invoices", label: "All invoices" },
    { id: "activity", label: "Activity" },
  ];

  return (
    <>
      <header className="top">
        <div className="top-in">
          <a className="brand" href="#/attention">
            <svg viewBox="0 0 28 28" aria-hidden="true"><rect width="28" height="28" rx="7" /><path d="M7 9.5h14V19H7zM7.5 10l6.5 5 6.5-5" /></svg>
            Follow-up agent
          </a>
          <nav aria-label="Pages">
            {tabs.map((t) => (
              <a key={t.id} href={`#/${t.id}`} aria-current={tab === t.id ? "page" : undefined}>
                {t.label}{!!t.count && <span className="count">{t.count}</span>}
              </a>
            ))}
          </nav>
          {state?.loaded && <Clock state={state} onChange={refresh} />}
        </div>
      </header>

      {error && <div className="banner" role="alert">{error}</div>}
      {!error && state?.agent === "problem" && <div className="banner" role="alert">{state.problem}.</div>}
      {!error && state?.agent === "stopped" && (
        <div className="banner" role="alert">The agent has stopped. No emails are being sent or read. Start the worker again.</div>
      )}

      <main>
        {!state ? <Loading />
          : !state.loaded ? <Empty title="The agent is starting">Invoices appear here once it has signed in to the mail account.</Empty>
          : page === "invoices" && id ? <Invoice key={id} number={decodeURIComponent(id)} />
          : tab === "invoices" ? <Invoices />
          : tab === "activity" ? <Activity />
          : <Attention now={state.now!} openId={Number(id) || null} onChange={refresh} />}
      </main>
    </>
  );
}

function Clock({ state, onChange }: { state: AppState; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const change = async (body: object) => {
    setBusy(true);
    setError(null);
    try { await post("/clock", body); onChange(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const speed = state.seconds_per_day === 86400 ? "Real time" : `1 day = ${state.seconds_per_day} sec`;
  return (
    <div className="clock">
      <div className="clock-face">
        <strong>{day(state.now!)}</strong> <span>{time(state.now!)}</span>
        <small>{state.paused ? "Paused" : speed}</small>
      </div>
      <Button kind="plain" disabled={busy} onClick={() => change({ paused: !state.paused })}>
        <Icon name={state.paused ? "play" : "pause"} />{state.paused ? "Start" : "Pause"}
      </Button>
      <Button kind="plain" disabled={busy} onClick={() => change({ skip_days: 1 })}><Icon name="skip" />Skip a day</Button>
      {error && <Problem>{error}</Problem>}
    </div>
  );
}
