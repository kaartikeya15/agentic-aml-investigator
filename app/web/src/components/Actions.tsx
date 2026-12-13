"use client";

// The investigator's controls: approve, edit or override, and follow-up questions.
import { useEffect, useState } from "react";

import { api, errorText, type Answer, type CaseView } from "@/api/client";

import { type Selection, SentenceList } from "./Report";
import { ErrorNote, Panel, button, input, primaryButton } from "./ui";

type Mode = "approve" | "edit" | "override";
const REVIEWER_KEY = "aml.reviewer";

export function ReviewPanel({
  view,
  onDone,
}: {
  view: CaseView;
  onDone: (view: CaseView) => void;
}) {
  const [mode, setMode] = useState<Mode>("approve");
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [edited, setEdited] = useState(view.report_text ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem(REVIEWER_KEY);
    if (saved) setTimeout(() => setReviewer(saved), 0);
  }, []);

  const recommended = view.decision?.action;
  const overrideTo = recommended === "escalate" ? "close" : "escalate";
  const missing =
    !reviewer.trim()
      ? "Enter your name."
      : mode === "override" && !reason.trim()
        ? "An override needs a reason."
        : mode === "edit" && !edited.trim()
          ? "The edited report is empty."
          : null;

  const submit = async () => {
    setBusy(true);
    localStorage.setItem(REVIEWER_KEY, reviewer.trim());
    const { data, error } = await api.POST("/cases/{case_id}/review", {
      params: { path: { case_id: view.case_id } },
      body: {
        action: mode,
        reviewer: reviewer.trim(),
        reason: reason.trim(),
        edited_text: mode === "edit" ? edited : null,
      },
    });
    setBusy(false);
    if (error || !data) setError(errorText(error));
    else onDone(data);
  };

  const modes: { id: Mode; label: string; hint: string }[] = [
    {
      id: "approve",
      label: `Approve: ${recommended ?? "?"}`,
      hint: `Agree with the recommendation to ${recommended}.`,
    },
    {
      id: "edit",
      label: "Edit report",
      hint: `Agree to ${recommended}, with your corrections to the report.`,
    },
    {
      id: "override",
      label: `Override: ${overrideTo}`,
      hint: `Disagree: ${overrideTo} the case instead. A reason is required.`,
    },
  ];

  return (
    <Panel title="Your decision" className="border-amber-300">
      <div className="space-y-2">
        <div className="flex flex-wrap gap-1.5">
          {modes.map((m) => (
            <button
              key={m.id}
              onClick={() => setMode(m.id)}
              className={mode === m.id ? primaryButton : button}
            >
              {m.label}
            </button>
          ))}
        </div>
        <p className="text-xs text-stone-500">{modes.find((m) => m.id === mode)?.hint}</p>
        {mode === "edit" && (
          <textarea
            className={`${input} h-56 w-full font-mono text-xs`}
            value={edited}
            onChange={(e) => setEdited(e.target.value)}
          />
        )}
        <textarea
          className={`${input} h-16 w-full`}
          placeholder={mode === "override" ? "Why you disagree (required)" : "Note (optional)"}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <div className="flex items-center gap-2">
          <input
            className={`${input} w-48`}
            placeholder="Your name"
            value={reviewer}
            onChange={(e) => setReviewer(e.target.value)}
          />
          <button className={primaryButton} disabled={busy || !!missing} onClick={submit}>
            {busy ? "Saving…" : "Submit"}
          </button>
          {missing && <span className="text-xs text-stone-500">{missing}</span>}
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Panel>
  );
}

export function AskPanel({
  view,
  answers,
  onAnswer,
  selection,
  onSelect,
}: {
  view: CaseView;
  answers: Answer[];
  onAnswer: (answer: Answer) => void;
  selection: Selection;
  onSelect: (selection: Selection) => void;
}) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = view.status === "queued" || view.status === "running";

  const ask = async () => {
    setBusy(true);
    setError(null);
    const { data, error } = await api.POST("/cases/{case_id}/ask", {
      params: { path: { case_id: view.case_id } },
      body: { question: question.trim() },
    });
    setBusy(false);
    if (error || !data) setError(errorText(error));
    else {
      onAnswer(data);
      setQuestion("");
    }
  };

  return (
    <Panel title="Ask a follow-up question">
      <div className="space-y-3">
        {answers.map((a, i) => (
          <div key={i} className="space-y-1 border-b border-stone-100 pb-2">
            <p className="text-sm font-medium">Q: {a.question}</p>
            {a.answer.length > 0 && (
              <SentenceList
                sentences={a.answer}
                prefix={`answer-${i}`}
                selection={selection}
                onSelect={onSelect}
                showSections={false}
              />
            )}
            {!a.answered && (
              <p className="text-xs text-amber-800">
                Not answered{a.problem ? `: ${a.problem}` : "."}
              </p>
            )}
            {a.lookups.length > 0 && (
              <p className="text-xs text-stone-500">
                Looked up:{" "}
                {a.lookups
                  .map((l) => `${l.tool} for ${l.account}${l.problem ? ` (${l.problem})` : ""}`)
                  .join("; ")}
              </p>
            )}
          </div>
        ))}
        <div className="flex gap-2">
          <input
            className={`${input} flex-1`}
            placeholder={
              running
                ? "Available when the run finishes"
                : "e.g. Did the recipient pay anyone else during the alert?"
            }
            value={question}
            disabled={running || busy}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && question.trim().length >= 3) ask();
            }}
          />
          <button
            className={primaryButton}
            disabled={running || busy || question.trim().length < 3}
            onClick={ask}
          >
            {busy ? "Thinking…" : "Ask"}
          </button>
        </div>
        {busy && (
          <p className="text-xs text-stone-500">
            The local model can look up other accounts; this takes 10 to 60 seconds.
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Panel>
  );
}
