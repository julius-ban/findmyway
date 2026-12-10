# 원가 찾기 (findmyway)

쿠팡·네이버 상품 링크나 스크린샷을 넣으면 알리익스프레스·1688 등에서 같은 상품을 찾아, 배송비·관세까지 포함한 **총비용 비교 카드**를 보여주는 모바일 중심 서비스. 「원가 찾기 서비스 MVP 설계서」를 구현한 것이다.

```
web (Next.js)  ──/api/*──▶  api (Go) ──▶ Redis 큐 ──▶ worker (Python)
   PWA·공유 시트                │                        입력 정규화 → 후보 수집 → 재랭킹 → 판정
   결과 카드·공유 페이지        └──────── PostgreSQL ◀────┘
```

| 디렉터리 | 내용 |
|---|---|
| `api/` | REST API. 큐에 넣고 저장된 결과만 읽는다. 총비용은 **조회 시점에** 다시 계산(`internal/cost`) |
| `worker/` | 매칭 파이프라인. pHash 캐시, 브랜드·지원 제외 필터, `S = w1·img + w2·text + w3·spec − w4·penalty` |
| `web/` | 입력 화면, 결과 카드, 공유 페이지·카드 이미지, PWA 공유 시트 연동 |
| `db/schema.sql` | 설계서의 엔티티(source_product, candidate, match, cost_quote, feedback, search_job) + click_log |

## 실행

```bash
cp .env.example .env
docker compose up --build        # http://localhost:3000
```

기본은 `PROVIDERS=mock` — **샘플 데이터**로 전체 흐름을 돌려 볼 수 있고, 화면에 "샘플 데이터" 띠가 붙는다. 실제 검색은 `.env` 에 `ALIEXPRESS_*` 를 채우고 `PROVIDERS=aliexpress`.

로컬 개발: Postgres·Redis 를 띄운 뒤 `cd api && go run .`, `cd worker && python -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m findmyway.main`, `cd web && npm i && npm run dev`.

## 테스트

```bash
cd api && go test ./...                       # 총비용(면세 한도 경계 포함)·URL 정규화
cd worker && .venv/bin/python -m pytest       # pHash·규격·재랭킹·파싱
./scripts/e2e.sh                              # API+워커+Postgres+Redis 전체 흐름 (쿠팡 페이지만 가짜)
```

## 설계서와 다르게 했거나 아직 안 된 것

- **후보 소스**: AliExpress 제휴 API만 코드가 있다 — 기본은 키워드 검색이고, 공식 이미지 검색(`aliexpress.affiliate.image.search`)은 권한이 열린 뒤 `ALIEXPRESS_IMAGE_SEARCH=on`으로 켠다(켜면 이미지 우선, 실패·무결과면 키워드로 폴백). Advanced API 승인과 별개로 이 구 API는 지원 티켓으로 권한을 요청해야 한다. 요청·응답 형식은 공개 문서 기준이라 **실제 키로 검증하지 못했다**(키 발급 후 업로드 방식·호출 한도 확인). **1688은 공식 오픈 플랫폼이 중국 사업자 전용이라 넣지 않았다.** 필요해지면 서드파티 이미지 검색 API(EveryInfra·Apify 등)를 `Provider`로 붙인다. Google Lens 계열은 링크만 주고 가격·제휴 링크가 없어 쓰지 않기로 했다.
- **쿠팡·네이버 페이지 수집**: JSON-LD/OG 메타를 읽는 범용 파서다. 실제 페이지에서 확인하지 못했고, 서버 IP 로 요청하면 차단될 수 있다고 전제했다. 차단 우회(IP 로테이션 등)는 하지 않는다.
- **입력 실패 시 사용자 부담 최소화**: 링크를 못 읽으면 막다른 길 대신 "가격만 알려 주세요" 폼을 보여준다. 상품명은 공유 문구("[쿠팡] 상품명 URL")에서 미리 채우고, 같은 페이지를 다시 요청하지 않는다. 스크린샷에서 글자를 못 읽은 경우에도 이미 올린 이미지를 재사용한다(`from_job`). 이렇게 이미지 없이 들어온 입력은 상품명·규격 근거만으로 판정하며 최고 등급(high)은 주지 않는다.
- **스크린샷 OCR**: Tesseract(한글)를 기본 사용한다(Docker 이미지에 포함). 합성한 한글 화면으로만 확인했고(상품명·가격 추출 OK, 가격 없는 화면은 `price_unreadable`), 실제 앱 캡처의 인식률은 검증하지 못했다. 객체 검출 기반 크롭은 미구현(테두리 제거만).
- **이미지 임베딩**: 기본은 pHash(가볍지만 판매자마다 사진이 다르면 약함). `EMBEDDER=clip` 은 코드만 있고 실행 검증하지 못했다. 점수 가중치·구간(`W_*`, `TIER_*`)은 수동 초기값.
- **관세율·기본 배송비 표**(`api/internal/cost/rates.go`)는 자리표시자다. 출시 전 관세청 "해외직구 예상세액 조회"와 표본 비교해야 한다.
- **모바일 공유 시트**: 네이티브 앱 대신 PWA Web Share Target(Android 크롬에서 설치 후 공유 시트에 노출)로 구현. iOS 는 지원되지 않는다(설계서의 "iOS 공유 확장은 다음").
- **공유 카드 이미지**는 API 가 아니라 웹(`/share/{id}/card.png`)이 그린다(한글 폰트 필요). API 의 `/v1/share/{id}.png` 는 그쪽으로 302.
- 2단계(자체 OpenSearch kNN 인덱스, 로지스틱 회귀 재학습), 계정·가격 알림, 셀러 기능은 범위 밖.
- 법률 검토(약관·표시광고법·상표법)는 출시 전 전문가 자문이 필요하다. 제휴 링크에는 수수료 고지를 넣었다.
