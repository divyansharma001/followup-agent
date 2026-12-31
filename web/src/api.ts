import { useCallback, useEffect, useRef, useState } from "react";

export type Status =
  | "chasing" | "promised" | "disputed" | "waiting_confirmation" | "needs_decision" | "paid" | "closed";

export type ItemType =
  | "says_paid" | "dispute" | "promise_passed" | "no_reply" | "no_clear_answer"
  | "unread_reply" | "send_failed" | "request" | "unmatched_reply";

export interface AppState {
  loaded: boolean;
  now: string | null;
  paused: boolean;
  seconds_per_day: number | null;
  attention: number;
  agent: "starting" | "stopped" | "problem" | "running";
  problem: string | null;
  agent_email: string;
  next_email_at: string | null;
  counts: Partial<Record<Status, number>>;
  unpaid_paise: number;
}

export type SetupStep = "mail" | "inbox" | "ai" | "file";

export interface SetupState {
  started: boolean;
  mail: { ready: boolean; email: string; by: "composio" | "password" | null; key_end: string | null };
  inbox: { ready: boolean; email: string; example: string | null };
  ai: { ready: boolean; model: string; key_end: string | null };
  file: { invoices: number; customers: number; problem: string | null };
  preview: { subject: string; body: string } | null;
  steps: { name: string; day: number }[];
  seconds_per_day: number;
  seconds_between_emails: number;
  wait_days: number;
  start_now: boolean;
  start_date: string | null;
}

export interface Item {
  id: number;
  type: ItemType;
  reason: string;
  opened_at: string;
  invoice_no: string | null;
  customer: string | null;
  contact_name: string | null;
  contact_email: string | null;
  amount_paise: number | null;
  unpaid_paise: number | null;
  due_date: string | null;
  steps_sent: number | null;
  reply_text: string | null;
  reply_full: string | null;
  from_email: string | null;
  reply_subject: string | null;
  replied_at: string | null;
  attachments: string[] | null;
  claimed_paise: number | null;
  suggested_tds_paise: number;
}

export interface DashboardData {
  emails: number;
  replies: number;
  promises: { date: string; paise: number; invoices: string[]; customers: string[] }[];
  plans: { date: string; count: number; invoice_no: string; step: string | null }[];
  customers: { name: string; unpaid_paise: number; statuses: Status[]; needs_you: boolean }[];
  latest: ActivityRow[];
}

export interface InvoiceRow {
  invoice_no: string;
  customer: string;
  amount_paise: number;
  unpaid_paise: number;
  due_date: string;
  status: Status;
  steps_sent: number;
  round: number;
  next_action_at: string | null;
  promised_date: string | null;
}

export interface ActivityRow {
  id: number;
  actor: "agent" | "person";
  event: string;
  reason: string;
  invoice_no: string | null;
  customer?: string | null;
  reply_text?: string | null;
  business_at: string;
}

export interface InvoiceDetail extends InvoiceRow {
  contact_name: string;
  contact_email: string;
  invoice_date: string;
  close_note: string | null;
  total_steps: number;
  emails: { id: number; step: number; round: number; to_email: string; subject: string; body: string; status: string; business_at: string }[];
  replies: { id: number; from_email: string; subject: string; new_text: string; automatic: boolean; status: string; attachments: string[]; business_at: string }[];
  promises: { amount_paise: number; promised_date: string; status: string }[];
  payments: { amount_paise: number; tds_paise: number; note: string | null; business_at: string }[];
  open_items: { id: number; type: ItemType; reason: string }[];
  activity: ActivityRow[];
}

/** `step` says which part of the set up needs fixing. */
export class Failure extends Error {
  constructor(message: string, readonly step?: SetupStep) { super(message); }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  let answer: Response;
  try {
    answer = await fetch(`/api${path}`, body === undefined ? undefined : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Cannot reach the server. Check that it is running, then try again.");
  }
  if (!answer.ok) {
    const body = await answer.json().catch(() => null);
    throw new Failure(typeof body?.detail === "string" ? body.detail : "That did not work. Check what you typed and try again.", body?.step);
  }
  return answer.json();
}

export const get = <T,>(path: string) => call<T>(path);
export const post = <T = unknown,>(path: string, body: unknown) => call<T>(path, body);

/** Loads a path and keeps it fresh. Old data stays on screen while new data loads. */
export function useLive<T>(path: string, every = 4000) {
  const [state, setState] = useState<{ path: string; data: T | null; error: string | null }>({ path, data: null, error: null });
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const data = await get<T>(path);
      if (mine === latest.current) setState({ path, data, error: null });
    } catch (e) {
      if (mine === latest.current)
        setState((s) => ({ path, data: s.path === path ? s.data : null, error: (e as Error).message }));
    }
  }, [path]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => { if (!document.hidden) void refresh(); }, every);
    return () => { clearInterval(timer); latest.current++; };
  }, [refresh, every]);

  return { data: state.path === path ? state.data : null, error: state.path === path ? state.error : null, refresh };
}
