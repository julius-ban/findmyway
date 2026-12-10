// Package store 는 PostgreSQL 접근 계층이다.
package store

import (
	"context"
	"errors"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

var ErrNotFound = errors.New("not found")

const CacheTTL = 24 * time.Hour // 설계서: 매칭 결과 24시간 재사용

type Store struct{ Pool *pgxpool.Pool }

func Open(ctx context.Context, dsn string) (*Store, error) {
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		return nil, err
	}
	if err := pool.Ping(ctx); err != nil {
		return nil, err
	}
	return &Store{Pool: pool}, nil
}

// Migrate 는 스키마 파일을 실행한다 (모든 문장이 idempotent).
func (s *Store) Migrate(ctx context.Context, schemaPath string) error {
	b, err := os.ReadFile(schemaPath)
	if err != nil {
		return err
	}
	// 워커와 동시에 기동해도 CREATE 경합이 나지 않도록 advisory lock 을 잡는다.
	conn, err := s.Pool.Acquire(ctx)
	if err != nil {
		return err
	}
	defer conn.Release()
	if _, err := conn.Exec(ctx, `SELECT pg_advisory_lock(7203001)`); err != nil {
		return err
	}
	defer conn.Exec(context.Background(), `SELECT pg_advisory_unlock(7203001)`)
	_, err = conn.Exec(ctx, string(b))
	return err
}

// ---- search_job ----

type Job struct {
	ID             string
	InputType      string
	InputRef       string
	InputHint      *string
	InputPrice     *int
	Status         string
	ResultSourceID *int64
	Error          *string
	ErrorCode      *string
	LatencyMS      *int
}

func (s *Store) CreateJob(ctx context.Context, j Job) error {
	_, err := s.Pool.Exec(ctx, `
		INSERT INTO search_job (id, input_type, input_ref, input_hint, input_price, status, result_source_id, latency_ms)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`,
		j.ID, j.InputType, j.InputRef, j.InputHint, j.InputPrice, j.Status, j.ResultSourceID, j.LatencyMS)
	return err
}

func (s *Store) GetJob(ctx context.Context, id string) (Job, error) {
	var j Job
	err := s.Pool.QueryRow(ctx, `
		SELECT id::text, input_type, input_ref, input_hint, input_price, status, result_source_id, error, error_code, latency_ms
		FROM search_job WHERE id = $1::uuid`, id).
		Scan(&j.ID, &j.InputType, &j.InputRef, &j.InputHint, &j.InputPrice, &j.Status, &j.ResultSourceID, &j.Error, &j.ErrorCode, &j.LatencyMS)
	if errors.Is(err, pgx.ErrNoRows) {
		return j, ErrNotFound
	}
	return j, err
}

// ---- source_product ----

type Source struct {
	ID          int64
	Platform    string
	URL         *string
	Title       string
	PriceKRW    int
	ShippingKRW int
	Category    string
	ImageURL    *string
	FetchedAt   time.Time
}

const sourceCols = `id, platform, url, title, price_krw, shipping_krw, category, image_url, fetched_at`

func scanSource(row pgx.Row) (Source, error) {
	var p Source
	err := row.Scan(&p.ID, &p.Platform, &p.URL, &p.Title, &p.PriceKRW, &p.ShippingKRW, &p.Category, &p.ImageURL, &p.FetchedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return p, ErrNotFound
	}
	return p, err
}

func (s *Store) GetSource(ctx context.Context, id int64) (Source, error) {
	return scanSource(s.Pool.QueryRow(ctx, `SELECT `+sourceCols+` FROM source_product WHERE id=$1`, id))
}

// FindFreshSourceID 는 정규화 URL로 24시간 안에 매칭을 끝낸 국내 상품을 찾는다.
func (s *Store) FindFreshSourceID(ctx context.Context, url string) (int64, bool, error) {
	var id int64
	err := s.Pool.QueryRow(ctx, `
		SELECT sp.id FROM source_product sp
		WHERE sp.url = $1 AND sp.fetched_at > now() - $2::interval
		  AND EXISTS (SELECT 1 FROM match m WHERE m.source_id = sp.id)`,
		url, CacheTTL.String()).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, false, nil
	}
	return id, err == nil, err
}

// ---- match / candidate ----

