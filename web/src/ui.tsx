import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";
import { useEffect, useId, useRef, useState } from "react";
import { type AppState, type InvoiceRow, get, type ItemType, post, type Status } from "./api";
import { money, STATUS } from "./words";

const ICONS = {
  home: "M5 3h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM16 3h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-3a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM5 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2ZM16 14h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-3a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2Z",
  inbox: "M3 13h5l1.500 3h5L16 13h5M5.500 5h13L21 13v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4L5.500 5Z",
  file: "M6 3h8l5 5v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM8 12h7M8 16h5",
  pulse: "M3 12h4l3-8 4 16 3-8h4",
  gear: "M4 7h9M19 7h1M4 17h1M11 17h9M16 4.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5ZM8 14.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5Z",
  cash: "M6 6h12a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V9a3 3 0 0 1 3-3ZM12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5Z",
  flag: "M5 21V4h13l-2.500 4L18 12H5",
  chat: "M4 5h16v11H9l-5 4V5ZM8.500 10.500h7",
  mail: "M6 5h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3ZM4 7.500l8 6 8-6",
  person: "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM5 20c.5-3.500 3.500-5 7-5s6.500 1.500 7 5",
  clock: "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17ZM12 7.500V12l3 2",
  calendar: "M6 5h12a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM4 10h16M8.500 3v4M15.500 3v4",
  spark: "M12 3.500 14 10l6.500 2-6.500 2-2 6.500-2-6.500L3.500 12 10 10l2-6.500Z",
  restart: "M5 12a7 7 0 1 0 2.200-5.100M5 4.500V8h3.500",
  back: "m15 6-6 6 6 6",
  go: "m9 6 6 6-6 6",
  search: "M11 5a6 6 0 1 0 0 12 6 6 0 0 0 0-12ZM20 20l-4.500-4.500",
  pause: "M9 6v12M15 6v12",
  play: "M8 5.500v13l10-6.500-10-6.500Z",
  skip: "m6 6 8 6-8 6V6ZM18 6v12",
  check: "m5 12.500 4.500 4.500L19 7.500",
  clip: "m19.500 11-7.800 7.800a4.500 4.500 0 0 1-6.400-6.400l8.400-8.200a3 3 0 0 1 4.300 4.200L9.900 16.500a1.500 1.500 0 0 1-2.100-2.100L15 7.500",
};
export type IconName = keyof typeof ICONS;
export type Tone = "lilac" | "peach" | "lime" | "sand" | "rose";

export const Icon = ({ name }: { name: IconName }) => (
  <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[name]} /></svg>
);

export const Tile = ({ icon, tone, children }: { icon?: IconName; tone: Tone; children?: ReactNode }) => (
  <span className={`tile ${tone}`} aria-hidden="true">{icon ? <Icon name={icon} /> : children}</span>
);

/** One icon and colour for each kind of case and status, the same on every page. */
export const ITEM_LOOK: Record<ItemType, [IconName, Tone]> = {
  says_paid: ["cash", "peach"],
  dispute: ["flag", "rose"],
  promise_passed: ["calendar", "sand"],
  no_reply: ["clock", "lilac"],
  no_clear_answer: ["chat", "lilac"],
  unread_reply: ["chat", "sand"],
  send_failed: ["mail", "rose"],
  unmatched_reply: ["file", "lilac"],
  request: ["person", "lime"],
};
export const STATUS_LOOK: Record<Status, [IconName, Tone]> = {
  chasing: ["mail", "lilac"],
  promised: ["calendar", "lime"],
  waiting_confirmation: ["cash", "peach"],
  disputed: ["flag", "rose"],
  needs_decision: ["person", "sand"],
  paid: ["check", "lime"],
  closed: ["file", "lilac"],
};

export const Pill = ({ status }: { status: Status }) => (
  <span className={`pill pill-${status}`}>{STATUS[status]}</span>
);

