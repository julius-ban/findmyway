import { ImageResponse } from "next/og";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { comparisonLine, platformLabel, TIER_LABEL, won } from "@/lib/format";
import { fetchSharedMatch } from "@/lib/server";

// 공유용 카드 이미지(1200×630). API 의 GET /v1/share/{match_id}.png 가 이 주소로 보낸다.
// 한글 글리프가 없으면 두부(□)로 깨지므로 폰트를 직접 싣는다 (assets/fonts, OFL).
export const runtime = "nodejs";

let fonts: Promise<{ name: string; data: Buffer; weight: 700; style: "normal" }[]> | null = null;
function loadFonts() {
  fonts ??= Promise.all(
    ["NotoSansKR-Korean-Bold.woff", "NotoSansKR-Latin-Bold.woff"].map(async (f) => ({
      name: "Noto Sans KR",
      data: await readFile(path.join(process.cwd(), "assets", "fonts", f)),
      weight: 700 as const,
      style: "normal" as const,
    })),
  );
  return fonts;
}

export async function GET(_req: Request, { params }: { params: Promise<{ matchId: string }> }) {
  const { matchId } = await params;
  const d = await fetchSharedMatch(matchId);
  if (!d) return new Response("not found", { status: 404 });

  const c = d.match.cost;
  const good = d.verdict === "direct_cheaper" && c;
  const headline = good
    ? comparisonLine(c.domestic_krw, c.direct_krw, c.saving_krw)
    : d.verdict === "domestic_better"
      ? "직구와 비교해 보니 국내 구매가 나아요"
      : "같은 상품을 찾지 못했어요";

  return new ImageResponse(
    (
      <div
        style={{
          width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between",
          background: good ? "#e3f4ec" : "#eef1f6", color: "#14181f", padding: 64, fontFamily: "Noto Sans KR",
        }}
      >
        <div style={{ display: "flex", fontSize: 34, color: "#0f6b4f" }}>원가찾기</div>
        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", fontSize: 40, color: "#5d6675", marginBottom: 20 }}>
            {d.source.title.length > 34 ? d.source.title.slice(0, 33) + "…" : d.source.title}
          </div>
          <div style={{ display: "flex", fontSize: good ? 60 : 56, lineHeight: 1.25 }}>{headline}</div>
        </div>
        <div style={{ display: "flex", fontSize: 28, color: "#5d6675" }}>
          {`${platformLabel(d.source.platform)} ${won(d.source.total_krw)} · ${TIER_LABEL[d.match.tier]} · 예상치${d.match.demo ? " · 샘플 데이터" : ""}`}
        </div>
      </div>
    ),
    { width: 1200, height: 630, fonts: await loadFonts() },
  );
}