type Candidate struct {
	ID           int64
	Platform     string
	ItemID       string
	TitleZH      string
	TitleKO      string
	Price        float64
	Currency     string
	Shipping     *float64
	IntlShipping *float64
	ShipDays     *int
	WeightKg     *float64
	ImageURL     *string
	AffiliateURL *string
}

type Match struct {
	ID       int64
	SourceID int64
	Score    float32
	Tier     string
	SimImg   float32
	SimText  float32
	SpecOK   float32
	Rank     int
	Cand     Candidate
}

const matchSelect = `
	SELECT m.id, m.source_id, m.score, m.tier, m.sim_img, m.sim_text, m.spec_ok, m.rank,
	       c.id, c.platform, c.item_id, c.title_zh, c.title_ko, c.price::float8, c.currency,
	       c.shipping::float8, c.intl_shipping::float8, c.ship_days, c.weight_kg::float8, c.image_url, c.affiliate_url
	FROM match m JOIN candidate c ON c.id = m.candidate_id`

func scanMatch(row pgx.Row) (Match, error) {
	var m Match
	c := &m.Cand
	err := row.Scan(&m.ID, &m.SourceID, &m.Score, &m.Tier, &m.SimImg, &m.SimText, &m.SpecOK, &m.Rank,
		&c.ID, &c.Platform, &c.ItemID, &c.TitleZH, &c.TitleKO, &c.Price, &c.Currency,
		&c.Shipping, &c.IntlShipping, &c.ShipDays, &c.WeightKg, &c.ImageURL, &c.AffiliateURL)
	if errors.Is(err, pgx.ErrNoRows) {
		return m, ErrNotFound
	}
	return m, err
}

func (s *Store) GetMatch(ctx context.Context, id int64) (Match, error) {
	return scanMatch(s.Pool.QueryRow(ctx, matchSelect+` WHERE m.id=$1`, id))
}

// ListMatches 는 한 국내 상품의 매칭을 순위 순으로 돌려준다.
func (s *Store) ListMatches(ctx context.Context, sourceID int64, limit int) ([]Match, error) {
	rows, err := s.Pool.Query(ctx, matchSelect+` WHERE m.source_id=$1 ORDER BY m.rank LIMIT $2`, sourceID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Match
	for rows.Next() {
		m, err := scanMatch(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// ---- cost_quote / feedback / click ----

func (s *Store) UpsertQuote(ctx context.Context, matchID int64, fx float64, duty, vat, total, saving int, badges []string) error {
	if badges == nil {
		badges = []string{}
	}
	_, err := s.Pool.Exec(ctx, `
		INSERT INTO cost_quote (match_id, fx_rate, duty_est, vat_est, total_krw, saving_krw, badges, quoted_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7, now())
		ON CONFLICT (match_id) DO UPDATE SET fx_rate=EXCLUDED.fx_rate, duty_est=EXCLUDED.duty_est,
		  vat_est=EXCLUDED.vat_est, total_krw=EXCLUDED.total_krw, saving_krw=EXCLUDED.saving_krw,
		  badges=EXCLUDED.badges, quoted_at=now()`,
		matchID, fx, duty, vat, total, saving, badges)
	return err
}

func (s *Store) UpsertFeedback(ctx context.Context, matchID int64, userHash string, isSame bool) error {
	_, err := s.Pool.Exec(ctx, `
		INSERT INTO feedback (match_id, user_hash, is_same) VALUES ($1,$2,$3)
		ON CONFLICT (match_id, user_hash) DO UPDATE SET is_same=EXCLUDED.is_same, created_at=now()`,
		matchID, userHash, isSame)
	return err
}

// FeedbackCounts 는 한 매칭의 맞음/아님 수.
func (s *Store) FeedbackCounts(ctx context.Context, matchID int64) (yes, no int, err error) {
	err = s.Pool.QueryRow(ctx, `
		SELECT COUNT(*) FILTER (WHERE is_same), COUNT(*) FILTER (WHERE NOT is_same)
		FROM feedback WHERE match_id=$1`, matchID).Scan(&yes, &no)
	return
}

func (s *Store) InsertClick(ctx context.Context, matchID int64, target, userHash string) error {
	_, err := s.Pool.Exec(ctx, `INSERT INTO click_log (match_id, target, user_hash) VALUES ($1,$2,$3)`,
		matchID, target, userHash)
	return err
}
