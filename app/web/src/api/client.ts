// The API client. Request and response types come from src/api/schema.ts, which is
// generated from the API's OpenAPI schema (`make openapi`): none are written by hand.
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type CaseView = Schemas["CaseView"];
export type Evidence = Schemas["Evidence"];
export type Sentence = Schemas["Sentence"];
export type AlertRow = Schemas["AlertRow"];
export type AuditEntry = Schemas["AuditEntry"];
export type Answer = Schemas["Answer"];
export type CaseStatus = AlertRow["status"];

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const api = createClient<paths>({ baseUrl: API_URL });

/** The API's error message, from FastAPI's `detail` (a string, or a list of problems). */
export function errorText(error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { msg?: string }) => (d.msg ?? "").replace(/^Value error, /, ""))
      .join("; ");
  }
  return "the API could not be reached";
}
