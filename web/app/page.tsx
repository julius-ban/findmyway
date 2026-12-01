import { SearchForm } from "@/components/SearchForm";

export default function Home() {
  return (
    <>
      <h1>이 상품, 직구하면<br />실제로 얼마일까?</h1>
      <p className="lead">쿠팡·네이버 링크나 스크린샷을 넣으면 같은 상품을 찾아 배송비·관세까지 합친 총비용을 비교해 드려요.</p>
      <SearchForm />
      <p className="fine">
        모든 금액은 예상치예요. 국내 구매가 더 나은 경우에는 그대로 알려드려요.
        해외 구매 링크는 제휴 링크라 구매 시 수수료를 받을 수 있어요.
      </p>
    </>
  );
}
