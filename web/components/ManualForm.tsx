"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { ApiError, retryImage, submitManual, type JobOut } from "@/lib/api";

const digits = (s: string) => s.replace(/[^\d]/g, "");
const withCommas = (s: string) => (s ? Number(s).toLocaleString("ko-KR") : "");

/**
 * 자동으로 읽지 못했을 때 보여주는 폼. 막다른 길 대신 "가격만 알려 주세요".
 * - 링크: 공유 문구에서 뽑은 상품명이 미리 채워져 있어 가격 한 칸만 쓰면 된다.
 * - 스크린샷: 이미 올린 이미지를 재사용하므로 다시 올릴 필요가 없다.
 */
export function ManualForm({ job, message }: { job: JobOut; message: string }) {
  const router = useRouter();
  const [title, setTitle] = useState(job.hint ?? "");
  const [price, setPrice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const titleId = useId();
  const priceId = useId();
  const hasTitle = title.trim().length >= 2;
  const ready = hasTitle && Number(price) >= 100;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r =
        job.input_type === "image"
          ? await retryImage(job.id, title.trim(), Number(price))
          : await submitManual(job.url ?? "", title.trim(), Number(price));
      router.push(`/s/${r.job_id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "잠시 후 다시 시도해 주세요.");
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={onSubmit}>
      <div>
        <strong>{hasTitle && job.hint ? "가격만 알려 주세요" : "상품명과 가격을 알려 주세요"}</strong>
        <p className="hint" style={{ marginTop: 4 }}>{message}</p>
      </div>

      <div>
        <label className="field" htmlFor={titleId}>상품명</label>
        <input
          id={titleId}
          className="input"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          maxLength={120}
          autoFocus={!hasTitle}
        />
      </div>

      <div>
        <label className="field" htmlFor={priceId}>쇼핑몰에 표시된 가격(원)</label>
        <input
          id={priceId}
          className="input"
          inputMode="numeric"
          placeholder="예: 32,900"
          value={withCommas(price)}
          onChange={(e) => setPrice(digits(e.target.value).slice(0, 8))}
          autoFocus={hasTitle}
          autoComplete="off"
        />
      </div>

      {error && <p className="err" role="alert">{error}</p>}
      <button className="btn primary block" disabled={!ready || busy}>{busy ? "찾는 중…" : "원가 찾기"}</button>
      <a className="btn block" href="/">처음으로</a>
    </form>
  );
}
