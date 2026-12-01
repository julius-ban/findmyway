// Package fx 는 환율을 가져와 1시간 캐시한다 (설계서: 환율 API, 갱신 주기 1시간).
package fx

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"sync"
	"time"

	"github.com/julius-ban/findmyway/api/internal/cost"
)

const TTL = time.Hour

type Provider struct {
	URL      string // USD 기준 환율 JSON ({"rates": {"KRW":..,"CNY":..}})
	Fallback cost.Rates
	Client   *http.Client

	mu      sync.Mutex
	cached  cost.Rates
	fetched time.Time
}

func New(url string, fallback cost.Rates) *Provider {
	fallback.Stale = true
	return &Provider{URL: url, Fallback: fallback, Client: &http.Client{Timeout: 5 * time.Second}}
}

// Get 은 캐시된 환율을 돌려준다. 만료됐으면 새로 받고, 실패하면 직전 값 → 기본값 순으로 쓴다.
func (p *Provider) Get(ctx context.Context) cost.Rates {
	p.mu.Lock()
	defer p.mu.Unlock()
	if !p.fetched.IsZero() && time.Since(p.fetched) < TTL {
		return p.cached
	}
	r, err := p.fetch(ctx)
	if err != nil {
		if !p.fetched.IsZero() { // 직전 값 유지, 오래됐음을 표시
			stale := p.cached
			stale.Stale = true
			return stale
		}
		return p.Fallback
	}
	p.cached, p.fetched = r, time.Now()
	return r
}

func (p *Provider) fetch(ctx context.Context) (cost.Rates, error) {
	if p.URL == "" {
		return cost.Rates{}, fmt.Errorf("fx url not set")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, p.URL, nil)
	if err != nil {
		return cost.Rates{}, err
	}
	resp, err := p.Client.Do(req)
	if err != nil {
		return cost.Rates{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return cost.Rates{}, fmt.Errorf("fx status %d", resp.StatusCode)
	}
	var body struct {
		Rates map[string]float64 `json:"rates"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return cost.Rates{}, err
	}
	krw, cny := body.Rates["KRW"], body.Rates["CNY"]
	if krw <= 0 || cny <= 0 {
		return cost.Rates{}, fmt.Errorf("fx response missing KRW/CNY")
	}
	return cost.Rates{USDKRW: krw, CNYKRW: krw / cny}, nil
}
