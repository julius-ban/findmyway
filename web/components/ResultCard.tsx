"use client";

import { useState } from "react";
import type { Card, MatchOut } from "@/lib/api";
import { sendFeedback } from "@/lib/api";
import { SafeThumb } from "./SafeThumb";
import { badgeText, comparisonLine, foreignPrice, platformLabel, platformShort, TIER_LABEL, won } from "@/lib/format";

type FB = "yes" | "no";

/**
 * 결과 카드 (설계서 "결과 카드 구성"):
 * 1 원본 상품 → 2 최적 후보 → 3 총비용 한 줄 → 4 감수할 점 → 5 다른 후보(접힘) → 6 행동 버튼
 */
export function ResultCard({ card, jobCode }: { card: Card; jobCode?: string }) {
  const all = [...(card.best ? [card.best] : []), ...card.others];
  const [selectedId, setSelectedId] = useState<number | null>(card.best?.match_id ?? null);
  const [fb, setFb] = useState<Record<number, FB>>({});
  const [fbError, setFbError] = useState<string | null>(null);
  const sel = all.find((m) => m.match_id === selectedId) ?? null;

  async function vote(m: MatchOut, isSame: boolean) {
    setFbError(null);
    try {
      await sendFeedback(m.match_id, isSame);
      setFb((s) => ({ ...s, [m.match_id]: isSame ? "yes" : "no" }));
      if (isSame) setSelectedId(m.match_id); // "이게 같은 제품"을 고르면 그 후보로 비교를 다시 보여준다
    } catch {
      setFbError("의견을 보내지 못했어요. 잠시 후 다시 눌러 주세요.");
    }
  }

  async function share(m: MatchOut) {
    const url = `${location.origin}/share/${m.match_id}`;
    const text = m.cost && m.show_cost ? comparisonLine(m.cost.domestic_krw, m.cost.direct_krw, m.cost.saving_krw) : "원가 찾기 결과";
    try {
      if (navigator.share) await navigator.share({ title: "원가 찾기", text, url });
      else {
        await navigator.clipboard.writeText(url);
        alert("링크를 복사했어요.");
      }
    } catch {
      /* 사용자가 공유를 취소한 경우 */
    }
  }

  const verdict = !sel || !sel.show_cost || !sel.cost ? "no_match" : sel.cost.verdict;

  return (
    <div>
      {all.some((m) => m.demo) && (
        <p className="demo" role="note">샘플 데이터예요 — 실제 해외 상품이 아니라 화면 확인용이에요.</p>
      )}

      {/* 1. 원본 상품 */}
      <section className="card" aria-label="원본 상품">
        <div className="src">
          <SafeThumb src={card.source.image_url} label={platformShort(card.source.platform)} />
          <div>
            <h2>{card.source.title}</h2>
            <div className="price">{won(card.source.total_krw)}</div>
            <div className="sub">
              {platformLabel(card.source.platform)} 판매가{card.source.shipping_krw > 0 ? " + 배송비" : " (배송비 포함)"}
            </div>
          </div>
        </div>
      </section>

      {!sel && <NoCandidates code={jobCode} />}

      {sel && (
        <>
          {/* 3. 총비용 한 줄 */}
          {verdict === "direct_cheaper" && sel.cost && (
            <section className="hero good" aria-label="총비용 비교">
              <p className="kicker"><span className={`tier ${sel.tier}`}>{TIER_LABEL[sel.tier]}</span></p>
              <p className="big">
                국내 {won(sel.cost.domestic_krw)} vs 직구 예상 {won(sel.cost.direct_krw)}{" "}
                <span className="saving">→ {won(sel.cost.saving_krw)} 저렴</span>
              </p>
              {sel.tier === "medium" && <p className="small">비슷한 제품이에요. 규격·옵션이 같은지 꼭 확인해 주세요.</p>}
            </section>
          )}
          {verdict === "domestic_better" && sel.cost && (
            <section className="hero neutral" aria-label="총비용 비교">
              <p className="kicker"><span className={`tier ${sel.tier}`}>{TIER_LABEL[sel.tier]}</span></p>
              <p className="big">국내 구매가 나아요</p>
              <p className="small">
                {sel.cost.saving_krw < 0
                  ? `직구 예상 ${won(sel.cost.direct_krw)}로, 국내(${won(sel.cost.domestic_krw)})보다 ${won(-sel.cost.saving_krw)} 더 들어요.`
                  : `직구 예상 ${won(sel.cost.direct_krw)}로 차이가 ${won(sel.cost.saving_krw)}뿐이라, 배송 기간과 반품 부담을 생각하면 국내가 나아요.`}
              </p>
            </section>
          )}
          {verdict === "no_match" && (
            <section className="hero neutral" aria-label="비슷한 상품">
              <p className="big">같은 상품을 찾지 못했어요</p>
              <p className="small">아래는 비슷한 상품이에요. 같은 제품이 아닐 수 있어 총비용 비교는 보여드리지 않아요.</p>
            </section>
          )}

          {/* 2. 최적(선택된) 후보 + 4. 감수할 점 */}
          <section className="card" aria-label="해외 후보">
            <div className="cand">
              <Thumb m={sel} />
              <div>
                <span className={`tier ${sel.tier}`}>{TIER_LABEL[sel.tier]}</span>
                <h3>{sel.title}</h3>
                <div className="meta">
                  {platformLabel(sel.platform)} · {foreignPrice(sel)}
                  {sel.ship_days ? ` · 배송 약 ${sel.ship_days}일` : ""}
                </div>
              </div>
            </div>

            {sel.show_cost && sel.cost && (
              <details style={{ marginTop: 10 }}>
                <summary>총비용 자세히 보기</summary>
                <table className="breakdown">
                  <tbody>
                    <tr><td>상품가</td><td>{won(sel.cost.goods_krw)}</td></tr>
                    <tr><td>배송비{sel.cost.ship_estimated ? " (추정)" : ""}</td><td>{won(sel.cost.shipping_krw)}</td></tr>
                    {sel.cost.taxed && <tr><td>관세</td><td>{won(sel.cost.duty_krw)}</td></tr>}
                    {sel.cost.taxed && <tr><td>부가세</td><td>{won(sel.cost.vat_krw)}</td></tr>}
                    <tr className="sum"><td>직구 예상 총비용</td><td>{won(sel.cost.direct_krw)}</td></tr>
                  </tbody>
                </table>
                <p className="fine">
                  1{sel.currency === "CNY" ? "위안" : sel.currency === "USD" ? "달러" : sel.currency} ≈ {Math.round(sel.cost.fx_rate).toLocaleString("ko-KR")}원 기준
                  {card.fx.stale ? " · 환율을 불러오지 못해 대략 값으로 계산했어요" : ""}.
                  {sel.cost.ship_estimated ? " 국제 배송비가 없어 카테고리별 기본값으로 추정했어요." : ""}
                </p>
              </details>
            )}

            {sel.show_cost && sel.badges.length > 0 && (
              <div className="chips" aria-label="감수할 점">
                {sel.badges.map((b) => {
                  const t = badgeText(b, sel);
                  return <span key={b} className={`chip ${t.tone}`}>{t.label}</span>;
                })}
              </div>
            )}

            <Feedback m={sel} state={fb[sel.match_id]} onVote={vote} />
            {fbError && <p className="err" role="alert" style={{ marginTop: 8 }}>{fbError}</p>}
          </section>

          {/* 6. 행동 버튼 */}
          <section className="stack" aria-label="행동">
            {verdict === "domestic_better" ? (
              <>
                {card.source.url && (
                  <a className="btn primary block" href={`/api/v1/r/${sel.match_id}?to=domestic`} target="_blank" rel="sponsored noopener noreferrer">
                    {platformLabel(card.source.platform)}에서 보기
                  </a>
                )}
                <a className="btn block" href={`/api/v1/r/${sel.match_id}`} target="_blank" rel="sponsored noopener noreferrer">
                  그래도 {platformLabel(sel.platform)}에서 보기
                </a>
              </>
            ) : (
              <a className="btn primary block" href={`/api/v1/r/${sel.match_id}`} target="_blank" rel="sponsored noopener noreferrer">
                {sel.platform === "aliexpress" ? "알리에서 보기" : `${platformLabel(sel.platform)}에서 보기`}
              </a>
            )}
            {sel.show_cost && (
              <button type="button" className="btn block" onClick={() => share(sel)}>결과 공유하기</button>
            )}
            <p className="fine">제휴 링크예요. 구매하시면 수수료를 받을 수 있어요(가격은 그대로).</p>
          </section>

          {/* 5. 다른 후보 */}
          {all.length > 1 && (
            <section className="card" style={{ marginTop: 12 }} aria-label="다른 후보">
              <details>
                <summary>다른 후보 {all.length - 1}개 — 이게 같은 제품인가요?</summary>
                {all.filter((m) => m.match_id !== sel.match_id).map((m) => (
                  <div className="other" key={m.match_id}>
                    <div className="cand">
                      <Thumb m={m} />
                      <div>
                        <span className={`tier ${m.tier}`}>{TIER_LABEL[m.tier]}</span>
                        <h3>{m.title}</h3>
                        <div className="meta">
                          {platformLabel(m.platform)} · {foreignPrice(m)}
                          {m.show_cost && m.cost ? ` · 직구 예상 ${won(m.cost.direct_krw)}` : ""}
                        </div>
                      </div>
                    </div>
                    <div className="row" style={{ marginTop: 8 }}>
                      <button type="button" className="btn" onClick={() => vote(m, true)}>이게 같은 제품이에요</button>
                      <button type="button" className="btn" onClick={() => vote(m, false)} disabled={fb[m.match_id] === "no"}>
                        {fb[m.match_id] === "no" ? "알려줘서 고마워요" : "아니에요"}
                      </button>
                    </div>
                  </div>
                ))}
              </details>
            </section>
          )}
        </>
      )}

      <p className="fine">
        표시된 금액은 예상치예요. 환율·배송비·세금은 실제와 다를 수 있으니 구매 전 최종 확인은 직접 해 주세요.
      </p>
    </div>
  );
}

