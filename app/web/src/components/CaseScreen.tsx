"use client";

// Screen 2: one case. Left: the alert and the recommendation. Centre: the report, with
// every sentence linked to its evidence, the review controls and follow-up questions.
// Right: the evidence.
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { API_URL, api, errorText, type Answer, type CaseView, type Evidence } from "@/api/client";
import { ACTIVE, type EvidenceTab, finishedNodes, nodeLabel, tabOf } from "@/lib/format";

import { AskPanel, ReviewPanel } from "./Actions";
import { EvidencePanel } from "./Evidence";
import { AuditTimeline, Progress } from "./History";
import { type Selection, SentenceList } from "./Report";
import { ErrorNote, Panel, StatusBadge, Tabs } from "./ui";

type Step = { id: number; event: string; detail: unknown };
const STREAMED = [
  "queued",
  "running",
  "step",
  "review",
  "finalized",
  "error",
  "timeout",
  "question",
  "ask",
];
type CentreTab = "report" | "findings" | "history";

export function CaseScreen({ caseId }: { caseId: string }) {
  const [view, setView] = useState<CaseView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [selection, setSelection] = useState<Selection>(null);
  const [evidenceTab, setEvidenceTab] = useState<EvidenceTab>("txn");
  const [centre, setCentre] = useState<CentreTab>("report");
  const [version, setVersion] = useState(0); // bumps the history when the case changes
  const [stream, setStream] = useState(0); // bumps to follow the run again after a review

  const load = useCallback(async () => {
    const { data, error } = await api.GET("/cases/{case_id}", {
      params: { path: { case_id: caseId } },
    });
    if (error || !data) setError(errorText(error));
    else {
      setError(null);
      setView(data);
      setAnswers(data.answers);
      setVersion((v) => v + 1);
    }
  }, [caseId]);

  // Progress: replay the case's history, then follow it live until the run stops.
  useEffect(() => {
    const source = new EventSource(`${API_URL}/cases/${encodeURIComponent(caseId)}/events`);
    let refresh: ReturnType<typeof setTimeout> | undefined;
    const onStep = (e: MessageEvent<string>) => {
      const entry = JSON.parse(e.data) as Step;
      // A reopened stream replays the history: keep each event once.
      setSteps((s) => (s.some((x) => x.id === entry.id) ? s : [...s, entry]));
      // Show the new state shortly after each step, without reloading on every event.
      clearTimeout(refresh);
      refresh = setTimeout(load, 400);
    };
    for (const name of STREAMED) source.addEventListener(name, onStep);
    source.addEventListener("end", () => {
      source.close();
      load();
    });
    return () => {
      clearTimeout(refresh);
      source.close();
    };
  }, [caseId, load, stream]);

  const evidence = useMemo(() => {
    const all = new Map<string, Evidence>();
    for (const e of view?.evidence ?? []) all.set(e.evidence_id, e);
    for (const a of answers) for (const e of a.evidence) all.set(e.evidence_id, e);
    return [...all.values()];
  }, [view, answers]);

  const select = (next: Selection) => {
    setSelection(next);
    const first = evidence.find((e) => e.evidence_id === next?.ids[0]);
    if (first) setEvidenceTab(tabOf(first));
  };

  if (error && !view) {
    return (
      <div className="space-y-2">
        <Link href="/" className="text-sm text-stone-500 hover:underline">
          ← Alert queue
        </Link>
        <ErrorNote>{error}</ErrorNote>
      </div>
    );
  }
  if (!view) return <p className="text-sm text-stone-500">Loading case…</p>;

  const done = finishedNodes(steps);
  const running = ACTIVE.includes(view.status);
  const ids = selection?.ids ?? [];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/" className="text-sm text-stone-500 hover:underline">
          ← Alert queue
        </Link>
        <h1 className="text-lg font-semibold">
          Case <span className="font-mono">{view.case_id}</span>
        </h1>
        <StatusBadge status={view.status} />
        {view.qa_flag && (
          <span className="rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800">
            QA sample
          </span>
        )}
        {error && <span className="text-xs text-red-700">{error}</span>}
      </div>

      <div className="grid gap-3 lg:grid-cols-[280px_minmax(0,1fr)_minmax(0,420px)]">
        <div className="space-y-3">
          <Summary view={view} evidence={evidence} />
          <Panel title={running ? "Running…" : "Run steps"}>
            <Progress
              done={done}
              active={running ? view.waiting_for.filter((n) => !done.has(n)) : []}
              waitingFor={running ? [] : view.waiting_for}
              failed={view.status === "error" || view.status === "timeout"}
            />
          </Panel>
        </div>

        <div className="min-w-0 space-y-3">
          <Panel>
            <Tabs
              tabs={[
                { id: "report", label: reportTitle(view) },
                { id: "findings", label: `Analyst findings (${view.findings.length})` },
                { id: "history", label: "History" },
              ]}
              active={centre}
              onChange={setCentre}
            />
            <div className="pt-3">
              {centre === "report" && (
                <ReportTab view={view} selection={selection} onSelect={select} />
              )}
              {centre === "findings" && (
                <FindingsTab view={view} selection={selection} onSelect={select} />
              )}
              {centre === "history" && <AuditTimeline caseId={caseId} version={version} />}
            </div>
          </Panel>
          {view.waiting_for.includes("human_review") && (
            <ReviewPanel
              view={view}
              onDone={(v) => {
                setView(v);
                setVersion((n) => n + 1);
                setStream((n) => n + 1);
              }}
            />
          )}
          <AskPanel
            view={view}
            answers={answers}
            onAnswer={(a) => {
              setAnswers((all) => [...all, a]);
              setVersion((n) => n + 1);
            }}
            selection={selection}
            onSelect={select}
          />
        </div>

        <Panel
          title="Evidence"
          className="lg:sticky lg:top-3 lg:max-h-[calc(100vh-1.5rem)] lg:self-start lg:overflow-hidden"
          actions={
            ids.length > 0 && (
              <button
                className="text-xs text-stone-500 hover:underline"
                onClick={() => setSelection(null)}
              >
                Clear highlight ({ids.join(", ")})
              </button>
            )
          }
        >
          <div className="lg:max-h-[calc(100vh-6rem)]">
            <EvidencePanel
              evidence={evidence}
              tab={evidenceTab}
              onTab={setEvidenceTab}
              selected={ids}
            />
          </div>
        </Panel>
      </div>
    </div>
  );
}

