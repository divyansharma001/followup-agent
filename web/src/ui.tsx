import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useId } from "react";
import type { Status } from "./api";
import { STATUS } from "./words";

const ICONS = {
  back: "M10 3.5 5.5 8l4.5 4.5",
  search: "M7 12A5 5 0 1 0 7 2a5 5 0 0 0 0 10Zm3.6-1.4L14 14",
  pause: "M5.5 3.5v9M10.5 3.5v9",
  play: "M5 3.2v9.6l7.5-4.8L5 3.2Z",
  skip: "M3.5 3.5v9l6-4.5-6-4.5ZM12.5 3.5v9",
  check: "m3 8.5 3.2 3.2L13 5",
  clip: "m13 7.5-5.2 5.2a3 3 0 0 1-4.3-4.3l5.6-5.5a2 2 0 0 1 2.9 2.8L6.6 11a1 1 0 0 1-1.4-1.4L10 5",
};

export const Icon = ({ name }: { name: keyof typeof ICONS }) => (
  <svg className="icon" viewBox="0 0 16 16" aria-hidden="true"><path d={ICONS[name]} /></svg>
);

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
  <div className="empty"><h2>{title}</h2><p>{children}</p></div>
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

export const Search = ({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) => (
  <div className="search">
    <Icon name="search" />
    <input type="search" value={value} aria-label={label} placeholder={label} onChange={(e) => onChange(e.target.value)} />
  </div>
);
