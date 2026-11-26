export type Mode = "computer" | "gaming" | "other" | "away" | "unknown";

export const MODES: Mode[] = ["computer", "gaming", "other", "away", "unknown"];
export const MODE_LABEL: Record<Mode, string> = {
  computer: "Computer",
  gaming: "Gaming",
  other: "Other",
  away: "Away",
  unknown: "Unknown",
};

export interface Segment {
  session_id: number;
  mode: Mode;
  coding: boolean;
  start: number; // epoch seconds
  end: number;
  gap: boolean; // away inferred from a hole in the observations (lid closed, asleep)
}

export type Totals = Record<Mode | "coding" | "tracked" | "at_desk", number>; // seconds

export interface Day {
  date: string;
  start: number;
  end: number;
  sessions: { id: number; start: number; end: number; crashed: boolean }[];
  segments: Segment[];
  totals: Totals;
  stats: {
    observations: number;
    failed: number;
    median_latency_ms: number | null;
    input_tokens: number;
    cost_usd: number;
    triggers: Record<string, number>;
  };
}

export interface DaySummary {
  date: string;
  totals: Totals;
}

export interface Meta {
  db: string;
  synthetic: boolean;
  params: Record<string, number>;
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, { signal });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json();
}

export const fetchMeta = (signal?: AbortSignal) => get<Meta>("/api/meta", signal);
// `query` carries engine threshold overrides from the tuning panel, e.g. "&tau_s=45".
export const fetchDay = (date: string, query: string, signal?: AbortSignal) =>
  get<Day>(`/api/day?date=${date}${query}`, signal);
export const fetchDays = (until: string, n: number, query: string, signal?: AbortSignal) =>
  get<DaySummary[]>(`/api/days?until=${until}&n=${n}${query}`, signal);

export const LABEL_MODES = ["computer", "gaming", "other", "away", "skip"] as const;
export type LabelMode = (typeof LABEL_MODES)[number];
export type Strategy = "random" | "balanced";

export interface LabelItem {
  id: number;
  t: number;
}
export interface LabelNext {
  item: LabelItem | null;
  remaining: number;
  sampled: Strategy;
}
export interface LabelSummary {
  counts: Partial<Record<LabelMode, number>>;
  labeled: number;
  remaining: number;
  target: number;
}

export const fetchLabelNext = (strategy: Strategy) => get<LabelNext>(`/api/label/next?strategy=${strategy}`);
export const fetchLabelSummary = () => get<LabelSummary>("/api/label/summary");

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json();
}

export const saveLabel = (observation_id: number, mode: LabelMode, sampled: Strategy) =>
  send<{ ok: true }>("POST", "/api/label", { observation_id, mode, sampled });
export const undoLabel = (observation_id: number) => send<{ item: LabelItem }>("DELETE", `/api/label/${observation_id}`);

export interface ModeScore {
  support: number;
  predicted: number;
  recall: number | null;
  precision: number | null;
}
export interface Scored {
  accuracy: number | null;
  interval: [number, number] | null;
  // Each frame counted by the seconds it stands for, so bursts of frames around movement don't dominate.
  weighted_accuracy: number | null;
  weighted_interval: [number, number] | null;
  confusion: Record<string, Record<string, number>>;
  per_mode: Record<string, ModeScore>;
}
export interface Reliability {
  n: number;
  ece: number | null;
  bins: { lo: number; hi: number; n: number; mean_p: number; rate: number }[];
}
export interface Accuracy {
  n: number;
  fused: Scored; // the final mode, after smoothing
  camera: Scored; // the camera's activity answer alone
  verdict: Scored; // what each frame says on its own, before smoothing
  misses: { lag: number; evidence: number; rescued: number };
  setups: { setup: string | null; labels: number }[]; // camera setups that have labels, oldest first
  reaction: { switches: number; median_s: number | null; p90_s: number | null };
  calibration: { activity: Reliability; person_present: Reliability };
}

export const fetchAccuracy = (query: string, randomOnly: boolean, setup: string | null, signal?: AbortSignal) =>
  get<Accuracy>(
    `/api/accuracy?${randomOnly ? "sampled=random" : ""}${setup != null ? `&setup=${encodeURIComponent(setup)}` : ""}${query}`,
    signal,
  );

export interface FocusSession {
  id: number;
  start: number;
  end: number | null; // null while running, or after a crash
  planned_s: number | null; // null: until stopped
  end_reason: string | null;
  nudges: { t: number; kind: "other" | "away" }[];
  totals: Totals & { length: number; unwatched: number };
}

export const fetchFocus = (date: string, query: string, signal?: AbortSignal) =>
  get<FocusSession[]>(`/api/focus?date=${date}${query}`, signal);

export interface Stats {
  days: {
    date: string;
    observations: number;
    failed: number;
    input_tokens: number;
    cost_usd: number;
    running_s: number;
    per_hour: number | null;
  }[];
  observations: number;
  failed: number;
  latency_ms: { p50: number | null; p90: number | null; p99: number | null };
  tokens_per_call: number | null;
  cost_usd: number;
  triggers: Record<string, number>;
  errors: Record<string, number>;
}

export const fetchStats = (n: number, signal?: AbortSignal) => get<Stats>(`/api/stats?n=${n}`, signal);


export interface LiveObservation {
  id: number;
  t: number;
  trigger: string;
  change_score: number | null;
  ok: boolean;
  error: string | null;
  latency_ms: number | null;
  app: string | null;
  domain: string | null;
  idle_s: number;
  nouls: { person_present: number; tablet_gaming: number; controllers_out: number; camera_ok: number } | null;
  activity: Record<"computer" | "gaming" | "other" | "nobody", number> | null;
  has_thumb: boolean;
  mode: Mode | null;
  coding: boolean;
  rule: string;
}
export interface Live {
  session: { id: number; start: number; end: number | null; end_reason: string | null; observations: number } | null;
  observations: LiveObservation[];
  now: number;
}

export const fetchLive = (query: string, signal?: AbortSignal) => get<Live>(`/api/live?n=40${query}`, signal);