export function Button({ kind = "plain", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "main" | "plain" | "danger" }) {
  return <button type="button" className={`button button-${kind}`} {...rest} />;
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: (id: string, hintId?: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children(id, hint ? `${id}-hint` : undefined)}
      {hint && <p className="hint" id={`${id}-hint`}>{hint}</p>}
    </div>
  );
}

export const Problem = ({ children }: { children: ReactNode }) => <p className="problem" role="alert">{children}</p>;

export const Empty = ({ title, children }: { title: string; children: ReactNode }) => (
  <div className="empty card"><Tile icon="check" tone="lime" /><h2>{title}</h2><p>{children}</p></div>
);

export const Loading = ({ rows = 6 }: { rows?: number }) => (
  <div className="loading" role="status" aria-label="Loading">
    {Array.from({ length: rows }, (_, i) => <span key={i} />)}
  </div>
);

export function Choices<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: { id: T; label: string; count?: number }[]; onChange: (id: T) => void;
}) {
  return (
    <div className="choices" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}>
          {o.label}{o.count !== undefined && <span className="count">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** The top of every page. With `filter`, the search box filters this page. Without, it jumps to an invoice. */
export function Head({ title, lead, done, extra, filter, search = true, headingRef }: {
  title: ReactNode; lead?: ReactNode; done?: string | null; extra?: ReactNode; headingRef?: Ref<HTMLHeadingElement>;
  search?: boolean; filter?: { value: string; onChange: (value: string) => void };
}) {
  return (
    <header className="head">
      <div className="head-text">
        <div className="head-title"><h1 ref={headingRef} tabIndex={-1}>{title}</h1>{extra}</div>
        {lead && <p className="lead">{lead}</p>}
      </div>
      <p className="done" role="status">{done && <><Icon name="check" />{done}</>}</p>
      {filter ? (
        <div className="search">
          <Icon name="search" />
          <input type="search" value={filter.value} aria-label="Filter by customer or invoice" placeholder="Search customer or invoice" onChange={(e) => filter.onChange(e.target.value)} />
        </div>
      ) : search && <Jump />}
    </header>
  );
}

function Jump() {
  const [text, setText] = useState("");
  const [rows, setRows] = useState<InvoiceRow[] | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const words = text.trim().toLowerCase();
  const found = (rows ?? []).filter((i) => `${i.invoice_no} ${i.customer}`.toLowerCase().includes(words)).slice(0, 7);
  const show = open && !!words && !!rows;

  useEffect(() => {
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    addEventListener("pointerdown", away);
    addEventListener("focusin", away);
    return () => { removeEventListener("pointerdown", away); removeEventListener("focusin", away); };
  }, []);

  return (
    <div className="search" ref={box} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
      <Icon name="search" />
      <form role="search" onSubmit={(e) => { e.preventDefault(); if (show && found[0]) location.hash = `#/invoices/${found[0].invoice_no}`; }}>
        <input type="search" value={text} aria-label="Search customer or invoice" placeholder="Search customer or invoice"
          onFocus={() => { setOpen(true); get<InvoiceRow[]>("/invoices").then(setRows, () => setRows([])); }}
          onChange={(e) => { setText(e.target.value); setOpen(true); }} />
      </form>
      {show && (
        <div className="found card">
          {found.length ? <ul>{found.map((i) => (
            <li key={i.invoice_no}><a href={`#/invoices/${i.invoice_no}`} onClick={() => setOpen(false)}>
              <span><b>{i.customer}</b><small>{i.invoice_no}, {STATUS[i.status].toLowerCase()}</small></span><b>{money(i.unpaid_paise)}</b>
            </a></li>
          ))}</ul> : <p className="muted">No customer or invoice matches.</p>}
        </div>
      )}
    </div>
  );
}

/** Pause, start and skip. The side menu and Settings both use it. */
export function useClock(state: AppState, onChange: () => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const change = async (body: object) => {
    setBusy(true);
    setError(null);
    try { await post("/clock", body); await onChange(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return { busy, error, toggle: () => change({ paused: !state.paused }), skip: () => change({ skip_days: 1 }) };
}
