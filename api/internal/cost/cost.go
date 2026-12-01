// Package cost 는 설계서 "총비용 계산 로직" 절을 구현한다.
//
//	C_direct = (P + S_local + S_intl) × FX + T
//	T = 0                          (물품가격 ≤ $150)
//	T = V×r + (V + V×r)×0.1        (초과 시, 전체 금액 과세)
//
// 모든 금액은 원 단위 정수로 반올림해 돌려준다. 화면에는 항상 "예상치"로 표시한다.
package cost

import "math"

const (
	// DutyFreeLimitUSD 는 중국발 소액 면세 한도(물품가격 기준, 미화).
	DutyFreeLimitUSD = 150.0
	// NearLimitUSD 부터 한도 근접 배지를 띄운다.
	NearLimitUSD = 130.0
	// VATRate 는 부가세율.
	VATRate = 0.10
	// MinSavingKRW 미만의 차이는 "국내 구매가 낫다"로 안내한다.
	MinSavingKRW = 3000
	// SlowShipDays 이상이면 배송 기간 배지를 띄운다.
	SlowShipDays = 14
)

// Rates 는 환율이다. 모두 원화 기준 1단위당 가격.
type Rates struct {
	USDKRW float64
	CNYKRW float64
	Stale  bool // 환율 API 실패로 기본값을 쓴 경우
}

// ToKRW 는 통화 단위 금액을 원화로 바꾼다. 알 수 없는 통화는 ok=false.
func (r Rates) ToKRW(amount float64, currency string) (float64, bool) {
	switch currency {
	case "KRW":
		return amount, true
	case "USD":
		return amount * r.USDKRW, true
	case "CNY":
		return amount * r.CNYKRW, true
	}
	return 0, false
}

// Rate 는 후보 통화의 원화 환율(견적 저장용).
func (r Rates) Rate(currency string) float64 {
	v, _ := r.ToKRW(1, currency)
	return v
}

// Candidate 는 해외 후보의 가격 정보. 배송비가 nil 이면 알 수 없는 값이라 기본값을 쓴다.
type Candidate struct {
	Price        float64
	Currency     string
	Shipping     *float64 // 현지 배송비 (후보 통화)
	IntlShipping *float64 // 국제 배송비 (후보 통화)
	ShipDays     *int
	WeightKg     *float64
}

// Source 는 국내 상품의 가격 정보.
type Source struct {
	PriceKRW    int
	ShippingKRW int
	Category    string
}

// Quote 는 총비용 견적.
type Quote struct {
	FXRate         float64
	GoodsKRW       int // 상품가 환산액
	ShippingKRW    int // 현지+국제 배송비 환산액
	DutyKRW        int
	VATKRW         int
	TotalKRW       int // 직구 예상 총비용 (C_direct)
	DomesticKRW    int // 국내 총비용 (C_domestic)
	SavingKRW      int // C_domestic − C_direct (음수면 국내가 더 쌈)
	GoodsUSD       float64
	DutyRate       float64
	ShipEstimated  bool // 배송비를 기본값으로 채웠는가
	Taxed          bool
	Badges         []string
	UnknownCurrncy bool
}

// Verdict 값.
const (
	VerdictDirectCheaper  = "direct_cheaper"
	VerdictDomesticBetter = "domestic_better"
)

// Verdict 는 견적으로부터 한 줄 결론을 정한다. 차이가 작으면 국내 구매를 권한다.
func (q Quote) Verdict() string {
	if q.SavingKRW < MinSavingKRW {
		return VerdictDomesticBetter
	}
	return VerdictDirectCheaper
}

// Badge 코드.
const (
	BadgeDutyNear     = "duty_near"     // 130~150달러, 한도 근접
	BadgeDutyApplied  = "duty_applied"  // 150달러 초과, 관세·부가세 포함해 계산함
	BadgeCombinedTax  = "combined_tax"  // 합산과세 안내 (고정 문구)
	BadgeKC           = "kc_check"      // 전기용품·어린이제품
	BadgeReturnCostly = "return_costly" // 해외 반품 배송비가 상품가보다 클 수 있음
	BadgeSlowShipping = "slow_shipping"
)

// Compute 는 한 후보의 총비용 견적을 계산한다.
func Compute(src Source, c Candidate, r Rates) Quote {
	var q Quote
	q.FXRate = r.Rate(c.Currency)
	q.DomesticKRW = src.PriceKRW + src.ShippingKRW

	goods, ok := r.ToKRW(c.Price, c.Currency)
	if !ok {
		q.UnknownCurrncy = true
		return q
	}

	// 배송비: 값이 있으면 후보 통화로 환산, 없으면 카테고리·무게별 기본값(원화).
	var ship float64
	if c.Shipping != nil {
		v, _ := r.ToKRW(*c.Shipping, c.Currency)
		ship += v
	}
	if c.IntlShipping != nil {
		v, _ := r.ToKRW(*c.IntlShipping, c.Currency)
		ship += v
	} else {
		w := 0.0
		if c.WeightKg != nil {
			w = *c.WeightKg
		}
		ship += DefaultIntlShippingKRW(src.Category, w)
		q.ShipEstimated = true
	}

	q.GoodsKRW = round(goods)
	q.ShippingKRW = round(ship)
	q.GoodsUSD = goods / r.USDKRW
	q.DutyRate = DutyRate(src.Category)

	base := goods + ship // V: 과세가격(원화)
	var duty, vat float64
	if q.GoodsUSD > DutyFreeLimitUSD {
		q.Taxed = true
		duty = base * q.DutyRate
		vat = (base + duty) * VATRate
	}
	q.DutyKRW = round(duty)
	q.VATKRW = round(vat)
	q.TotalKRW = round(base + duty + vat)
	q.SavingKRW = q.DomesticKRW - q.TotalKRW
	q.Badges = badges(src, c, q)
	return q
}

func badges(src Source, c Candidate, q Quote) []string {
	var b []string
	switch {
	case q.Taxed:
		b = append(b, BadgeDutyApplied)
	case q.GoodsUSD >= NearLimitUSD:
		b = append(b, BadgeDutyNear)
	}
	b = append(b, BadgeCombinedTax)
	if NeedsKC(src.Category) {
		b = append(b, BadgeKC)
	}
	// 반품: 왕복 국제 배송비 추정이 상품가보다 크면 표시.
	if float64(2*DefaultIntlShippingKRW(src.Category, weightOf(c))) > float64(q.GoodsKRW) {
		b = append(b, BadgeReturnCostly)
	}
	if c.ShipDays != nil && *c.ShipDays >= SlowShipDays {
		b = append(b, BadgeSlowShipping)
	}
	return b
}

func weightOf(c Candidate) float64 {
	if c.WeightKg != nil {
		return *c.WeightKg
	}
	return 0
}

func round(v float64) int { return int(math.Round(v)) }
