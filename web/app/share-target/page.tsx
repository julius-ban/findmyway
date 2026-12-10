import { ShareTarget } from "@/components/ShareTarget";

// manifest.webmanifest 의 share_target 이 GET 으로 title·text·url 을 넘긴다.
// 쿠팡 앱은 "[쿠팡] 상품명 https://link.coupang.com/..." 를 text 로 보내므로 셋을 이어붙여 API 가 URL 을 뽑게 한다.
export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const pick = (k: string) => (Array.isArray(sp[k]) ? sp[k]![0] : sp[k]) ?? "";
  // 안드로이드는 title 과 text 에 같은 문구를 중복해 담기도 한다 — 중복·부분 포함은 걷어내야 상품명이 두 번 나오지 않는다.
  const parts = [pick("text"), pick("title"), pick("url")].filter(Boolean);
  const shared = parts.filter((p, i) => !parts.some((q, j) => j !== i && (q.includes(p) && (q.length > p.length || j < i)))).join(" ");
  return <ShareTarget shared={shared} />;
}
