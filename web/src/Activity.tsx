import { useEffect, useState } from "react";
import { type ActivityRow, get, useLive } from "./api";
import { Button, Choices, Empty, Loading, Problem, Search } from "./ui";
import { fullDay, isoDay, time } from "./words";

type Kind = "all" | "emails" | "replies" | "handovers" | "person";
interface Page { rows: ActivityRow[]; more: boolean }

export function Activity() {
  const [kind, setKind] = useState<Kind>("all");
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearch(typed), 250);
    return () => clearTimeout(timer);
  }, [typed]);

  const query = new URLSearchParams({ search });
  if (kind === "person") query.set("actor", "person");
  else if (kind !== "all") query.set("kind", kind);

  return (
    <>
      <div className="page-head"><h1>Activity</h1><p className="muted">Everything the agent and people did, and why</p></div>
      <div className="tools">
        <Choices label="Filter activity" value={kind} onChange={setKind} options={[
          { id: "all", label: "All" }, { id: "emails", label: "Emails sent" }, { id: "replies", label: "Replies" },
          { id: "handovers", label: "Sent to a person" }, { id: "person", label: "Done by a person" },
        ]} />
        <Search label="Search customer or invoice" value={typed} onChange={setTyped} />
      </div>
      <Feed key={query.toString()} query={query.toString()} />
    </>
  );
}

function Feed({ query }: { query: string }) {
  const { data, error } = useLive<Page>(`/activity?${query}`);
  const [older, setOlder] = useState<Page | null>(null);
  const [seen, setSeen] = useState<Map<number, ActivityRow>>(new Map());
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  // New rows push old ones off the first page, so keep every row we have shown.
  useEffect(() => {
    if (data) setSeen((old) => new Map([...old, ...data.rows.map((r) => [r.id, r] as const)]));
  }, [data]);

  if (!data) return error ? <Problem>{error}</Problem> : <Loading rows={10} />;
  if (!data.rows.length) return <Empty title="No activity here">Try another filter or a different search.</Empty>;

  const rows = [...seen.values()].sort((a, b) => b.id - a.id);
  const more = older ? older.more : data.more;
  const load = async () => {
    setBusy(true);
    setFailed(null);
    try {
      const page = await get<Page>(`/activity?${query}&before=${rows[rows.length - 1]!.id}`);
      setOlder(page);
      setSeen((old) => new Map([...old, ...page.rows.map((r) => [r.id, r] as const)]));
    } catch (e) { setFailed((e as Error).message); } finally { setBusy(false); }
  };

  const days: [string, ActivityRow[]][] = [];
  for (const r of rows) {
    const d = isoDay(r.business_at);
    if (days.at(-1)?.[0] === d) days.at(-1)![1].push(r); else days.push([d, [r]]);
  }

  return (
    <>
      {error && <Problem>{error}</Problem>}
      {days.map(([d, list]) => (
        <section key={d} className="feed">
          <h2>{fullDay(d)}</h2>
          <ol>
            {list.map((r) => (
              <li key={r.id}>
                <time>{time(r.business_at)}</time>
                <div className="feed-what"><strong>{r.event}</strong>{r.actor === "person" && <small className="by">By a person</small>}</div>
                <div className="feed-why"><p>{r.reason}</p>{r.reply_text && <q>{r.reply_text}</q>}</div>
                <div className="feed-who">{r.invoice_no ? <><a href={`#/invoices/${r.invoice_no}`}>{r.invoice_no}</a><small>{r.customer}</small></> : <small>No invoice yet</small>}</div>
              </li>
            ))}
          </ol>
        </section>
      ))}
      {failed && <Problem>{failed}</Problem>}
      {more && <div className="older"><Button disabled={busy} onClick={load}>{busy ? "Loading" : "Show older"}</Button></div>}
    </>
  );
}
