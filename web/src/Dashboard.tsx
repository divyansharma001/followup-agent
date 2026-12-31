import { useState } from "react";
import { type AppState, type DashboardData, type Item, type Status, useLive } from "./api";
import { Head, Icon, type IconName, ITEM_LOOK, Loading, Problem, Tile, type Tone } from "./ui";
import { day, daysBetween, fullDay, isoDay, itemTitle, moment, money, shortDay, shortMoney, STATUS } from "./words";

const TONES: Tone[] = ["peach", "lilac", "sand", "lime"];

export function Dashboard({ state, now }: { state: AppState; now: string }) {
  const { data, error } = useLive<DashboardData>("/dashboard");
  const { data: items } = useLive<Item[]>("/attention");
  if (!data || !items) return error ? <Problem>{error}</Problem> : <Loading />;

  const hour = new Date().getHours();
  const hello = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const n = state.attention;

  return (
    <>
      <Head title={hello} lead={n ? `You have ${n} ${n === 1 ? "thing" : "things"} to decide.${state.counts.chasing ? " The agent is chasing the rest." : ""}` : "Nothing needs you right now. The agent is doing the chasing."} />
      {error && <Problem>{error}</Problem>}
      <div className="home">
        <div className="home-main">
          <First items={items} now={now} />
          <div className="home-pair">
            <Promised data={data} />
            <Next data={data} />
          </div>
          <Customers data={data} />
        </div>
        <div className="home-side">
          <Agent state={state} data={data} />
          <Calendar data={data} now={now} />
          <Latest data={data} />
        </div>
      </div>
    </>
  );
}

const Title = ({ children, link, to }: { children: string; link?: string; to?: string }) => (
  <div className="title"><h2>{children}</h2>{link && <a href={to}>{link}</a>}</div>
);

/** The biggest amounts first, one card for each customer. */
function First({ items, now }: { items: Item[]; now: string }) {
  const seen = new Set<string>();
  const top = [...items].sort((a, b) => (b.unpaid_paise ?? 0) - (a.unpaid_paise ?? 0))
    .filter((i) => i.customer && !seen.has(i.customer) && seen.add(i.customer)).slice(0, 3);
  return (
    <section>
      <Title link={items.length ? `View all ${items.length}` : undefined} to="#/attention">Needs you first</Title>
      {!top.length ? (
        <div className="card quiet"><Tile icon="check" tone="lime" /><p><b>Your list is clear</b>Cases appear here when a customer says they paid, disputes an invoice or does not reply.</p></div>
      ) : (
        <div className="first">
          {top.map((i) => {
            const [icon, tone] = ITEM_LOOK[i.type];
            const late = daysBetween(i.due_date!, now);
            return (
              <a key={i.id} className="card first-card" href={`#/attention/${i.id}`}>
                <span className="who"><Tile icon={icon} tone={tone} /><span><b>{i.customer}</b><small>{itemTitle(i.type)}</small></span></span>
                <span className="nums"><span><small>Unpaid</small><b>{money(i.unpaid_paise!)}</b></span><span><small>Overdue</small><b>{late} {late === 1 ? "day" : "days"}</b></span></span>
              </a>
            );
          })}
        </div>
      )}
    </section>
  );
}

/** A round number at or above the largest amount, so the scale is easy to read. */
function roundUp(rupees: number): number {
  const size = 10 ** Math.floor(Math.log10(rupees));
  return [1, 2, 5, 10].map((n) => n * size).find((n) => n >= rupees)!;
}

