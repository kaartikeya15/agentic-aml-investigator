"use client";

// Screen 1: the alert queue, with filters kept in the URL so a view can be shared.
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, errorText, type Schemas } from "@/api/client";
import { STATUSES, formatTime, statusLabel } from "@/lib/format";

import { ErrorNote, StatusBadge, button, input, primaryButton } from "./ui";

const RULES = ["R1", "R2", "R3", "R4"];
const RULE_NAMES: Record<string, string> = {
  R1: "R1 cash near threshold",
  R2: "R2 money passed through",
  R3: "R3 many senders or recipients",
  R4: "R4 volume above profile",
};
const PAGE_SIZE = 50;

export function AlertQueue() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const rule = params.get("rule") ?? "";
  const status = params.get("status") ?? "";
  const qa = params.get("qa") === "1";
  const page = Number(params.get("page") ?? "1") || 1;

  const [data, setData] = useState<Schemas["AlertPage"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [batchCount, setBatchCount] = useState(5);
  const [notice, setNotice] = useState<string | null>(null);

  const setFilter = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (!("page" in changes)) next.delete("page");
    router.replace(`${pathname}?${next}`);
  };

  const load = useCallback(async () => {
    const { data, error } = await api.GET("/alerts", {
      params: {
        query: {
          rule: rule || undefined,
          status: status && status !== "new" ? (status as Schemas["AlertRow"]["status"] & string) : undefined,
          new: status === "new",
          qa,
          page,
          page_size: PAGE_SIZE,
        },
      },
    });
    if (error || !data) setError(errorText(error));
    else {
      setError(null);
      setData(data);
    }
  }, [rule, status, qa, page]);

  useEffect(() => {
    // The first load, then a refresh every few seconds so worker progress shows up.
    const first = setTimeout(load, 0);
    const timer = setInterval(load, 5000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [load]);

  const run = async (alertId: string) => {
    setBusy(alertId);
    const { data, error } = await api.POST("/cases/{alert_id}/run", {
      params: { path: { alert_id: alertId } },
    });
    setBusy(null);
    if (error || !data) setError(errorText(error));
    else router.push(`/cases/${data.case_id}`);
  };

  const runBatch = async () => {
    setBusy("batch");
    const { data, error } = await api.POST("/batch/runs", {
      body: { count: batchCount, rule: rule || null },
    });
    setBusy(null);
    if (error || !data) setError(errorText(error));
    else {
      setNotice(
        data.length
          ? `Queued ${data.length} alerts at batch priority. \`make worker\` runs them.`
          : "Every alert matching this filter already has a case.",
      );
      load();
    }
  };

  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <h1 className="mr-auto text-lg font-semibold">Alert queue</h1>
        <label className="flex flex-col text-xs text-stone-500">
          Rule
          <select
            className={input}
            value={rule}
            onChange={(e) => setFilter({ rule: e.target.value })}
          >
            <option value="">All rules</option>
            {RULES.map((r) => (
              <option key={r} value={r}>
                {RULE_NAMES[r]}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-xs text-stone-500">
          Status
          <select
            className={input}
            value={status}
            onChange={(e) => setFilter({ status: e.target.value })}
          >
            <option value="">Any status</option>
            <option value="new">Not run</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {statusLabel(s)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1.5 pb-1 text-sm">
          <input
            type="checkbox"
            checked={qa}
            onChange={(e) => setFilter({ qa: e.target.checked ? "1" : "" })}
          />
          QA sample only
        </label>
        <div className="flex items-end gap-1.5 border-l border-stone-200 pl-3">
          <label className="flex flex-col text-xs text-stone-500">
            Batch size
            <input
              type="number"
              min={1}
              max={500}
              value={batchCount}
              onChange={(e) => setBatchCount(Number(e.target.value))}
              className={`${input} w-20`}
            />
          </label>
          <button
            className={button}
            disabled={busy === "batch" || batchCount < 1}
            onClick={runBatch}
            title="Queue alerts that were never run, in the selected rule"
          >
            Run batch
          </button>
        </div>
      </div>

      {error && <ErrorNote>{error}</ErrorNote>}
      {notice && (
        <p className="rounded border border-sky-200 bg-sky-50 px-2 py-1 text-sm text-sky-900">
          {notice}
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-stone-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-stone-50 text-left text-xs text-stone-500">
            <tr>
              <th className="px-3 py-2 font-medium">Alert</th>
              <th className="px-3 py-2 font-medium">Account</th>
              <th className="px-3 py-2 font-medium">Rule</th>
              <th className="px-3 py-2 font-medium">Alert window</th>
              <th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 font-medium">Last update</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {data?.items.map((a) => (
              <tr key={a.alert_id} className="border-t border-stone-100 hover:bg-stone-50">
                <td className="px-3 py-1.5 font-mono text-xs">{a.alert_id}</td>
                <td className="px-3 py-1.5 font-mono text-xs">{a.account_id}</td>
                <td className="px-3 py-1.5" title={RULE_NAMES[a.rule]}>
                  {a.rule}
                </td>
                <td className="px-3 py-1.5 text-xs whitespace-nowrap">
                  {a.window_start.slice(0, 10)} → {a.window_end.slice(0, 10)}
                </td>
                <td className="px-3 py-1.5">
                  <StatusBadge status={a.status} />
                  {a.qa_flag && (
                    <span className="ml-1 rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800">
                      QA
                    </span>
                  )}
                </td>
                <td className="px-3 py-1.5 text-xs text-stone-500">
                  {a.updated_at ? formatTime(a.updated_at) : ""}
                </td>
                <td className="px-3 py-1.5 text-right whitespace-nowrap">
                  {a.case_id && (
                    <Link href={`/cases/${a.case_id}`} className={`${button} mr-1.5`}>
                      Open
                    </Link>
                  )}
                  {a.status !== "queued" && a.status !== "running" && (
                    <button
                      className={a.case_id ? button : primaryButton}
                      disabled={busy === a.alert_id}
                      onClick={() => run(a.alert_id)}
                    >
                      {a.case_id ? "Run again" : "Investigate"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {data && data.items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-stone-500">
                  No alerts match these filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {data && (
        <div className="flex items-center justify-between text-sm text-stone-600">
          <span>{data.total.toLocaleString("en-US")} alerts</span>
          <div className="flex items-center gap-2">
            <button
              className={button}
              disabled={page <= 1}
              onClick={() => setFilter({ page: String(page - 1) })}
            >
              Previous
            </button>
            <span>
              Page {page} of {pages.toLocaleString("en-US")}
            </span>
            <button
              className={button}
              disabled={page >= pages}
              onClick={() => setFilter({ page: String(page + 1) })}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