function reportTitle(view: CaseView): string {
  if (view.decision?.action === "close") return "Close memo";
  if (view.decision?.action === "escalate") return "SAR draft";
  return "Report";
}

function Summary({ view, evidence }: { view: CaseView; evidence: Evidence[] }) {
  const identity = evidence.find((e) => e.tool === "identity")?.value as
    | Record<string, string>
    | undefined;
  const alert = view.alert as Record<string, string> | null;
  const decision = view.decision;
  const score = view.risk_score;
  return (
    <Panel title="Alert">
      <dl className="space-y-1.5 text-sm">
        <Field label="Customer">
          {identity?.name ?? "—"}
          {identity?.occupation_or_industry && (
            <span className="text-stone-500"> · {identity.occupation_or_industry}</span>
          )}
        </Field>
        <Field label="Account">
          <span className="font-mono text-xs">{identity?.account_id ?? "—"}</span>
        </Field>
        <Field label="Alert">
          <span className="font-mono text-xs">{view.alert_id}</span>
          {alert?.rule && <span className="text-stone-500"> · rule {alert.rule}</span>}
        </Field>
        {alert && (
          <Field label="Window">
            {alert.window_start} → {alert.window_end}
          </Field>
        )}
        <div className="my-2 border-t border-stone-100" />
        <Field label="Recommendation">
          {decision?.action ? (
            <span
              className={`rounded px-1.5 py-0.5 text-sm font-semibold ${
                decision.action === "escalate"
                  ? "bg-rose-100 text-rose-800"
                  : "bg-emerald-100 text-emerald-800"
              }`}
            >
              {decision.action === "escalate" ? "Escalate (file SAR)" : "Close"}
            </span>
          ) : (
            "—"
          )}
        </Field>
        {decision && (
          <p className="text-xs text-stone-500">
            {decision.decided_by === "policy"
              ? `Decided by bank policy${
                  decision.model_action && decision.model_action !== decision.action
                    ? `; the AI alone would have chosen ${decision.model_action}`
                    : ""
                }.`
              : "Decided by the AI."}
          </p>
        )}
        {decision?.typology && <Field label="Typology">{decision.typology}</Field>}
        {score !== null && score !== undefined && (
          <Field label="Risk score">
            <div className="flex items-center gap-2">
              <div className="h-1.5 w-24 rounded bg-stone-200">
                <div
                  className={`h-1.5 rounded ${score >= 0.5 ? "bg-rose-500" : "bg-emerald-500"}`}
                  style={{ width: `${Math.round(score * 100)}%` }}
                />
              </div>
              <span className="font-mono text-xs">{score.toFixed(2)}</span>
              <span className="text-xs text-stone-400">{view.risk_version}</span>
            </div>
          </Field>
        )}
        {view.outcome && (
          <Field label="Outcome">
            <span className="font-semibold">{view.outcome}</span>
            {view.auto_closed && <span className="text-stone-500"> (auto-closed)</span>}
          </Field>
        )}
        {view.human_action && (
          <p className="rounded bg-stone-100 px-2 py-1 text-xs">
            {view.human_action.reviewer}{" "}
            {view.human_action.action === "override"
              ? "overrode"
              : view.human_action.action === "edit"
                ? "edited and approved"
                : "approved"}
            {view.human_action.reason && `: “${view.human_action.reason}”`}
          </p>
        )}
        {view.flags.length > 0 && (
          <p className="text-xs text-amber-800">Flags: {view.flags.join(", ")}</p>
        )}
        {Object.entries(view.node_errors).map(([node, why]) => (
          <p key={node} className="text-xs text-red-700">
            {nodeLabel(node)} failed: {why}
          </p>
        ))}
      </dl>
    </Panel>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-stone-500">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ReportTab({
  view,
  selection,
  onSelect,
}: {
  view: CaseView;
  selection: Selection;
  onSelect: (s: Selection) => void;
}) {
  const failed = view.citation_reports.filter((r) => !r.passed);
  const edited = view.human_action?.action === "edit";
  return (
    <div className="space-y-4">
      {!view.report && !view.decision && (
        <p className="text-sm text-stone-500">The report appears when the run gets there.</p>
      )}
      {view.report && (
        <>
          <p className="text-xs text-stone-500">
            Click a sentence to see the evidence behind it. <Badge code /> sentences are written
            by code straight from the evidence; <Badge /> sentences are written by the AI and
            checked against it.
          </p>
          <SentenceList
            sentences={view.report}
            prefix="report"
            selection={selection}
            onSelect={onSelect}
            showSections={view.decision?.action !== "close"}
          />
        </>
      )}
      {edited && view.report_text && (
        <div>
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-stone-500 uppercase">
            Report as edited by {view.human_action?.reviewer}
          </h3>
          <pre className="rounded bg-stone-50 p-2 text-xs whitespace-pre-wrap">
            {view.report_text}
          </pre>
        </div>
      )}
      {view.decision && view.decision.action === "escalate" && (
        <div>
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-stone-500 uppercase">
            Why the case was escalated
          </h3>
          <SentenceList
            sentences={view.decision.rationale}
            prefix="decision"
            selection={selection}
            onSelect={onSelect}
            showSections={false}
          />
        </div>
      )}
      {failed.length > 0 && (
        <details className="text-xs text-stone-600">
          <summary className="cursor-pointer">
            The citation check sent the draft back {failed.length}{" "}
            {failed.length === 1 ? "time" : "times"}
          </summary>
          <ul className="mt-1 list-disc pl-5">
            {failed.flatMap((r, i) =>
              r.issues.map((issue, j) => <li key={`${i}-${j}`}>{issue.problem}</li>),
            )}
          </ul>
        </details>
      )}
    </div>
  );
}