function Promised({ data }: { data: DashboardData }) {
  const all = data.promises;
  const shown = all.slice(0, 10);
  const biggest = shown.reduce((best, p, i) => (p.paise > shown[best]!.paise ? i : best), 0);
  const [over, setOver] = useState<number | null>(null);
  const active = over !== null && over < shown.length ? over : biggest;
  const total = all.reduce((sum, p) => sum + p.paise, 0);
  const count = new Set(all.flatMap((p) => p.invoices)).size;
  const top = shown.length ? roundUp(shown[biggest]!.paise / 100) : 0;
  const months: [string, number][] = [];
  for (const p of shown) {
    const m = new Intl.DateTimeFormat("en-GB", { month: shown.length > 5 ? "long" : "short" }).format(new Date(`${p.date}T12:00`));
    if (months.at(-1)?.[0] === m) months.at(-1)![1]++; else months.push([m, 1]);
  }

  return (
    <section className="card pad promised">
      <Title>Money promised</Title>
      {!shown.length ? <p className="muted none">No promises yet. When a customer gives a date, you see here how much should arrive and when.</p> : <>
        <p className="big">{money(total)} <small>from {count} {count === 1 ? "invoice" : "invoices"}</small></p>
        <div className="chart">
          <div className="scale" aria-hidden="true"><span>{shortMoney(top)}</span><span>{shortMoney(top / 2)}</span><span>0</span></div>
          <div className="plot">
            <ol className="bars" onPointerLeave={() => setOver(null)}>
              {shown.map((p, i) => (
                <li key={p.date} tabIndex={0} className={i === active ? "bar-on" : undefined} onPointerEnter={() => setOver(i)} onFocus={() => setOver(i)} onBlur={() => setOver(null)}
                  aria-label={`${money(p.paise)} by ${day(p.date)}, ${p.customers.join(", ")}`}>
                  <i style={{ height: `${Math.max(2.5, (p.paise / 100 / top) * 100)}%` }} />
                  {i === active && <span className={`tip ${i < shown.length / 2 ? "tip-right" : ""}`} aria-hidden="true"><b>{money(p.paise)}</b>{shortDay(p.date)}<br />{p.customers.length > 1 ? `${p.customers.length} customers` : p.customers[0]}</span>}
                </li>
              ))}
            </ol>
            <div className="dates" aria-hidden="true">{shown.map((p, i) => <span key={p.date} className={i === active ? "date-on" : undefined}>{Number(p.date.slice(8))}</span>)}</div>
            <div className="months" aria-hidden="true">{months.map(([m, size], i) => <span key={i} style={{ flexGrow: size }}>{m}</span>)}</div>
          </div>
        </div>
        {all.length > shown.length && <p className="hint">Showing the next {shown.length} dates.</p>}
      </>}
    </section>
  );
}

