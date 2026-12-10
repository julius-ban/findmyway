#!/usr/bin/env bash
# 전체 흐름 e2e: API + 워커(가짜 쿠팡 페이지) + Postgres + Redis.
# 사전 조건: Postgres(findmyway/findmyway)와 Redis 가 localhost 에서 떠 있고, api/ 가 빌드되어 있다.
#   ./scripts/e2e.sh
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API="${API:-http://localhost:8080}"
WORK="$(mktemp -d)"
PASS=0; FAIL=0

export DATABASE_URL="${DATABASE_URL:-postgres://findmyway:findmyway@localhost:5432/findmyway}"
export REDIS_URL="${REDIS_URL:-redis://localhost:6379/0}"
export SCHEMA_PATH="$ROOT/db/schema.sql" UPLOAD_DIR="$WORK/uploads" PROVIDERS=mock
export WEB_BASE_URL=http://localhost:3000 FX_URL="" # 환율 API 없이 기본값(Stale)으로 돌려 재현성 확보

psql_() { PGPASSWORD=findmyway psql -h localhost -U findmyway -d findmyway -tA -c "$1"; }

# 이전 실행의 잔여 워커가 큐를 가로채면(구버전 코드로 처리) 결과가 섞이므로 먼저 정리한다.
pkill -f "tests.e2e_worker" 2>/dev/null
for _ in $(seq 20); do pgrep -f "tests.e2e_worker" >/dev/null || break; sleep 0.5; done
pkill -9 -f "tests.e2e_worker" 2>/dev/null
psql_ "TRUNCATE click_log, feedback, cost_quote, match, candidate, search_job, source_product RESTART IDENTITY CASCADE" >/dev/null
redis-cli del fmw:jobs >/dev/null

(cd "$ROOT/api" && go build -o "$WORK/api" .) || { echo "api build failed"; exit 1; }
"$WORK/api" >"$WORK/api.log" 2>&1 & API_PID=$!
(cd "$ROOT/worker" && exec .venv/bin/python -m tests.e2e_worker >"$WORK/worker.log" 2>&1) & WORKER_PID=$!
cleanup() {
  kill "$API_PID" 2>/dev/null
  pkill -f "tests.e2e_worker" 2>/dev/null # 워커 스레드·서브프로세스까지 확실히 정리
  wait 2>/dev/null
  echo "logs: $WORK"
}
trap cleanup EXIT

for _ in $(seq 40); do curl -sf "$API/healthz" >/dev/null && break; sleep 0.5; done
curl -sf "$API/healthz" >/dev/null || { echo "api did not start"; cat "$WORK/api.log"; exit 1; }
sleep 2 # 워커 기동

check() { # check "설명" "조건 결과(0=참)"
  if [ "$2" = "0" ]; then PASS=$((PASS+1)); echo "  ✓ $1"; else FAIL=$((FAIL+1)); echo "  ✗ $1"; fi
}
jq_() { python3 -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }

poll() { # job_id → 최종 JSON
  for _ in $(seq 60); do
    out=$(curl -s "$API/v1/search/$1")
    st=$(echo "$out" | jq_ "d['job']['status']")
    if [ "$st" = "done" ] || [ "$st" = "failed" ]; then echo "$out"; return; fi
    sleep 0.3
  done
  echo "$out"
}

echo "1) 링크 입력 → 결과 카드"
R=$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' \
  -d '{"url":"[쿠팡] 접이식 수납박스 https://www.coupang.com/vp/products/1001?itemId=5&src=1234&traceid=abc"}')
JOB=$(echo "$R" | jq_ "d['job_id']")
check "202 queued" "$([ "$(echo "$R" | jq_ "d['status']")" = queued ]; echo $?)"
C=$(poll "$JOB")
check "status=done" "$([ "$(echo "$C" | jq_ "d['job']['status']")" = done ]; echo $?)"
check "원본 상품명(홍보 문구 제거)" "$([ "$(echo "$C" | jq_ "d['card']['source']['title']")" = "접이식 수납박스 대형 30L" ]; echo $?)"
check "추적 파라미터 제거, itemId 유지" "$(echo "$C" | jq_ "d['card']['source']['url']" | grep -q 'products/1001?itemId=5$'; echo $?)"
check "최적 후보 tier=high" "$([ "$(echo "$C" | jq_ "d['card']['best']['tier']")" = high ]; echo $?)"
check "verdict=direct_cheaper" "$([ "$(echo "$C" | jq_ "d['card']['verdict']")" = direct_cheaper ]; echo $?)"
check "저렴 금액 > 3000" "$([ "$(echo "$C" | jq_ "d['card']['best']['cost']['saving_krw'] > 3000")" = True ]; echo $?)"
check "합산과세 배지 고정 문구" "$([ "$(echo "$C" | jq_ "'combined_tax' in d['card']['best']['badges']")" = True ]; echo $?)"
check "다른 후보 4개" "$([ "$(echo "$C" | jq_ "len(d['card']['others'])")" = 4 ]; echo $?)"
check "유사품은 총비용 비교 숨김" "$([ "$(echo "$C" | jq_ "any((not o['show_cost']) and o['cost'] is None for o in d['card']['others'])")" = True ]; echo $?)"
check "샘플 데이터 demo 표시" "$([ "$(echo "$C" | jq_ "d['card']['best']['demo']")" = True ]; echo $?)"
check "환율 stale 표시(기본값)" "$([ "$(echo "$C" | jq_ "d['card']['fx']['stale']")" = True ]; echo $?)"
BEST=$(echo "$C" | jq_ "d['card']['best']['match_id']")
echo "   best match_id=$BEST  $(echo "$C" | jq_ "d['card']['best']['cost']")"