function Badge({ code = false }: { code?: boolean }) {
  return (
    <span
      className={`rounded px-1 text-[10px] ${
        code ? "bg-emerald-50 text-emerald-700" : "bg-indigo-50 text-indigo-700"
      }`}
    >
      {code ? "code" : "AI"}
    </span>
  );
}

function FindingsTab({
  view,
  selection,
  onSelect,
}: {
  view: CaseView;
  selection: Selection;
  onSelect: (s: Selection) => void;
}) {
  const byNode = new Map<string, typeof view.findings>();
  for (const f of view.findings) byNode.set(f.node, [...(byNode.get(f.node) ?? []), f]);
  if (byNode.size === 0) {
    return <p className="text-sm text-stone-500">No findings yet.</p>;
  }
  return (
    <div className="space-y-3">
      {[...byNode.entries()].map(([node, findings]) => (
        <div key={node}>
          <h3 className="mb-0.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
            {nodeLabel(node)}
          </h3>
          <ul className="space-y-0.5">
            {findings.map((f, i) => (
              <li key={i} className="flex items-start gap-2">
                <span
                  className={`mt-1.5 rounded px-1 text-[10px] uppercase ${
                    f.severity === "high"
                      ? "bg-rose-100 text-rose-800"
                      : f.severity === "medium"
                        ? "bg-amber-100 text-amber-800"
                        : "bg-stone-100 text-stone-600"
                  }`}
                >
                  {f.severity}
                </span>
                <SentenceList
                  sentences={[
                    {
                      section: "finding",
                      text: f.text,
                      evidence_ids: f.evidence_ids,
                      written_by: "model",
                    },
                  ]}
                  prefix={`finding-${node}-${i}`}
                  selection={selection}
                  onSelect={onSelect}
                  showSections={false}
                />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
