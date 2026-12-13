"use client";

// Progress of a run, and the case's full audit history.
import { useEffect, useState } from "react";

import { api, errorText, type AuditEntry } from "@/api/client";
import { NODES, formatTime, nodeLabel } from "@/lib/format";

import { ErrorNote } from "./ui";

export function Progress({
  done,
  active,
  waitingFor,
  failed,
}: {
  done: Set<string>;
  active: string[]; // nodes running now
  waitingFor: string[]; // nodes paused for the investigator
  failed: boolean;
}) {
  // Only one of the two writers runs, and only the SAR draft has its claims checked.
  const closing = done.has("close_memo");
  const nodes = NODES.filter(
    (n) =>
      !(n === "close_memo" && done.has("sar_writer")) &&
      !((n === "sar_writer" || n === "citation_check") && closing),
  );
  return (
    <ol className="space-y-0.5 text-sm">
      {nodes.map((n) => {
        const state = done.has(n)
          ? "done"
          : waitingFor.includes(n)
            ? "waiting"
            : active.includes(n)
              ? "running"
              : "pending";
        return (
          <li key={n} className="flex items-center gap-2">
            <span
              className={`flex h-4 w-4 items-center justify-center rounded-full text-[10px] ${
                state === "done"
                  ? "bg-emerald-600 text-white"
                  : state === "running"
                    ? "animate-pulse bg-sky-500"
                    : state === "waiting"
                      ? "bg-amber-400"
                      : "bg-stone-200"
              }`}
            >
              {state === "done" ? "✓" : ""}
            </span>
            <span
              className={
                state === "pending" ? "text-stone-400" : state === "running" ? "font-medium" : ""
              }
            >
              {nodeLabel(n)}
              {state === "running" && " …"}
              {state === "waiting" && " (waiting for you)"}
            </span>
          </li>
        );
      })}
      {failed && <li className="pt-1 text-xs text-red-700">The run stopped early.</li>}
    </ol>
  );
}

/** One line per audit event, in words. */
function describe(entry: AuditEntry): { title: string; body?: string; tone?: string } {
  const d = entry.detail as Record<string, unknown>;
  switch (entry.event) {
    case "queued":
      return { title: `Queued (${d.priority} priority)` };
    case "running":
      return { title: "Worker started the run" };
    case "step":
      return { title: `Finished: ${nodeLabel(String(d.node))}`, tone: "text-stone-600" };
    case "llm_call": {
      const prompts = d.prompts ? Object.entries(d.prompts as Record<string, unknown>) : [];
      const parts = [
        `model ${d.model}`,
        prompts.length ? `prompts ${prompts.map(([k, v]) => `${k} v${v}`).join(", ")}` : "",
        typeof d.latency_s === "number" ? `${d.latency_s.toFixed(1)} s` : "",
        d.prompt_tokens ? `${d.prompt_tokens} in / ${d.completion_tokens} out tokens` : "",
        d.attempt && Number(d.attempt) > 1 ? `attempt ${d.attempt}` : "",
        d.error ? `error: ${d.error}` : "",
      ];
      return {
        title: `AI call: ${nodeLabel(String(d.node))}`,
        body: parts.filter(Boolean).join(" · "),
        tone: "text-indigo-800",
      };
    }
    case "review":
      return {
        title: `Investigator ${d.action === "override" ? "overrode" : d.action === "edit" ? "edited and approved" : "approved"}: ${d.reviewer}`,
        body: d.reason ? `Reason: ${d.reason}` : undefined,
        tone: "font-medium text-amber-900",
      };
    case "finalized":
      return { title: `Finalized: ${d.outcome ?? ""}`, tone: "font-medium" };
    case "question":
      return { title: `Question: ${d.question}` };
    case "ask":
      return {
        title: d.answered ? "Answered the question" : "Could not answer the question",
        body: (d.answer as { text: string }[] | undefined)?.map((s) => s.text).join(" "),
      };
    case "error":
    case "timeout":
      return { title: `Run ${entry.event}`, body: String(d.reason ?? ""), tone: "text-red-700" };
    default:
      return { title: entry.event, body: JSON.stringify(d) };
  }
}

export function AuditTimeline({ caseId, version }: { caseId: string; version: number }) {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showCalls, setShowCalls] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .GET("/cases/{case_id}/audit", { params: { path: { case_id: caseId } } })
      .then(({ data, error }) => {
        if (!live) return;
        if (error || !data) setError(errorText(error));
        else setEntries(data);
      });
    return () => {
      live = false;
    };
  }, [caseId, version]);

  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!entries) return <p className="text-sm text-stone-500">Loading history…</p>;
  const shown = showCalls ? entries : entries.filter((e) => e.event !== "llm_call");
  return (
    <div className="space-y-2">
      <label className="flex items-center gap-1.5 text-xs text-stone-600">
        <input
          type="checkbox"
          checked={showCalls}
          onChange={(e) => setShowCalls(e.target.checked)}
        />
        Show each AI call (model, prompt versions, tokens, time)
      </label>
      <ol className="space-y-1.5 border-l border-stone-200 pl-3">
        {shown.map((e) => {
          const { title, body, tone } = describe(e);
          return (
            <li key={e.id} className="text-sm">
              <span className="mr-2 font-mono text-xs text-stone-400">{formatTime(e.at)}</span>
              <span className={tone}>{title}</span>
              {body && <p className="text-xs break-words text-stone-500">{body}</p>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
