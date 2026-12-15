"use client";

// The evidence panel: what each tool found, in tabs. Selected evidence is highlighted.
import { useEffect, useRef } from "react";

import type { Evidence } from "@/api/client";
import {
  EVIDENCE_TABS,
  type EvidenceTab,
  fieldLabel,
  formatValue,
  toolLabel,
} from "@/lib/format";

import { Tabs } from "./ui";

type Row = Record<string, unknown>;

export function EvidencePanel({
  evidence,
  tab,
  onTab,
  selected,
}: {
  evidence: Evidence[];
  tab: EvidenceTab;
  onTab: (tab: EvidenceTab) => void;
  selected: string[];
}) {
  const shown = evidence.filter((e) =>
    (EVIDENCE_TABS.find((t) => t.id === tab)?.sources as readonly string[]).includes(
      e.source,
    ),
  );
  const tabs = EVIDENCE_TABS.map((t) => {
    const count = evidence.filter((e) =>
      (t.sources as readonly string[]).includes(e.source),
    ).length;
    const hit = evidence.some(
      (e) =>
        (t.sources as readonly string[]).includes(e.source) &&
        selected.includes(e.evidence_id),
    );
    return {
      id: t.id,
      label: (
        <span className={hit ? "font-semibold text-amber-700" : ""}>
          {t.label} <span className="text-xs text-stone-400">{count}</span>
        </span>
      ),
    };
  });

  return (
    <div className="flex h-full flex-col">
      <Tabs tabs={tabs} active={tab} onChange={onTab} />
      <div className="space-y-3 overflow-y-auto pt-3">
        {shown.length === 0 && (
          <p className="text-sm text-stone-500">No evidence of this kind yet.</p>
        )}
        {shown.map((e) => (
          <EvidenceCard
            key={e.evidence_id}
            evidence={e}
            highlighted={selected.includes(e.evidence_id)}
            first={selected[0] === e.evidence_id}
          />
        ))}
      </div>
    </div>
  );
}

function EvidenceCard({
  evidence,
  highlighted,
  first,
}: {
  evidence: Evidence;
  highlighted: boolean;
  first: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (first) ref.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [first, highlighted]);

  const scalars = Object.entries(evidence.value).filter(
    ([, v]) => v === null || typeof v !== "object",
  );
  const lists = Object.entries(evidence.value).filter(
    ([, v]) => Array.isArray(v) && v.length > 0,
  ) as [string, unknown[]][];
  const objects = Object.entries(evidence.value).filter(
    ([, v]) => v !== null && typeof v === "object" && !Array.isArray(v),
  ) as [string, Row][];
  const table = (evidence.ref as { table?: string }).table;

  return (
    <div
      ref={ref}
      id={`evidence-${evidence.evidence_id}`}
      className={`rounded-md border p-2.5 transition-colors ${
        highlighted ? "border-amber-400 bg-amber-50 ring-2 ring-amber-200" : "border-stone-200"
      }`}
    >
      <div className="mb-1.5 flex items-baseline gap-2">
        <span className="rounded bg-stone-800 px-1.5 py-0.5 font-mono text-xs text-white">
          {evidence.evidence_id}
        </span>
        <span className="text-sm font-medium">{toolLabel(evidence.tool)}</span>
        {table && <span className="ml-auto text-xs text-stone-400">from {table}</span>}
      </div>
      <Values entries={scalars} />
      {objects.map(([k, v]) => (
        <div key={k} className="mt-2">
          <p className="mb-0.5 text-xs font-medium">{fieldLabel(k)}</p>
          <Values entries={Object.entries(v)} />
        </div>
      ))}
      {lists.map(([k, v]) => (
        <SubTable key={k} title={fieldLabel(k)} rows={v} />
      ))}
    </div>
  );
}

function Values({ entries }: { entries: [string, unknown][] }) {
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-stone-500">{fieldLabel(k)}</dt>
          <dd className="text-right font-mono break-words">{formatValue(k, v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function SubTable({ title, rows }: { title: string; rows: unknown[] }) {
  const objects = rows.filter((r): r is Row => r !== null && typeof r === "object");
  if (objects.length === 0) {
    return (
      <p className="mt-2 text-xs">
        <span className="text-stone-500">{title}: </span>
        {rows.map((r) => formatValue("", r)).join(" → ")}
      </p>
    );
  }
  const columns = [...new Set(objects.flatMap((r) => Object.keys(r)))];
  return (
    <div className="mt-2">
      <p className="mb-0.5 text-xs text-stone-500">{title}</p>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-stone-400">
              {columns.map((c) => (
                <th key={c} className="pr-2 font-normal whitespace-nowrap">
                  {fieldLabel(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {objects.map((r, i) => (
              <tr key={i} className="border-t border-stone-100 align-top">
                {columns.map((c) => (
                  <td key={c} className="py-0.5 pr-2 font-mono">
                    {Array.isArray(r[c]) || (r[c] !== null && typeof r[c] === "object")
                      ? JSON.stringify(r[c])
                      : formatValue(c, r[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
