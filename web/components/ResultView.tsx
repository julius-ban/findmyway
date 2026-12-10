"use client";

import { useEffect, useState } from "react";
import { ApiError, getJob, type JobResponse } from "@/lib/api";
import { ManualForm } from "./ManualForm";
import { ResultCard } from "./ResultCard";

const POLL_MS = 1000;
const TIMEOUT_MS = 90_000;

export function ResultView({ jobId }: { jobId: string }) {
  const [res, setRes] = useState<JobResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [timedOut, setTimedOut] = useState(false);

  useEffect(() => {
    let stop = false;
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout>;

    async function tick() {
      try {
        const r = await getJob(jobId);
        if (stop) return;
        setRes(r);
        if (r.job.status === "done" || r.job.status === "failed") return;
        if (Date.now() - started > TIMEOUT_MS) return setTimedOut(true);
      } catch (e) {
        if (stop) return;
        if (e instanceof ApiError && e.status === 404) return setError("없는 검색이에요. 처음부터 다시 시도해 주세요.");
        // 일시적인 네트워크 오류는 계속 재시도한다.
      }
      timer = setTimeout(tick, POLL_MS);
    }
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [jobId]);

  if (error) return <Failure message={error} />;
  if (timedOut) return <Failure message="시간이 오래 걸리고 있어요. 잠시 후 다시 시도해 주세요." />;
  if (!res || res.job.status === "queued" || res.job.status === "running") {
    return (
      <div className="center" role="status" aria-live="polite">
        <div className="spin" />
        같은 상품을 찾는 중이에요… 보통 10초 안에 끝나요.
      </div>
    );
  }
  if (res.job.status === "failed") {
    if (res.job.error_code && NEEDS_DETAILS.has(res.job.error_code)) {
      return <ManualForm job={res.job} message={res.job.error ?? ""} />;
    }
    return <Failure message={res.job.error ?? "검색에 실패했어요."} code={res.job.error_code} />;
  }
  if (!res.card) return <Failure message="결과를 불러오지 못했어요." />;
  return <ResultCard card={res.card} jobCode={res.job.error_code} />;
}

// 자동으로 못 읽은 경우: 막다른 길 대신 상품명·가격만 보충하는 폼을 보여준다.
const NEEDS_DETAILS = new Set(["price_needed", "text_unreadable", "price_unreadable"]);

function Failure({ message }: { message: string; code?: string }) {
  return (
    <div className="card stack">
      <p className="err" role="alert">{message}</p>
      <a className="btn primary block" href="/">다시 해보기</a>
    </div>
  );
}
