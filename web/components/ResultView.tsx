"use client";

import { useEffect, useState } from "react";
import { ApiError, getJob, type JobResponse } from "@/lib/api";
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
    return <Failure message={res.job.error ?? "검색에 실패했어요."} code={res.job.error_code} />;
  }
  if (!res.card) return <Failure message="결과를 불러오지 못했어요." />;
  return <ResultCard card={res.card} jobCode={res.job.error_code} />;
}

const NEEDS_SCREENSHOT = new Set(["input_parse_failed", "text_unreadable", "price_unreadable"]);

function Failure({ message, code }: { message: string; code?: string }) {
  return (
    <div className="card stack">
      <p className="err" role="alert">{message}</p>
      {code && NEEDS_SCREENSHOT.has(code) && (
        <p className="hint">상품 화면을 캡처한 뒤 &lsquo;스크린샷 올리기&rsquo;에서 상품명과 가격을 함께 적어 주세요.</p>
      )}
      <a className="btn primary block" href="/">다시 해보기</a>
    </div>
  );
}
