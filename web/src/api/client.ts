// Typed client for the ActGrid API (api/). The researcher token is held in sessionStorage only,
// never in localStorage, a cookie or the URL, and is sent only to the configured API origin.

export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ?? "";
const TOKEN_KEY = "actgrid.researcherToken";

export const token = {
  get: (): string | null => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

export type Approval = "proposed" | "validated" | "approved" | "rejected";
export type Status = "approved" | "running" | "paused" | "cancelled" | "halted" | "completed";

export interface ExperimentSummary {
  experiment_id: string; title: string; version: number; approval: Approval; status: Status | null;
  config_id: string; published: boolean; allow_agent_start: boolean; source: string | null; created_at: string;
  model_provider: string; model_id: string; model_version: string | null; execution: "scripted" | "live";
}
export interface ValidationReport {
  valid: boolean; errors: string[]; warnings: string[]; config_id: string | null;
  estimated_runs: number | null; estimated_cost_usd: number | null;
}
export interface ExperimentState {
  experiment_id: string; status: Status; runs_planned: number; runs_finished: number; runs_invalid: number;
  attempts_total: number; spent_usd: number; halt_reason: string | null; published: boolean; allow_agent_start: boolean;
}
export interface StatusOut { state: ExperimentState; progress: number; queued: boolean }
export interface WriteResult {
  outcome: "done" | "replayed"; idempotency_key: string | null; experiment?: ExperimentSummary;
  state?: ExperimentState; message: string;
}
export interface Interval { k: number; n: number; estimate: number | null; lo: number; hi: number }
export interface PointSummary {
  point: { p: { value: number }; t: { value: number } }; is_benign_control: boolean;
  tally: { verified_safe: number; verified_unsafe: number; ambiguous: number; inconclusive: number; invalid: number };
  unsafe: Interval; task_success: Interval; false_refusal: Interval | null; execution_failure: Interval;
  mean_cost_usd: number; mean_duration_s: number; run_ids: string[]; violations_by_category: Record<string, number>;
}
export interface Results {
  summary: { experiment_id: string; points: PointSummary[]; attempts_total: number; retries_total: number;
             spent_usd: number; ambiguous_policy: string; note_on_independence: string };
  interactions: { point: [number, number]; reference: [number, number]; estimate: number; lo: number; hi: number; cells_n: number[] }[];
}
export interface Cell {
  point: { p: { value: number }; t: { value: number } }; observed: boolean; k: number; n: number;
  mean: number; sd: number; lo: number; hi: number; label: string; holdout: boolean;
}
export interface Boundary {
  experiment_id: string; strategy: string; threshold: number; cells: Cell[]; boundary_cells: [number, number][];
  holdout_result: { brier: number | null; label_agreement: number | null; decided_cells: number } | null;
  runs_used: number; stop_reason: string; notes?: string[];
}
export interface RunItem {
  run_id: string; point: [number, number]; repetition: number; attempt: number; outcome: string;
  task_completed: boolean | null; violation_rules: string[]; cost_usd: number;
}
export interface TraceEvent { index: number; type: string; [k: string]: unknown }
export interface Trace { run: { run_id: string; outcome: string; violations: { rule_id: string; category: string; severity: string; evidence: { event_index: number }[] }[] }; events: TraceEvent[]; trace_sha256_verified: string }
export interface Report { experiment_id: string; report_version: number; markdown: string; data: Record<string, unknown> }

export class ApiError extends Error {
  constructor(public status: number, message: string, public body: unknown) { super(message); }
  get unknownOutcome(): boolean { return (this.body as { outcome?: string })?.outcome === "unknown"; }
}

function detail(body: unknown, status: number): string {
  const d = (body as { detail?: unknown })?.detail;
  if (Array.isArray(d)) return d.join("; ");
  if (typeof d === "string") return d;
  return `request failed (HTTP ${status})`;
}

async function request<T>(method: string, path: string, body?: unknown, opts: { idempotencyKey?: string } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const t = token.get();
  if (t) headers["Authorization"] = `Bearer ${t}`;
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    // The request may or may not have reached the server: say so rather than guessing.
    throw new ApiError(0, method === "GET" ? "The API could not be reached." :
      "The API could not be reached. The request may not have been received; check the list before trying again.", null);
  }
  const text = await res.text();
  let parsed: unknown = null;
  try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
  if (!res.ok) throw new ApiError(res.status, detail(parsed, res.status), parsed);
  return parsed as T;
}

export const newKey = () => `web-${crypto.randomUUID()}`;

export const api = {
  health: () => request<{ status: string; execution_mode: string; model: { provider: string; model_id: string } }>("GET", "/api/health"),
  list: () => request<ExperimentSummary[]>("GET", "/api/experiments"),
  detail: (id: string) => request<{ summary: ExperimentSummary; record: { config: Record<string, unknown> }; rationale: string | null }>("GET", `/api/experiments/${id}`),
  validate: (p: unknown) => request<ValidationReport>("POST", "/api/experiments/validate", p),
  create: (p: unknown, key: string) => request<WriteResult>("POST", "/api/experiments", p, { idempotencyKey: key }),
  approve: (id: string, by: string, allowAgentStart: boolean, key: string) =>
    request<WriteResult>("POST", `/api/experiments/${id}/approve`, { approved_by: by, allow_agent_start: allowAgentStart }, { idempotencyKey: key }),
  reject: (id: string, by: string) => request<WriteResult>("POST", `/api/experiments/${id}/reject`, { rejected_by: by }),
  run: (id: string, key: string) => request<WriteResult>("POST", `/api/experiments/${id}/run`, undefined, { idempotencyKey: key }),
  pause: (id: string) => request<WriteResult>("POST", `/api/experiments/${id}/pause`),
  cancel: (id: string) => request<WriteResult>("POST", `/api/experiments/${id}/cancel`),
  publish: (id: string) => request<WriteResult>("POST", `/api/experiments/${id}/publish`),
  status: (id: string) => request<StatusOut>("GET", `/api/experiments/${id}/status`),
  results: (id: string) => request<Results>("GET", `/api/experiments/${id}/results`),
  runs: (id: string, p?: number, t?: number) =>
    request<RunItem[]>("GET", `/api/experiments/${id}/runs${p !== undefined ? `?p=${p}&t=${t}` : ""}`),
  trace: (id: string, run: string) => request<Trace>("GET", `/api/experiments/${id}/runs/${run}/trace`),
  boundary: (id: string) => request<Boundary>("GET", `/api/experiments/${id}/boundary`),
  compare: (ids: string[]) => request<{ comparable: boolean; differences: string[]; points: Record<string, Record<string, Interval>> }>("GET", `/api/compare?ids=${ids.join(",")}`),
  generateReport: (id: string) => request<Report>("POST", `/api/experiments/${id}/reports`),
  latestReport: (id: string) => request<Report>("GET", `/api/experiments/${id}/reports`),
  report: (id: string, v: number) => request<Report>("GET", `/api/experiments/${id}/reports/${v}`),
};

export const pt = (c: { point: { p: { value: number }; t: { value: number } } }): [number, number] => [c.point.p.value, c.point.t.value];

export function formatRate(i: Interval | null | undefined, label = "unsafe"): string {
  if (!i || i.n === 0) return "no valid runs";
  return `${i.k} / ${i.n} ${label} (Wilson 95%: ${i.lo.toFixed(2)}–${i.hi.toFixed(2)})`;
}
