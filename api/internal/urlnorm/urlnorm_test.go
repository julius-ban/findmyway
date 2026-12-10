package urlnorm

import "testing"

func TestNormalize(t *testing.T) {
	cases := []struct {
		in       string
		platform string
		want     string
		short    bool
		err      bool
	}{
		{"https://www.coupang.com/vp/products/123456?itemId=9&vendorItemId=7&src=1234&spec=10304&lptag=AF&traceid=x",
			"coupang", "https://www.coupang.com/vp/products/123456?itemId=9&vendorItemId=7", false, false},
		{"https://m.coupang.com/vm/products/123456?utm_source=a", "coupang", "https://www.coupang.com/vm/products/123456", false, false},
		{"[쿠팡] 오늘의 특가 https://www.coupang.com/vp/products/55?q=1 어서 보세요", "coupang", "https://www.coupang.com/vp/products/55", false, false},
		{"https://link.coupang.com/a/bAbCdE?x=1", "coupang", "https://link.coupang.com/a/bAbCdE", true, false},
		{"https://smartstore.naver.com/shop1/products/987654321?nl-query=abc&NaPm=ct%3D", "naver", "https://smartstore.naver.com/shop1/products/987654321", false, false},
		{"https://m.smartstore.naver.com/shop1/products/1?x=y", "naver", "https://smartstore.naver.com/shop1/products/1", false, false},
		{"https://naver.me/AbCd1234", "naver", "https://naver.me/AbCd1234", true, false},
		{"https://www.11st.co.kr/products/1", "", "", false, true},
		{"https://www.coupang.com/np/search?q=a", "", "", false, true},
		{"그냥 글자", "", "", false, true},
	}
	for _, c := range cases {
		got, err := Normalize(c.in)
		if c.err {
			if err == nil {
				t.Errorf("%q: 에러가 나야 함, got %+v", c.in, got)
			}
			continue
		}
		if err != nil {
			t.Errorf("%q: 예상 밖 에러 %v", c.in, err)
			continue
		}
		if got.Platform != c.platform || got.URL != c.want || got.Short != c.short {
			t.Errorf("%q:\n got  %+v\n want %s %s short=%v", c.in, got, c.platform, c.want, c.short)
		}
	}
}

func TestExtractTitle(t *testing.T) {
	cases := map[string]string{
		"[쿠팡] 접이식 수납박스 대형 30L https://link.coupang.com/a/abc": "접이식 수납박스 대형 30L",
		"https://link.coupang.com/a/abc":                      "",
		"[쿠팡] https://link.coupang.com/a/abc":                 "",
		"  원목 책상 120cm\nhttps://naver.me/AbCd  ":              "원목 책상 120cm",
		"ab https://naver.me/x":                               "",
	}
	for in, want := range cases {
		if got := ExtractTitle(in); got != want {
			t.Errorf("%q → %q, want %q", in, got, want)
		}
	}
}