function Next({ data }: { data: DashboardData }) {
  const events: { date: string; icon: IconName; tone: Tone; title: string; text: string; to: string }[] = [
    ...data.promises.map((p) => ({
      date: p.date, icon: "cash" as const, tone: "lime" as const,
      title: p.customers.length === 1 ? p.customers[0]! : `${p.customers.length} customers`,
      text: `Should pay ${money(p.paise)}`, to: p.invoices.length === 1 ? `#/invoices/${p.invoices[0]}` : "#/invoices",
    })),
    ...data.plans.map((p) => ({
      date: p.date, icon: (p.step ? "mail" : "person") as IconName, tone: (p.step ? "lilac" : "sand") as Tone,
      title: p.step ?? "Your decision",
      text: p.step ? `Email to ${p.count} ${p.count === 1 ? "invoice" : "invoices"}` : `${p.count} with no answer`,
      to: p.count === 1 ? `#/invoices/${p.invoice_no}` : "#/invoices",
    })),
  ].sort((a, b) => a.date.localeCompare(b.date)).slice(0, 5);
  return (
    <section className="card pad">
      <Title>What happens next</Title>
      {!events.length ? <p className="muted none">Nothing is planned. Every invoice is waiting for you, or is finished.</p> : (
        <ul className="next">
          {events.map((e, i) => (
            <li key={i}><a href={e.to}><Tile icon={e.icon} tone={e.tone} /><span><b>{e.title}</b><small>{e.text}</small></span><time>{shortDay(e.date)}</time></a></li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Customers({ data }: { data: DashboardData }) {
  if (!data.customers.length) return null;
  const used = [...new Set(data.customers.flatMap((c) => c.statuses))] as Status[];
  return (
    <section>
      <Title link="All invoices" to="#/invoices">Who owes the most</Title>
      <ul className="customers">
        {data.customers.map((c, i) => (
          <li key={c.name}>
            <a className="card" href={`#/invoices/of/${encodeURIComponent(c.name)}`}>
              <Tile tone={TONES[i % TONES.length]!}>{c.name.split(" ").slice(0, 2).map((w) => w[0]).join("")}</Tile>
              <span className="c-who"><b>{c.name}</b><small>{c.statuses.length} {c.statuses.length === 1 ? "invoice" : "invoices"}</small></span>
              <span className="c-owes"><small>Unpaid</small><b>{money(c.unpaid_paise)}</b></span>
              <span className="parts" role="img" aria-label={c.statuses.map((s) => STATUS[s]).join(", ")}>{c.statuses.map((s, n) => <i key={n} className={`fill-${s}`} />)}</span>
              <span className={c.needs_you ? "pill pill-waiting_confirmation" : "pill pill-chasing"}>{c.needs_you ? "Needs you" : "On track"}</span>
            </a>
          </li>
        ))}
      </ul>
      <p className="legend" aria-hidden="true">{used.map((s) => <span key={s}><i className={`fill-${s}`} />{STATUS[s]}</span>)}</p>
    </section>
  );
}

function Agent({ state, data }: { state: AppState; data: DashboardData }) {
  const bad = state.agent === "stopped" || state.agent === "problem";
  return (
    <section className="agent">
      <div>
        <p><i className={bad ? "dot dot-bad" : "dot"} />{bad ? "Agent needs help" : "Agent is running"}</p>
        <h2>{data.emails} {data.emails === 1 ? "email" : "emails"} sent, {data.replies} {data.replies === 1 ? "reply" : "replies"} read</h2>
        <a href={bad ? "#/settings" : "#/activity"}>{bad ? "Open settings" : "See activity"}</a>
      </div>
      <svg viewBox="0 0 132 116" aria-hidden="true">
        <circle cx="74" cy="60" r="50" fill="#343248" />
        <g transform="rotate(-9 66 46)"><rect x="28" y="18" width="76" height="54" rx="9" fill="#e2e1fb" /><path d="m32 24 34 27 34-27" /></g>
        <g transform="rotate(6 66 74)"><rect x="24" y="48" width="76" height="54" rx="9" fill="#d7f36b" /><path d="m28 54 34 27 34-27" /></g>
        <circle cx="106" cy="42" r="14" fill="#ffc6a3" /><path d="m99.500 42 4.500 4.500 8.500-9" />
      </svg>
    </section>
  );
}

function Calendar({ data, now }: { data: DashboardData; now: string }) {
  const today = isoDay(now);
  const [shift, setShift] = useState(0);
  const first = new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) - 1 + shift, 1));
  const key = first.toISOString().slice(0, 8);
  const size = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  const promised = new Map(data.promises.map((p) => [p.date, p]));
  const name = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }).format(first);
  return (
    <section className="card pad calendar">
      <div className="title">
        <button type="button" className="round" aria-label="Earlier month" onClick={() => setShift(shift - 1)}><Icon name="back" /></button>
        <h2 aria-live="polite">{name}</h2>
        <button type="button" className="round" aria-label="Later month" onClick={() => setShift(shift + 1)}><Icon name="go" /></button>
      </div>
      <div className="weekdays" aria-hidden="true">{["S", "M", "T", "W", "T", "F", "S"].map((d, i) => <b key={i}>{d}</b>)}</div>
      <ol className="days">
        {Array.from({ length: size }, (_, i) => {
          const date = `${key}${String(i + 1).padStart(2, "0")}`, p = promised.get(date);
          const words = `${fullDay(date)}${date === today ? ", today" : ""}${p ? `, ${money(p.paise)} promised by ${p.customers.join(", ")}` : ""}`;
          return <li key={date} style={i ? undefined : { gridColumnStart: first.getUTCDay() + 1 }} title={p ? words : undefined}
            className={`${date === today ? "today" : date < today ? "past" : ""}${p ? " pays" : ""}`}><span aria-hidden="true">{i + 1}</span>{(p || date === today) && <span className="sr">{words}</span>}</li>;
        })}
      </ol>
      <p className="hint"><i />Payment promised</p>
    </section>
  );
}

function Latest({ data }: { data: DashboardData }) {
  const look = (event: string): [IconName, Tone] =>
    event.endsWith(" sent") ? ["mail", "lilac"] : event === "Promise recorded" ? ["calendar", "lime"]
      : event === "Payment recorded" ? ["cash", "lime"] : event === "Sent to a person" ? ["person", "peach"] : ["pulse", "sand"];
  return (
    <section>
      <Title link="View all" to="#/activity">Latest</Title>
      {!data.latest.length ? <p className="card pad muted">Nothing has happened yet.</p> : (
        <ul className="latest">
          {data.latest.map((r) => {
            const [icon, tone] = look(r.event);
            return <li key={r.id}><a className="card" href={r.invoice_no ? `#/invoices/${r.invoice_no}` : "#/activity"}>
              <Tile icon={icon} tone={tone} /><span><b>{r.event}</b><small>{r.customer ?? r.reason}</small></span><time>{moment(r.business_at)}</time>
            </a></li>;
          })}
        </ul>
      )}
    </section>
  );
}
