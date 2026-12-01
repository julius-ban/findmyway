import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { comparisonLine, platformLabel, TIER_LABEL, won } from "@/lib/format";
import { fetchSharedMatch } from "@/lib/server";

type Props = { params: Promise<{ matchId: string }> };

function summary(d: NonNullable<Awaited<ReturnType<typeof fetchSharedMatch>>>): string {
  const c = d.match.cost;
  if (d.verdict === "direct_cheaper" && c) return comparisonLine(c.domestic_krw, c.direct_krw, c.saving_krw);
  if (d.verdict === "domestic_better") return "직구와 비교해 봤더니 국내 구매가 더 나았어요";
  return "쿠팡·네이버 상품의 해외 판매가를 비교해 보세요";
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { matchId } = await params;
  const d = await fetchSharedMatch(matchId);
  if (!d) return { title: "공유된 결과", robots: { index: false } };
  const title = d.source.title;
  const description = summary(d);
  const image = `/share/${matchId}/card.png`;
  return {
    title,
    description,
    openGraph: { title, description, images: [{ url: image, width: 1200, height: 630 }], type: "website", locale: "ko_KR" },
    twitter: { card: "summary_large_image", title, description, images: [image] },
  };
}

export default async function SharePage({ params }: Props) {
  const { matchId } = await params;
  const d = await fetchSharedMatch(matchId);
  if (!d) notFound();
  const { source, match, verdict } = d;
  const c = match.cost;

  return (
    <>
      {match.demo && <p className="demo" role="note">샘플 데이터예요 — 실제 해외 상품이 아니라 화면 확인용이에요.</p>}
      <section className="card">
        <div className="src">
          <div className="thumb"><span>{platformLabel(source.platform)}</span></div>
          <div>
            <h2>{source.title}</h2>
            <div className="price">{won(source.total_krw)}</div>
            <div className="sub">{platformLabel(source.platform)} 판매가</div>
          </div>
        </div>
      </section>

      {verdict === "direct_cheaper" && c && (
        <section className="hero good">
          <p className="kicker"><span className={`tier ${match.tier}`}>{TIER_LABEL[match.tier]}</span></p>
          <p className="big">
            국내 {won(c.domestic_krw)} vs 직구 예상 {won(c.direct_krw)} <span className="saving">→ {won(c.saving_krw)} 저렴</span>
          </p>
        </section>
      )}
      {verdict === "domestic_better" && (
        <section className="hero neutral"><p className="big">국내 구매가 나아요</p></section>
      )}
      {verdict === "no_match" && (
        <section className="hero neutral"><p className="big">같은 상품을 찾지 못했어요</p></section>
      )}

      <a className="btn primary block" href="/">내 상품도 원가 찾기</a>
      <p className="fine">
        표시된 금액은 예상치예요(환율·배송비·세금은 실제와 다를 수 있어요). 해외 구매 링크는 제휴 링크로, 구매 시 수수료를 받을 수 있어요.
      </p>
    </>
  );
}
