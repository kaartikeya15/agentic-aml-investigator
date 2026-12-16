// Pure helpers for the screens, kept apart so they can be unit-tested.
import type { CaseStatus, Evidence, Sentence } from "@/api/client";

/** The graph's nodes in run order (spec 11). The three analysts run side by side. */
export const NODES = [
  "intake",
  "txn_analyst",
  "network_analyst",
  "screening",
  "aggregator",
  "decision",
  "close_memo",
  "sar_writer",
  "citation_check",
  "human_review",
  "finalize",
] as const;

const NODE_LABELS: Record<string, string> = {
  intake: "Load alert and evidence",
  txn_analyst: "Transaction analyst",
  network_analyst: "Network analyst",
  screening: "Sanctions and news screening",
  aggregator: "Combine findings and risk score",
  decision: "Decide: close or escalate",
  close_memo: "Write close memo",
  sar_writer: "Write SAR draft",
  citation_check: "Check every claim's evidence",
  human_review: "Investigator review",
  finalize: "Finalize",
};

export function nodeLabel(node: string): string {
  return NODE_LABELS[node] ?? node.replaceAll("_", " ");
}

export const STATUSES = [
  "queued",
  "running",
  "in_review",
  "escalated",
  "closed",
  "error",
  "timeout",
] as const;

const STATUS_LABELS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  in_review: "Needs review",
  escalated: "Escalated",
  closed: "Closed",
  error: "Error",
  timeout: "Timed out",
};

export function statusLabel(status: CaseStatus | undefined): string {
  return status ? (STATUS_LABELS[status] ?? status) : "Not run";
}

/** Tailwind classes for a status badge. */
export function statusTone(status: CaseStatus | undefined): string {
  switch (status) {
    case "queued":
    case "running":
      return "bg-sky-100 text-sky-800";
    case "in_review":
      return "bg-amber-100 text-amber-900";
    case "escalated":
      return "bg-rose-100 text-rose-800";
    case "closed":
      return "bg-emerald-100 text-emerald-800";
    case "error":
    case "timeout":
      return "bg-red-600 text-white";
    default:
      return "bg-stone-100 text-stone-600";
  }
}

export const ACTIVE: readonly string[] = ["queued", "running"];

/** The order of a report's sections (spec 11: the five Ws and how). */
const SECTION_ORDER = ["who", "what", "when", "where", "why", "how"];

export function sectionTitle(section: string): string {
  return section.charAt(0).toUpperCase() + section.slice(1);
}

/** Sentences grouped by section, in report order; unknown sections come last. */
export function groupBySection(sentences: Sentence[]): [string, Sentence[]][] {
  const groups = new Map<string, Sentence[]>();
  for (const s of sentences) {
    groups.set(s.section, [...(groups.get(s.section) ?? []), s]);
  }
  const rank = (section: string) => {
    const i = SECTION_ORDER.indexOf(section);
    return i === -1 ? SECTION_ORDER.length : i;
  };
  return [...groups.entries()].sort(([a], [b]) => rank(a) - rank(b));
}

/** Evidence tabs: which tools' evidence each one shows. */
export const EVIDENCE_TABS = [
  { id: "txn", label: "Transactions", sources: ["txn"] },
  { id: "kyc", label: "KYC", sources: ["kyc", "identity"] },
  { id: "network", label: "Network", sources: ["graph"] },
  { id: "screening", label: "Screening", sources: ["sanctions", "media"] },
  { id: "history", label: "Past alerts", sources: ["history"] },
] as const;

export type EvidenceTab = (typeof EVIDENCE_TABS)[number]["id"];

export function tabOf(evidence: Evidence): EvidenceTab {
  const tab = EVIDENCE_TABS.find((t) =>
    (t.sources as readonly string[]).includes(evidence.source),
  );
  return tab?.id ?? "txn";
}

const TOOL_LABELS: Record<string, string> = {
  window_aggregates: "Money in and out during the alert",
  cash_structuring: "Cash deposits near the reporting threshold",
  pass_through: "Money passed straight through",
  round_amounts: "Round-number payments",
  kyc_profile: "Customer profile",
  expected_vs_actual: "Declared vs actual volume",
  identity: "Identity",
  counterparty_graph: "Counterparties",
  ach_network: "ACH payments and the accounts around them",
  similar_alerts: "How similar past alerts turned out",
  follow_money: "Cycles and payment chains",
  find_common_endpoints: "Shared senders and recipients",
  sanctions_match: "Sanctions list candidates",
  media_search: "News search",
  screening_outcome: "Screening verdict",
  who_paid_whom: "Who paid whom",
  payments_with: "Payments with an account",
  account_activity: "Another account's activity",
  path_to: "Path to an account",
};

export function toolLabel(tool: string): string {
  return TOOL_LABELS[tool] ?? tool.replaceAll("_", " ");
}

/** "inbound_usd" → "Inbound (USD)", "ach_share" → "ACH share". */
export function fieldLabel(field: string): string {
  const words = field.split("_").map((w) => {
    if (["usd"].includes(w)) return "(USD)";
    if (["ach", "kyc", "id", "dob"].includes(w)) return w.toUpperCase();
    return w;
  });
  const text = words.join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const USD = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** A value as an investigator reads it: money as dollars, shares as percentages. */
export function formatValue(field: string, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    if (field.endsWith("_usd")) return USD.format(value);
    if (field.endsWith("_share") || field.endsWith("_ratio")) {
      return `${(value * 100).toFixed(1)}%`;
    }
    return value.toLocaleString("en-US");
  }
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/** Which nodes have finished, from the `step` events seen so far. */
export function finishedNodes(events: { event: string; detail: unknown }[]): Set<string> {
  const done = new Set<string>();
  for (const e of events) {
    const node = (e.detail as { node?: string } | null)?.node;
    if (e.event === "step" && node) done.add(node);
  }
  return done;
}
