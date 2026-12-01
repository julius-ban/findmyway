package server

import (
	"context"
	"strings"

	"github.com/julius-ban/findmyway/api/internal/cost"
	"github.com/julius-ban/findmyway/api/internal/store"
)

// 결과 카드 JSON 구성. 설계서 "결과 카드 구성"의 순서를 그대로 따른다:
// source(원본) → best(최적 후보) → comparison(총비용 한 줄) → badges(감수할 점) → others(접힌 목록).

const (
	VerdictNoMatch        = "no_match" // 동일품을 못 찾음 → 비교 숨김
	VerdictDirectCheaper  = cost.VerdictDirectCheaper
	VerdictDomesticBetter = cost.VerdictDomesticBetter

	TierLookalike = "lookalike"
)

type costOut struct {
	DomesticKRW   int     `json:"domestic_krw"`
	DirectKRW     int     `json:"direct_krw"`
	SavingKRW     int     `json:"saving_krw"`
	GoodsKRW      int     `json:"goods_krw"`
	ShippingKRW   int     `json:"shipping_krw"`
	DutyKRW       int     `json:"duty_krw"`
	VATKRW        int     `json:"vat_krw"`
	FXRate        float64 `json:"fx_rate"`
	ShipEstimated bool    `json:"ship_estimated"`
	Taxed         bool    `json:"taxed"`
	GoodsUSD      float64 `json:"goods_usd"`
	Verdict       string  `json:"verdict"`
}

type matchOut struct {
	MatchID  int64    `json:"match_id"`
	Rank     int      `json:"rank"`
	Platform string   `json:"platform"`
	Tier     string   `json:"tier"`
	Score    float32  `json:"score"`
	Title    string   `json:"title"`
	ImageURL *string  `json:"image_url"`
	Price    float64  `json:"price"`
	Currency string   `json:"currency"`
	ShipDays *int     `json:"ship_days"`
	ShowCost bool     `json:"show_cost"` // 낮은 등급(유사품)이면 총비용 비교를 숨긴다
	Cost     *costOut `json:"cost"`
	Badges   []string `json:"badges"`
	Demo     bool     `json:"demo"` // 개발용 샘플 데이터(mock provider)면 true
}

type sourceOutT struct {
	ID          int64   `json:"id"`
	Platform    string  `json:"platform"`
	URL         *string `json:"url"`
	Title       string  `json:"title"`
	PriceKRW    int     `json:"price_krw"`
	ShippingKRW int     `json:"shipping_krw"`
	TotalKRW    int     `json:"total_krw"`
	Category    string  `json:"category"`
	ImageURL    *string `json:"image_url"`
}

func sourceOut(s store.Source) sourceOutT {
	return sourceOutT{
		ID: s.ID, Platform: s.Platform, URL: s.URL, Title: s.Title, PriceKRW: s.PriceKRW,
		ShippingKRW: s.ShippingKRW, TotalKRW: s.PriceKRW + s.ShippingKRW, Category: s.Category, ImageURL: s.ImageURL,
	}
}

func fxOut(r cost.Rates) map[string]any {
	return map[string]any{"usd_krw": r.USDKRW, "cny_krw": r.CNYKRW, "stale": r.Stale}
}

func (s *Server) matchOut(ctx context.Context, src store.Source, m store.Match, rates cost.Rates) matchOut {
	c := m.Cand
	title := c.TitleKO
	if title == "" {
		title = c.TitleZH
	}
	out := matchOut{
		MatchID: m.ID, Rank: m.Rank, Platform: c.Platform, Tier: m.Tier, Score: m.Score,
		Title: title, ImageURL: c.ImageURL, Price: c.Price, Currency: c.Currency, ShipDays: c.ShipDays,
		ShowCost: m.Tier != TierLookalike, Badges: []string{},
		Demo: strings.HasPrefix(c.ItemID, "mock-"),
	}
	if !out.ShowCost {
		return out
	}
	// 가격·환율·배송비는 조회 시점에 다시 계산해 오래된 값이 노출되지 않게 한다.
	q := cost.Compute(
		cost.Source{PriceKRW: src.PriceKRW, ShippingKRW: src.ShippingKRW, Category: src.Category},
		cost.Candidate{Price: c.Price, Currency: c.Currency, Shipping: c.Shipping, IntlShipping: c.IntlShipping,
			ShipDays: c.ShipDays, WeightKg: c.WeightKg},
		rates,
	)
	if q.UnknownCurrncy {
		out.ShowCost = false
		return out
	}
	out.Badges = q.Badges
	out.Cost = &costOut{
		DomesticKRW: q.DomesticKRW, DirectKRW: q.TotalKRW, SavingKRW: q.SavingKRW, GoodsKRW: q.GoodsKRW,
		ShippingKRW: q.ShippingKRW, DutyKRW: q.DutyKRW, VATKRW: q.VATKRW, FXRate: q.FXRate,
		ShipEstimated: q.ShipEstimated, Taxed: q.Taxed, GoodsUSD: q.GoodsUSD, Verdict: q.Verdict(),
	}
	if err := s.db.UpsertQuote(ctx, m.ID, q.FXRate, q.DutyKRW, q.VATKRW, q.TotalKRW, q.SavingKRW, q.Badges); err != nil {
		s.log.Warn("quote upsert failed", "err", err)
	}
	return out
}

func verdictOf(m matchOut) string {
	if !m.ShowCost || m.Cost == nil {
		return VerdictNoMatch
	}
	return m.Cost.Verdict
}

type card struct {
	Source  sourceOutT     `json:"source"`
	Best    *matchOut      `json:"best"`
	Others  []matchOut     `json:"others"`
	Verdict string         `json:"verdict"`
	FX      map[string]any `json:"fx"`
}

func (s *Server) buildCard(ctx context.Context, sourceID int64) (*card, error) {
	src, err := s.db.GetSource(ctx, sourceID)
	if err != nil {
		return nil, err
	}
	ms, err := s.db.ListMatches(ctx, sourceID, 1+maxOthers)
	if err != nil {
		return nil, err
	}
	rates := s.rates.Get(ctx)
	c := &card{Source: sourceOut(src), Others: []matchOut{}, Verdict: VerdictNoMatch, FX: fxOut(rates)}
	for i, m := range ms {
		mo := s.matchOut(ctx, src, m, rates)
		if i == 0 {
			c.Best = &mo
			c.Verdict = verdictOf(mo)
			continue
		}
		c.Others = append(c.Others, mo)
	}
	return c, nil
}
