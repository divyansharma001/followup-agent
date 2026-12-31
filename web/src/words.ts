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
export const weekDay = show({ weekday: "short", day: "numeric", month: "short" });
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

/** In the order the Needs attention page counts them. */
export const PROGRESS: [Status, string][] = [
  ["chasing", "Being chased"],
  ["promised", "Promised"],
  ["waiting_confirmation", "Say paid"],
  ["disputed", "Disputed"],
  ["needs_decision", "To decide"],
  ["paid", "Paid"],
  ["closed", "Closed"],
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

const TITLES: Partial<Record<ItemType, string>> = { says_paid: "Says paid", dispute: "Disputes the invoice", promise_passed: "Missed the promised date", no_clear_answer: "No clear answer", unread_reply: "Reply was unclear", send_failed: "Email not delivered", request: "Asks for something" };
export const itemTitle = (type: ItemType) => TITLES[type] ?? "No reply";

export const daysBetween = (from: string, to: string) => Math.max(0, Math.round((Date.parse(isoDay(to)) - Date.parse(isoDay(from))) / 86400000));

/** 10,00,000 is ₹10L. For chart scales only. */
export const shortMoney = (rupees: number) =>
  rupees >= 1e7 ? `₹${rupees / 1e7}Cr` : rupees >= 1e5 ? `₹${rupees / 1e5}L` : rupees >= 1000 ? `₹${rupees / 1000}K` : `₹${rupees}`;
