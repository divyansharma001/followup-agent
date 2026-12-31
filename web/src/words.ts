import type { ItemType, Status } from "./api";

const INDIA = "Asia/Kolkata";
const rupee = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 0, maximumFractionDigits: 2 });

export const money = (paise: number) => rupee.format(paise / 100);

/** "2026-12-30" is a plain date, so it must not shift with time zones. */
const asDate = (value: string) => new Date(value.length === 10 ? `${value}T12:00:00+05:30` : value);

const show = (options: Intl.DateTimeFormatOptions) => {
  const f = new Intl.DateTimeFormat("en-GB", { timeZone: INDIA, ...options });
  return (value: string) => f.format(asDate(value));
};
export const day = show({ day: "numeric", month: "short", year: "numeric" });
export const shortDay = show({ day: "numeric", month: "short" });
export const time = show({ hour: "2-digit", minute: "2-digit" });
export const fullDay = show({ weekday: "long", day: "numeric", month: "long", year: "numeric" });
export const moment = (value: string) => `${shortDay(value)}, ${time(value)}`;
export const isoDay = (value: string) => new Intl.DateTimeFormat("en-CA", { timeZone: INDIA }).format(asDate(value));

export const STATUS: Record<Status, string> = {
  chasing: "Chasing",
  promised: "Promised",
  disputed: "Disputed",
  waiting_confirmation: "Waiting for confirmation",
  needs_decision: "Needs a decision",
  paid: "Paid",
  closed: "Closed",
};

/** How the invoices are doing, in the order the bar shows them. */
export const PROGRESS: [Status, string][] = [
  ["chasing", "being chased"],
  ["promised", "promised"],
  ["waiting_confirmation", "say paid"],
  ["disputed", "disputed"],
  ["needs_decision", "need a decision"],
  ["paid", "paid"],
  ["closed", "closed"],
];

/** In the order a person should work through them: money first. */
export const GROUPS: [ItemType, string][] = [
  ["says_paid", "Confirm payment"],
  ["dispute", "Disputes"],
  ["promise_passed", "Promise date passed"],
  ["no_reply", "No reply"],
  ["no_clear_answer", "Replied, no clear answer"],
  ["unread_reply", "Agent could not read the reply"],
  ["send_failed", "Email could not be delivered"],
  ["unmatched_reply", "Which invoice is this about?"],
  ["request", "Requests"],
];

/** "1,30,280.50" to paise, or null when it is not an amount. */
export function toPaise(text: string): number | null {
  const clean = text.replace(/[,\s₹]/g, "");
  return /^\d{1,12}(\.\d{1,2})?$/.test(clean) ? Math.round(Number(clean) * 100) : null;
}
export const plainAmount = (paise: number) =>
  new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(paise / 100);
