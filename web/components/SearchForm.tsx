"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { ApiError, submitImage, submitLink } from "@/lib/api";

type Mode = "link" | "image";

export function SearchForm() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("link");
  const [link, setLink] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [hint, setHint] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const linkId = useId();
  const hintId = useId();

  useEffect(() => {
    if (!file) return setPreview(null);
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r = mode === "link" ? await submitLink(link) : await submitImage(file!, hint);
      router.push(`/s/${r.job_id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "잠시 후 다시 시도해 주세요.");
      setBusy(false);
    }
  }

  const canSubmit = mode === "link" ? link.trim().length > 0 : !!file;

  return (
    <form className="card" onSubmit={onSubmit}>
      <div className="tabs" role="tablist" aria-label="입력 방식">
        <button type="button" role="tab" className="tab" aria-selected={mode === "link"} onClick={() => setMode("link")}>
          링크 붙여넣기
        </button>
        <button type="button" role="tab" className="tab" aria-selected={mode === "image"} onClick={() => setMode("image")}>
          스크린샷 올리기
        </button>
      </div>

      {mode === "link" ? (
        <div>
          <label className="field" htmlFor={linkId}>쿠팡·네이버 상품 주소</label>
          <textarea
            id={linkId}
            className="textarea"
            rows={3}
            placeholder="https://www.coupang.com/vp/products/..."
            value={link}
            onChange={(e) => setLink(e.target.value)}
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
          />
          <p className="hint">앱의 공유하기로 받은 문구를 통째로 붙여넣어도 돼요. 링크가 안 열리면 스크린샷으로 시도해 주세요.</p>
        </div>
      ) : (
        <div className="stack">
          <label className="drop">
            {preview ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={preview} alt="올린 스크린샷 미리보기" />
            ) : (
              <>
                <strong>상품 화면 캡처 선택</strong>
                <span>JPG·PNG·WEBP, 8MB 이하</span>
              </>
            )}
            <input
              className="vh"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <div>
            <label className="field" htmlFor={hintId}>상품명과 가격 (선택)</label>
            <input
              id={hintId}
              className="input"
              placeholder="예: 접이식 수납박스 대형 30L 32,900원"
              value={hint}
              onChange={(e) => setHint(e.target.value)}
              maxLength={200}
            />
            <p className="hint">화면에서 글자를 읽지 못할 때를 대비해 적어 주시면 정확도가 올라가요.</p>
          </div>
        </div>
      )}

      {error && <p className="err" role="alert" style={{ marginTop: 12 }}>{error}</p>}
      <button className="btn primary block" style={{ marginTop: 14 }} disabled={!canSubmit || busy}>
        {busy ? "보내는 중…" : "원가 찾기"}
      </button>
    </form>
  );
}
