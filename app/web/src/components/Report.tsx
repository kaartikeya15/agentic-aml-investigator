"use client";

// Sentences as clickable chips: clicking one highlights the evidence it rests on.
import type { Sentence } from "@/api/client";
import { groupBySection, sectionTitle } from "@/lib/format";

export type Selection = { key: string; ids: string[] } | null;

export function SentenceChip({
  sentence,
  id,
  selection,
  onSelect,
}: {
  sentence: Sentence;
  id: string;
  selection: Selection;
  onSelect: (selection: Selection) => void;
}) {
  const active = selection?.key === id;
  return (
    <button
      type="button"
      onClick={() => onSelect(active ? null : { key: id, ids: sentence.evidence_ids })}
      className={`group mr-1 mb-1 inline rounded px-1 py-0.5 text-left text-sm leading-relaxed transition-colors ${
        active ? "bg-amber-200" : "hover:bg-amber-50"
      }`}
      title={`Written by ${sentence.written_by === "code" ? "code, from the evidence" : "the AI"}. Click to see its evidence.`}
    >
      {sentence.text}
      <span className="ml-1 inline-flex gap-0.5 align-middle">
        {sentence.evidence_ids.map((e) => (
          <span
            key={e}
            className={`rounded px-1 font-mono text-[10px] ${
              active ? "bg-amber-500 text-white" : "bg-stone-200 text-stone-600"
            }`}
          >
            {e}
          </span>
        ))}
        <span
          className={`rounded px-1 text-[10px] ${
            sentence.written_by === "code"
              ? "bg-emerald-50 text-emerald-700"
              : "bg-indigo-50 text-indigo-700"
          }`}
        >
          {sentence.written_by === "code" ? "code" : "AI"}
        </span>
      </span>
    </button>
  );
}

export function SentenceList({
  sentences,
  prefix,
  selection,
  onSelect,
  showSections = true,
}: {
  sentences: Sentence[];
  prefix: string;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  showSections?: boolean;
}) {
  const groups = showSections ? groupBySection(sentences) : [["", sentences] as const];
  return (
    <div className="space-y-2">
      {groups.map(([section, items]) => (
        <div key={section}>
          {showSections && (
            <h3 className="mb-0.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
              {sectionTitle(section)}
            </h3>
          )}
          <p>
            {items.map((s, i) => (
              <SentenceChip
                key={i}
                id={`${prefix}-${section}-${i}`}
                sentence={s}
                selection={selection}
                onSelect={onSelect}
              />
            ))}
          </p>
        </div>
      ))}
    </div>
  );
}
