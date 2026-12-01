// Go API 응답 타입 (api/internal/server/card.go 와 같아야 한다).

export type Tier = "high" | "medium" | "lookalike";
export type Verdict = "direct_cheaper" | "domestic_better" | "no_match";

export interface CostOut {
  domestic_krw: number;
  direct_krw: number;
  saving_krw: number;
  goods_krw: number;
  shipping_krw: number;
  duty_krw: number;
  vat_krw: number;
  fx_rate: number;
  ship_estimated: boolean;
  taxed: boolean;
  goods_usd: number;
  verdict: Exclude<Verdict, "no_match">;
}

export interface MatchOut {
  match_id: number;
  rank: number;
  platform: string;
  tier: Tier;
  score: number;
  title: string;
  image_url: string | null;
  price: number;
  currency: string;
  ship_days: number | null;
  show_cost: boolean;
  cost: CostOut | null;
  badges: string[];
  demo: boolean;
}

export interface SourceOut {
  id: number;
  platform: string;
  url: string | null;
  title: string;
  price_krw: number;
  shipping_krw: number;
  total_krw: number;
  category: string;
  image_url: string | null;
}

export interface FxOut {
  usd_krw: number;
  cny_krw: number;
  stale: boolean;
}

export interface Card {
  source: SourceOut;
  best: MatchOut | null;
  others: MatchOut[];
  verdict: Verdict;
  fx: FxOut;
}

export interface JobOut {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  input_type: "link" | "image";
  error?: string;
  error_code?: string;
  latency_ms?: number;
}

export interface JobResponse {
  job: JobOut;
  card?: Card;
}

export interface ApiErrorBody {
  error: { code: string; message: string };
}

export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number) {
    super(message);
  }
}

/** 브라우저에서는 /api (Next rewrite), 서버 컴포넌트에서는 API_URL 로 직접 호출한다. */
export function apiBase(): string {
  if (typeof window === "undefined") return process.env.API_URL ?? "http://localhost:8080";
  return "/api";
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${apiBase()}${path}`, { ...init, cache: "no-store" });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const e = (body as ApiErrorBody | null)?.error;
    throw new ApiError(e?.code ?? "unknown", e?.message ?? "잠시 후 다시 시도해 주세요.", res.status);
  }
  return body as T;
}

export function submitLink(urlOrText: string) {
  return apiFetch<{ job_id: string; status: string; cached?: boolean }>("/v1/search", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: urlOrText }),
  });
}

export function submitImage(file: File, hint: string) {
  const fd = new FormData();
  fd.set("image", file);
  if (hint.trim()) fd.set("hint", hint.trim());
  return apiFetch<{ job_id: string; status: string }>("/v1/search", { method: "POST", body: fd });
}

export function getJob(id: string) {
  return apiFetch<JobResponse>(`/v1/search/${id}`);
}

export function sendFeedback(matchId: number, isSame: boolean) {
  return apiFetch<{ ok: boolean }>(`/v1/matches/${matchId}/feedback`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ is_same: isSame }),
  });
}