echo "2) 같은 링크 재요청 → 캐시(큐 생략)"
R2=$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://m.coupang.com/vp/products/1001?itemId=5&utm=zzz"}')
check "cached=true, 즉시 done" "$([ "$(echo "$R2" | jq_ "d.get('cached')")" = True ]; echo $?)"

echo "3) 스크린샷 업로드 (상품명+가격 힌트)"
python3 - "$WORK/shot.png" <<'EOF'
import sys; sys.path.insert(0, sys.argv[0].rsplit('/',1)[0])
from PIL import Image, ImageDraw
im = Image.new("RGB", (240, 240), (255,255,255)); d = ImageDraw.Draw(im)
d.ellipse((30,30,170,190), fill=(200,40,40)); d.rectangle((100,110,220,220), fill=(30,60,180)); im.save(sys.argv[1])
EOF
R=$(curl -s -X POST "$API/v1/search" -F "image=@$WORK/shot.png" -F "hint=접이식 수납박스 대형 30L 32,900원")
JOB=$(echo "$R" | jq_ "d['job_id']"); C=$(poll "$JOB")
check "status=done" "$([ "$(echo "$C" | jq_ "d['job']['status']")" = done ]; echo $?)"
check "platform=screenshot" "$([ "$(echo "$C" | jq_ "d['card']['source']['platform']")" = screenshot ]; echo $?)"
check "tier=high" "$([ "$(echo "$C" | jq_ "d['card']['best']['tier']")" = high ]; echo $?)"

echo "4) 스크린샷인데 가격을 못 읽는 경우 → 다시 올리지 않고 가격만 보충"
R=$(curl -s -X POST "$API/v1/search" -F "image=@$WORK/shot.png" -F "hint=접이식 수납박스")
FAILED_JOB=$(echo "$R" | jq_ "d['job_id']")
C=$(poll "$FAILED_JOB")
check "failed + price_unreadable" "$([ "$(echo "$C" | jq_ "d['job']['status']+'/'+d['job']['error_code']")" = failed/price_unreadable ]; echo $?)"
check "실패 응답에 상품명 힌트 포함(폼 미리 채우기)" "$([ "$(echo "$C" | jq_ "d['job']['hint']")" = "접이식 수납박스" ]; echo $?)"
R=$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d "{\"from_job\":\"$FAILED_JOB\",\"title\":\"접이식 수납박스\",\"price_krw\":32900}")
C=$(poll "$(echo "$R" | jq_ "d['job_id']")")
check "from_job 재사용 → done, 가격 32,900원" "$([ "$(echo "$C" | jq_ "d['job']['status']+'/'+str(d['card']['source']['price_krw'])")" = done/32900 ]; echo $?)"
check "from_job: 링크 작업은 404" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"from_job":"00000000-0000-4000-8000-000000000000","title":"수납박스","price_krw":1000}')" = 404 ]; echo $?)"
check "from_job: 가격 범위 밖 → 400" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/search" -H 'content-type: application/json' -d "{\"from_job\":\"$FAILED_JOB\",\"title\":\"수납박스\",\"price_krw\":5}")" = 400 ]; echo $?)"

echo "5) 입력 검증"
check "지원 안 하는 쇼핑몰 → 422" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://www.11st.co.kr/products/1"}')" = 422 ]; echo $?)"
echo not-an-image > "$WORK/bad.png"
check "이미지 아닌 파일 → 400" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/search" -F "image=@$WORK/bad.png")" = 400 ]; echo $?)"
check "없는 job → 404" "$([ "$(curl -s -o /dev/null -w '%{http_code}' "$API/v1/search/00000000-0000-4000-8000-000000000000")" = 404 ]; echo $?)"

