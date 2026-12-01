"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ApiError, submitLink } from "@/lib/api";

/** 모바일 공유 시트로 들어온 텍스트·URL 을 바로 검색에 넘긴다. */
export function ShareTarget({ shared }: { shared: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // StrictMode 이중 실행 방지
    started.current = true;
    if (!shared.trim()) {
      router.replace("/");
      return;
    }
    submitLink(shared)
      .then((r) => router.replace(`/s/${r.job_id}`))
      .catch((e) => setError(e instanceof ApiError ? e.message : "잠시 후 다시 시도해 주세요."));
  }, [shared, router]);

  if (error) {
    return (
      <div className="card stack">
        <p className="err" role="alert">{error}</p>
        <a className="btn primary block" href="/">직접 입력하기</a>
      </div>
    );
  }
  return (
    <div className="center" role="status">
      <div className="spin" />
      공유한 상품을 확인하는 중…
    </div>
  );
}
