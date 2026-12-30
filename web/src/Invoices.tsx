import { useState } from "react";
import { type InvoiceRow, type Status, useLive } from "./api";
import { Choices, Empty, Loading, Pill, Problem, Search } from "./ui";
import { day, money, shortDay, STATUS } from "./words";

const STEPS = ["Reminder", "Follow-up", "Final notice"];

function next(i: InvoiceRow): string {
  switch (i.status) {
    case "chasing":
      return `${STEPS[i.steps_sent] ?? "Goes to a person"}, ${shortDay(i.next_action_at!)}`;
    case "promised":
      return i.promised_date ? `Pays by ${shortDay(i.promised_date)}` : "";
    case "paid":
    case "closed":
      return "Nothing more";
    default:
      return "Waiting for a person";
  }
}

export function Invoices() {
  const { data, error } = useLive<InvoiceRow[]>("/invoices");
  const [status, setStatus] = useState<Status | "all">("all");
  const [search, setSearch] = useState("");
  if (!data) return error ? <Problem>{error}</Problem> : <Loading rows={12} />;

  const words = search.trim().toLowerCase();
  const found = data.filter((i) => `${i.invoice_no} ${i.customer}`.toLowerCase().includes(words));
  const rows = found.filter((i) => status === "all" || i.status === status);
  const count = (s: Status) => found.filter((i) => i.status === s).length;
  const total = rows.reduce((sum, i) => sum + (i.status === "closed" ? 0 : i.unpaid_paise), 0);

  return (
    <>
      <div className="page-head">
        <h1>All invoices</h1>
        <p className="muted">{rows.length} {rows.length === 1 ? "invoice" : "invoices"}, {money(total)} still owed</p>
      </div>
      {error && <Problem>{error}</Problem>}
      <div className="tools">
        <Choices label="Filter by status" value={status} onChange={setStatus} options={[
          { id: "all", label: "All", count: found.length },
          ...(Object.keys(STATUS) as Status[]).filter((s) => count(s) || s === status).map((s) => ({ id: s, label: STATUS[s], count: count(s) })),
        ]} />
        <Search label="Search customer or invoice" value={search} onChange={setSearch} />
      </div>
      {!rows.length ? <Empty title="No invoices match">Try another status or a different search.</Empty> : (
        <table className="sheet">
          <thead><tr><th>Invoice</th><th>Customer</th><th className="num">Unpaid</th><th>Due</th><th>Status</th><th>What happens next</th></tr></thead>
          <tbody>
            {rows.map((i) => (
              <tr key={i.invoice_no}>
                <td className="c-no"><a href={`#/invoices/${i.invoice_no}`}>{i.invoice_no}</a></td>
                <td className="c-name">{i.customer}</td>
                <td className="num c-money">{money(i.unpaid_paise)}{i.unpaid_paise !== i.amount_paise && <small>of {money(i.amount_paise)}</small>}</td>
                <td className="c-due"><span className="only-small">Due </span>{day(i.due_date)}</td>
                <td className="c-status"><Pill status={i.status} /></td>
                <td className="c-next muted">{next(i)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
