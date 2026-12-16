// Small shared pieces of the screens.
import type { ReactNode } from "react";

import type { CaseStatus } from "@/api/client";
import { statusLabel, statusTone } from "@/lib/format";

export function StatusBadge({ status }: { status: CaseStatus | undefined }) {
  return (
    <span
      className={`inline-block rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${statusTone(status)}`}
    >
      {statusLabel(status)}
    </span>
  );
}

export function Panel({
  title,
  actions,
  children,
  className = "",
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-stone-200 bg-white ${className}`}>
      {title && (
        <div className="flex items-center justify-between gap-2 border-b border-stone-100 px-3 py-2">
          <h2 className="text-sm font-semibold">{title}</h2>
          {actions}
        </div>
      )}
      <div className="p-3">{children}</div>
    </section>
  );
}

export function Tabs<T extends string>({
  tabs,
  active,
  onChange,
}: {
  tabs: readonly { id: T; label: ReactNode }[];
  active: T;
  onChange: (id: T) => void;
}) {
  return (
    <div className="flex gap-1 border-b border-stone-200" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          aria-selected={active === t.id}
          onClick={() => onChange(t.id)}
          className={`-mb-px border-b-2 px-2 py-1.5 text-sm whitespace-nowrap ${
            active === t.id
              ? "border-stone-900 font-medium text-stone-900"
              : "border-transparent text-stone-500 hover:text-stone-800"
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded border border-red-200 bg-red-50 px-2 py-1 text-sm text-red-800">
      {children}
    </p>
  );
}

export const button =
  "rounded border border-stone-300 bg-white px-2.5 py-1 text-sm hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50";
export const primaryButton =
  "rounded bg-stone-900 px-2.5 py-1 text-sm text-white hover:bg-stone-700 disabled:cursor-not-allowed disabled:opacity-50";
export const input =
  "rounded border border-stone-300 bg-white px-2 py-1 text-sm focus:border-stone-500 focus:outline-none";