function Thumb({ m }: { m: MatchOut }) {
  return <SafeThumb src={m.image_url} label={platformShort(m.platform)} />;
}

function Feedback({ m, state, onVote }: { m: MatchOut; state?: FB; onVote: (m: MatchOut, same: boolean) => void }) {
  if (state) return <p className="fine">{state === "yes" ? "확인해 줘서 고마워요." : "알려줘서 고마워요. 더 정확해지도록 쓸게요."}</p>;
  return (
    <div style={{ marginTop: 12 }}>
      <p className="fine" style={{ margin: "0 0 6px" }}>이 후보가 같은 제품이 맞나요?</p>
      <div className="row">
        <button type="button" className="btn" onClick={() => onVote(m, true)}>맞아요</button>
        <button type="button" className="btn" onClick={() => onVote(m, false)}>아니에요</button>
      </div>
    </div>
  );
}

function NoCandidates({ code }: { code?: string }) {
  return (
    <section className="hero neutral">
      {code === "brand_excluded" ? (
        <>
          <p className="big">브랜드 상품은 비교하지 않아요</p>
          <p className="small">같은 이름을 단 가품·모조품으로 이어지지 않도록 브랜드 상품은 해외 상품과 비교하지 않아요.</p>
        </>
      ) : (
        <>
          <p className="big">해외에서 비슷한 상품을 찾지 못했어요</p>
          <p className="small">상품명을 직접 적어 스크린샷으로 다시 시도해 보세요.</p>
        </>
      )}
      <p style={{ margin: "12px 0 0" }}><a className="btn block" href="/">다른 상품 찾기</a></p>
    </section>
  );
}
