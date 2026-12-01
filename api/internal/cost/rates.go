package cost

// 카테고리별 기본값 표. 설계서의 "품목 관세율: 카테고리 → HS 코드 매핑표" 자리이며,
// 아래 값은 출시 전 관세청 "해외직구 예상세액 조회"와 표본 비교로 검증해야 하는 자리표시자다.
// (분기마다 점검)

// 카테고리 코드. 워커가 판정한 값과 같아야 한다 (worker/findmyway/category.py).
const (
	CatGeneral     = "general"
	CatClothing    = "clothing"
	CatShoes       = "shoes"
	CatFurniture   = "furniture"
	CatHome        = "home"
	CatKitchen     = "kitchen"
	CatElectronics = "electronics"
	CatKids        = "kids"
)

var dutyRates = map[string]float64{
	CatClothing:    0.13,
	CatShoes:       0.13,
	CatFurniture:   0.08,
	CatHome:        0.08,
	CatKitchen:     0.08,
	CatElectronics: 0.08,
	CatKids:        0.08,
	CatGeneral:     0.08,
}

// DutyRate 는 카테고리의 관세율. 모르는 카테고리는 일반 품목 값.
func DutyRate(category string) float64 {
	if r, ok := dutyRates[category]; ok {
		return r
	}
	return dutyRates[CatGeneral]
}

// NeedsKC 는 안전인증(KC) 확인 배지 대상 카테고리인가: 전기용품·어린이제품.
func NeedsKC(category string) bool {
	return category == CatElectronics || category == CatKids
}

type shipDefault struct {
	baseKRW  float64 // 포장·접수 기본료
	perKgKRW float64
	minKg    float64 // 무게를 모를 때 가정
}

var shipDefaults = map[string]shipDefault{
	CatClothing:    {2500, 6000, 0.4},
	CatShoes:       {3000, 6000, 0.9},
	CatFurniture:   {8000, 5000, 8.0},
	CatHome:        {2500, 5500, 0.8},
	CatKitchen:     {2500, 5500, 0.8},
	CatElectronics: {3000, 6500, 0.5},
	CatKids:        {2500, 6000, 0.5},
	CatGeneral:     {2500, 5500, 0.6},
}

// DefaultIntlShippingKRW 는 상품 상세에 국제 배송비가 없을 때 쓰는 카테고리·무게별 기본값.
func DefaultIntlShippingKRW(category string, weightKg float64) float64 {
	d, ok := shipDefaults[category]
	if !ok {
		d = shipDefaults[CatGeneral]
	}
	if weightKg <= 0 {
		weightKg = d.minKg
	}
	return d.baseKRW + d.perKgKRW*weightKg
}
