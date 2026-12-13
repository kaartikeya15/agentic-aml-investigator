import { describe, expect, it } from "vitest";

import type { Evidence, Sentence } from "@/api/client";

import {
  fieldLabel,
  finishedNodes,
  formatValue,
  groupBySection,
  statusLabel,
  tabOf,
} from "./format";

const sentence = (section: string, text: string): Sentence => ({
  section,
  text,
  evidence_ids: ["T1"],
  written_by: "code",
});

describe("groupBySection", () => {
  it("orders sections who, what, when, where, why, how", () => {
    const groups = groupBySection([
      sentence("why", "b"),
      sentence("who", "a"),
      sentence("why", "c"),
      sentence("answer", "d"),
    ]);
    expect(groups.map(([s]) => s)).toEqual(["who", "why", "answer"]);
    expect(groups[1][1].map((s) => s.text)).toEqual(["b", "c"]);
  });
});

describe("formatValue", () => {
  it("shows money, shares and missing values the way an investigator reads them", () => {
    expect(formatValue("inbound_usd", 617853.01)).toBe("$617,853.01");
    expect(formatValue("ach_share", 0.8333)).toBe("83.3%");
    expect(formatValue("sender_count", 11)).toBe("11");
    expect(formatValue("longest_chain", null)).toBe("—");
    expect(formatValue("truncated", false)).toBe("No");
  });
});

describe("labels", () => {
  it("turns field names into words", () => {
    expect(fieldLabel("inbound_usd")).toBe("Inbound (USD)");
    expect(fieldLabel("ach_share")).toBe("ACH share");
  });

  it("names a case that was never run", () => {
    expect(statusLabel(null)).toBe("Not run");
    expect(statusLabel("in_review")).toBe("Needs review");
  });
});

describe("tabOf", () => {
  it("puts identity evidence under KYC and news under Screening", () => {
    const e = (source: Evidence["source"]): Evidence => ({
      evidence_id: "X1",
      source,
      tool: "t",
      ref: {},
      value: {},
    });
    expect(tabOf(e("identity"))).toBe("kyc");
    expect(tabOf(e("media"))).toBe("screening");
    expect(tabOf(e("graph"))).toBe("network");
  });
});

describe("finishedNodes", () => {
  it("collects the nodes of step events only", () => {
    const done = finishedNodes([
      { event: "running", detail: {} },
      { event: "step", detail: { node: "intake" } },
      { event: "step", detail: { node: "screening" } },
    ]);
    expect([...done]).toEqual(["intake", "screening"]);
  });
});
