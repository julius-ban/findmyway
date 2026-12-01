import type { MatchOut, Tier } from "./api";

export const won = (n: number) => `${Math.round(n).toLocaleString("ko-KR")}원`;

export function foreignPrice(m: Pick<MatchOut, "price" | "currency">): string {
  const sym = m.currency === "CNY" ? "¥" : m.currency === "USD" ? "US$" : `${m.currency} `;
  return `${sym}${m.price.toLocaleString("ko-KR", { maximumFractionDigits: 2 })}`;
}

export const PLATFORM_LABEL: Record<string, string> = {
  aliexpress: "알리익스프레스",
  "1688": "1688",
  taobao: "타오바오",
  coupang: "쿠팡",
  naver: "네이버",
  screenshot: "스크린샷",
};

/** 72px 썸네일 안에 들어가는 짧은 이름 */
export const platformShort = (p: string) => ({ aliexpress: "알리", taobao: "타오바오" } as Record<string, string>)[p] ?? platformLabel(p);

export const platformLabel = (p: string) => PLATFORM_LABEL[p] ?? p;

export const TIER_LABEL: Record<Tier, string> = {
  high: "같은 제품일 가능성 높음",
  medium: "비슷한 제품",
  lookalike: "유사품",
};

/** 결과 카드의 한 줄 비교: "국내 32,900원 vs 직구 예상 14,200원 → 18,700원 저렴" */
export function comparisonLine(domestic: number, direct: number, saving: number): string {
  return `국내 ${won(domestic)} vs 직구 예상 ${won(direct)} → ${won(saving)} 저렴`;
}

/** 감수할 점 배지 문구. 코드는 api/internal/cost/cost.go 의 Badge* 와 같다. */
export function badgeText(code: string, m: Pick<MatchOut, "ship_days">): { label: string; tone: "warn" | "info" } {
  switch (code) {
    case "duty_near":
      return { label: "관세 한도 근접 ($130~150)", tone: "warn" };
    case "duty_applied":
      return { label: "$150 초과 — 관세·부가세 포함해 계산", tone: "warn" };
    case "combined_tax":
      return { label: "같은 판매자에게 같은 날 여러 개 사면 합산과세될 수 있어요", tone: "info" };
    case "kc_check":
      return { label: "안전인증(KC) 확인 필요", tone: "warn" };
    case "return_costly":
      return { label: "반품 배송비가 상품가보다 클 수 있어요", tone: "warn" };
    case "slow_shipping":
      return { label: `배송 ${m.ship_days ?? 14}일 이상`, tone: "warn" };
    default:
      return { label: code, tone: "info" };
  }
}

export const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";
