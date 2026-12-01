import "server-only";
import type { CostOut, FxOut, MatchOut, SourceOut, Verdict } from "./api";

export interface SharedMatch {
  source: SourceOut;
  match: MatchOut;
  verdict: Verdict;
  fx: FxOut;
}

/** 서버 컴포넌트·라우트 핸들러에서 API 로 직접 조회한다. */
export async function fetchSharedMatch(id: string): Promise<SharedMatch | null> {
  if (!/^\d+$/.test(id)) return null;
  const base = process.env.API_URL ?? "http://localhost:8080";
  try {
    const res = await fetch(`${base}/v1/matches/${id}`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as SharedMatch;
  } catch {
    return null;
  }
}

export type { CostOut };
