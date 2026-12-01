import { ShareTarget } from "@/components/ShareTarget";

// manifest.webmanifest 의 share_target 이 GET 으로 title·text·url 을 넘긴다.
// 쿠팡 앱은 "[쿠팡] 상품명 https://link.coupang.com/..." 를 text 로 보내므로 셋을 이어붙여 API 가 URL 을 뽑게 한다.
export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const pick = (k: string) => (Array.isArray(sp[k]) ? sp[k]![0] : sp[k]) ?? "";
  const shared = [pick("url"), pick("text"), pick("title")].filter(Boolean).join(" ");
  return <ShareTarget shared={shared} />;
}