echo "6) 제외 규칙"
C=$(poll "$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://www.coupang.com/vp/products/1002"}' | jq_ "d['job_id']")")
check "브랜드 상품 → done + brand_excluded, 후보 없음" "$([ "$(echo "$C" | jq_ "d['job']['status']+'/'+d['job'].get('error_code','')+'/'+str(d['card']['best'])+'/'+d['card']['verdict']")" = done/brand_excluded/None/no_match ]; echo $?)"
C=$(poll "$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://www.coupang.com/vp/products/1003"}' | jq_ "d['job_id']")")
check "영양제 → failed + category_unsupported" "$([ "$(echo "$C" | jq_ "d['job']['status']+'/'+d['job']['error_code']")" = failed/category_unsupported ]; echo $?)"
R=$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"text":"[쿠팡] 접이식 수납박스 대형 30L https://www.coupang.com/vp/products/9999?src=1"}')
C=$(poll "$(echo "$R" | jq_ "d['job_id']")")
check "페이지 열기 실패 → price_needed" "$([ "$(echo "$C" | jq_ "d['job']['status']+'/'+d['job']['error_code']")" = failed/price_needed ]; echo $?)"
check "공유 문구의 상품명이 미리 채워짐(꼬리표·URL 제거)" "$([ "$(echo "$C" | jq_ "d['job']['hint']")" = "접이식 수납박스 대형 30L" ]; echo $?)"
check "정규화된 URL 제공" "$([ "$(echo "$C" | jq_ "d['job']['url']")" = "https://www.coupang.com/vp/products/9999" ]; echo $?)"
BAD=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://www.coupang.com/vp/products/9999","title":"접이식 수납박스","price_krw":5}')
check "보충 입력 검증(가격 5원) → 400" "$([ "$BAD" = 400 ]; echo $?)"
R=$(curl -s -X POST "$API/v1/search" -H 'content-type: application/json' -d '{"url":"https://www.coupang.com/vp/products/9999","title":"접이식 수납박스 대형 30L","price_krw":32900}')
C=$(poll "$(echo "$R" | jq_ "d['job_id']")")
check "가격만 보충 → done (페이지 재요청 없이)" "$([ "$(echo "$C" | jq_ "d['job']['status']")" = done ]; echo $?)"
check "이미지 없는 입력은 high 등급을 주지 않음(medium)" "$([ "$(echo "$C" | jq_ "d['card']['best']['tier']")" = medium ]; echo $?)"
check "여전히 총비용 비교 제공" "$([ "$(echo "$C" | jq_ "d['card']['verdict']")" = direct_cheaper ]; echo $?)"

echo "7) 피드백·제휴 리다이렉트·공유"
check "feedback 200" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/matches/$BEST/feedback" -H 'content-type: application/json' -d '{"is_same":true}')" = 200 ]; echo $?)"
curl -s -o /dev/null -X POST "$API/v1/matches/$BEST/feedback" -H 'content-type: application/json' -d '{"is_same":false}'
check "같은 사용자 재피드백은 덮어씀(1행)" "$([ "$(psql_ "select count(*) from feedback where match_id=$BEST")" = 1 ]; echo $?)"
check "feedback 잘못된 본문 → 400" "$([ "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/matches/$BEST/feedback" -H 'content-type: application/json' -d '{}')" = 400 ]; echo $?)"
H=$(curl -s -o /dev/null -D - "$API/v1/r/$BEST")
check "/v1/r → 302 제휴 링크" "$(echo "$H" | grep -qi '^location: https://example.com/demo-affiliate/mock-'; echo $?)"
check "클릭 로그 기록" "$([ "$(psql_ "select count(*) from click_log where match_id=$BEST and target='overseas'")" = 1 ]; echo $?)"
H=$(curl -s -o /dev/null -D - "$API/v1/r/$BEST?to=domestic")
check "to=domestic → 국내 원본 URL" "$(echo "$H" | grep -qi '^location: https://www.coupang.com/vp/products/1001'; echo $?)"
H=$(curl -s -o /dev/null -D - "$API/v1/share/$BEST.png")
check "/v1/share → 웹 카드 이미지로 302" "$(echo "$H" | grep -qi "^location: http://localhost:3000/share/$BEST/card.png"; echo $?)"
M=$(curl -s "$API/v1/matches/$BEST")
check "/v1/matches/{id} 공유 페이지용 데이터" "$([ "$(echo "$M" | jq_ "d['verdict']")" = direct_cheaper ]; echo $?)"
check "cost_quote 저장" "$([ "$(psql_ "select count(*)>0 from cost_quote where match_id=$BEST")" = t ]; echo $?)"

echo "8) 이미지 해시 캐시: 같은 이미지의 다른 스크린샷 → 매칭 재사용"
BEFORE=$(psql_ "select count(*) from candidate")
R=$(curl -s -X POST "$API/v1/search" -F "image=@$WORK/shot.png" -F "hint=접이식 수납박스 대형 30L 33,900원")
C=$(poll "$(echo "$R" | jq_ "d['job_id']")")
check "done + 후보 재사용(candidate 행 증가 없음)" "$([ "$(echo "$C" | jq_ "d['job']['status']")" = done ] && [ "$(psql_ "select count(*) from candidate")" = "$BEFORE" ]; echo $?)"

echo
echo "결과: $PASS 통과, $FAIL 실패"
[ "$FAIL" = 0 ] || { echo "--- api.log"; tail -20 "$WORK/api.log"; echo "--- worker.log"; tail -30 "$WORK/worker.log"; }
exit $([ "$FAIL" = 0 ] && echo 0 || echo 1)
