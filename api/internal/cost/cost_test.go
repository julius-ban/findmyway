package cost

import (
	"slices"
	"testing"
)

var testRates = Rates{USDKRW: 1400, CNYKRW: 200}

func f(v float64) *float64 { return &v }
func i(v int) *int         { return &v }

func TestComputeDutyFree(t *testing.T) {
	// 상품 50위안 + 현지 배송 5위안 + 국제 배송 20위안 = 75위안 × 200 = 15,000원, 면세.
	q := Compute(
		Source{PriceKRW: 32900, ShippingKRW: 0, Category: CatHome},
		Candidate{Price: 50, Currency: "CNY", Shipping: f(5), IntlShipping: f(20)},
		testRates,
	)
	if q.Taxed || q.DutyKRW != 0 || q.VATKRW != 0 {
		t.Fatalf("면세 구간인데 세금이 붙음: %+v", q)
	}
	if q.TotalKRW != 15000 {
		t.Fatalf("total = %d, want 15000", q.TotalKRW)
	}
	if q.SavingKRW != 17900 {
		t.Fatalf("saving = %d, want 17900", q.SavingKRW)
	}
	if q.Verdict() != VerdictDirectCheaper {
		t.Fatalf("verdict = %s", q.Verdict())
	}
	if q.ShipEstimated {
		t.Fatalf("국제 배송비가 주어졌는데 추정으로 표시됨")
	}
}

func TestComputeTaxedWholeAmount(t *testing.T) {
	// 물품가격 $200(= 280,000원) 초과 → 초과분이 아니라 전체 금액에 과세.
	// 상품 1,400위안 = 280,000원, 의류 13%, 배송비 합 10,000원 (국제 50위안).
	q := Compute(
		Source{PriceKRW: 400000, Category: CatClothing},
		Candidate{Price: 1400, Currency: "CNY", Shipping: f(0), IntlShipping: f(50)},
		testRates,
	)
	if !q.Taxed {
		t.Fatalf("$200 상품인데 과세되지 않음: %+v", q)
	}
	v := 280000.0 + 10000.0
	duty := v * 0.13
	vat := (v + duty) * 0.1
	if q.DutyKRW != round(duty) || q.VATKRW != round(vat) {
		t.Fatalf("duty=%d vat=%d, want %d %d", q.DutyKRW, q.VATKRW, round(duty), round(vat))
	}
	if q.TotalKRW != round(v+duty+vat) {
		t.Fatalf("total=%d, want %d", q.TotalKRW, round(v+duty+vat))
	}
	if !slices.Contains(q.Badges, BadgeDutyApplied) {
		t.Fatalf("과세 배지 없음: %v", q.Badges)
	}
}

func TestDutyThresholdBoundary(t *testing.T) {
	// 정확히 $150 는 면세, 한도 근접 배지. 1센트 초과하면 과세.
	r := Rates{USDKRW: 1000, CNYKRW: 100}
	at := Compute(Source{PriceKRW: 300000, Category: CatGeneral},
		Candidate{Price: 150, Currency: "USD", Shipping: f(0), IntlShipping: f(0)}, r)
	if at.Taxed {
		t.Fatalf("$150 는 면세여야 함: %+v", at)
	}
	if !slices.Contains(at.Badges, BadgeDutyNear) {
		t.Fatalf("한도 근접 배지 없음: %v", at.Badges)
	}
	over := Compute(Source{PriceKRW: 300000, Category: CatGeneral},
		Candidate{Price: 150.01, Currency: "USD", Shipping: f(0), IntlShipping: f(0)}, r)
	if !over.Taxed {
		t.Fatalf("$150.01 는 과세여야 함")
	}
	// 전체 금액에 과세되므로 총비용이 한도 직전보다 훨씬 커진다 (가격 절벽).
	if over.TotalKRW <= at.TotalKRW+int(float64(at.TotalKRW)*0.15) {
		t.Fatalf("과세 절벽이 보이지 않음: %d → %d", at.TotalKRW, over.TotalKRW)
	}
}

func TestDefaultShippingWhenUnknown(t *testing.T) {
	q := Compute(Source{PriceKRW: 20000, Category: CatGeneral},
		Candidate{Price: 20, Currency: "CNY"}, testRates)
	if !q.ShipEstimated {
		t.Fatalf("국제 배송비 없음 → 추정 표시여야 함")
	}
	want := round(20*200 + DefaultIntlShippingKRW(CatGeneral, 0))
	if q.TotalKRW != want {
		t.Fatalf("total=%d want %d", q.TotalKRW, want)
	}
}

func TestDomesticBetterWhenSmallDifference(t *testing.T) {
	// 국내 11,000원, 직구 총비용 약 8,500원 → 차이 2,500원 < 3,000원 → 국내 구매가 낫다.
	q := Compute(Source{PriceKRW: 11000, Category: CatHome},
		Candidate{Price: 30, Currency: "CNY", Shipping: f(2), IntlShipping: f(10.5)}, testRates)
	if q.TotalKRW != 8500 {
		t.Fatalf("total=%d", q.TotalKRW)
	}
	if q.Verdict() != VerdictDomesticBetter {
		t.Fatalf("차이 %d원인데 verdict=%s", q.SavingKRW, q.Verdict())
	}
	// 국내가 더 싼 경우: saving 이 음수.
	cheap := Compute(Source{PriceKRW: 5000, Category: CatHome},
		Candidate{Price: 30, Currency: "CNY", Shipping: f(2), IntlShipping: f(10.5)}, testRates)
	if cheap.SavingKRW >= 0 || cheap.Verdict() != VerdictDomesticBetter {
		t.Fatalf("국내가 더 싼데 saving=%d verdict=%s", cheap.SavingKRW, cheap.Verdict())
	}
}

func TestBadges(t *testing.T) {
	q := Compute(Source{PriceKRW: 30000, Category: CatElectronics},
		Candidate{Price: 20, Currency: "CNY", Shipping: f(0), IntlShipping: f(5), ShipDays: i(20)}, testRates)
	for _, want := range []string{BadgeCombinedTax, BadgeKC, BadgeSlowShipping} {
		if !slices.Contains(q.Badges, want) {
			t.Errorf("배지 %s 없음: %v", want, q.Badges)
		}
	}
	// 반품: 4,000원 상품의 왕복 국제 배송비 추정이 더 크다.
	small := Compute(Source{PriceKRW: 9000, Category: CatGeneral},
		Candidate{Price: 20, Currency: "CNY", Shipping: f(0), IntlShipping: f(5)}, testRates)
	if !slices.Contains(small.Badges, BadgeReturnCostly) {
		t.Errorf("반품 배지 없음: %v", small.Badges)
	}
}

func TestUnknownCurrency(t *testing.T) {
	q := Compute(Source{PriceKRW: 1000}, Candidate{Price: 1, Currency: "XXX"}, testRates)
	if !q.UnknownCurrncy {
		t.Fatalf("알 수 없는 통화를 표시하지 않음")
	}
}
