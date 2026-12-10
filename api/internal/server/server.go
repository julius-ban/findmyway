// Package server 는 REST API (설계서 "데이터 모델과 API" 절)를 구현한다.
//
// API 는 외부 검색을 하지 않는다. 요청을 작업 큐에 넣고, 워커가 저장한 결과만 읽는다.
package server

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/julius-ban/findmyway/api/internal/cost"
	"github.com/julius-ban/findmyway/api/internal/store"
	"github.com/julius-ban/findmyway/api/internal/urlnorm"
	"github.com/redis/go-redis/v9"
)

const (
	JobQueueKey    = "fmw:jobs"
	maxUploadBytes = 8 << 20
	maxOthers      = 4 // 설계서: 다른 후보 2~4개
)

// RatesSource 는 환율 공급자 (fx.Provider 가 구현).
type RatesSource interface {
	Get(ctx context.Context) cost.Rates
}

type Config struct {
	UploadDir                 string
	WebBaseURL                string // 공유 이미지 리다이렉트 대상
	DomesticAffiliateTemplate string // 예: https://partner.example/go?u={url} ; 비우면 원본 URL
	HashSecret                string
	SearchesPerMinute         int
}

type Server struct {
	cfg   Config
	db    *store.Store
	rdb   *redis.Client
	rates RatesSource
	log   *slog.Logger
	rl    *limiter
}

func New(cfg Config, db *store.Store, rdb *redis.Client, rates RatesSource, log *slog.Logger) *Server {
	if cfg.SearchesPerMinute <= 0 {
		cfg.SearchesPerMinute = 30
	}
	return &Server{cfg: cfg, db: db, rdb: rdb, rates: rates, log: log, rl: newLimiter(cfg.SearchesPerMinute, time.Minute)}
}

func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { writeJSON(w, 200, map[string]string{"status": "ok"}) })
	mux.HandleFunc("POST /v1/search", s.handleSearch)
	mux.HandleFunc("GET /v1/search/{job_id}", s.handleGetJob)
	mux.HandleFunc("GET /v1/products/{source_id}", s.handleGetProduct)
	mux.HandleFunc("GET /v1/matches/{match_id}", s.handleGetMatch)
	mux.HandleFunc("POST /v1/matches/{match_id}/feedback", s.handleFeedback)
	mux.HandleFunc("GET /v1/r/{match_id}", s.handleRedirect)
	mux.HandleFunc("GET /v1/share/{file}", s.handleShare)
	return s.logging(mux)
}

// ---------- POST /v1/search ----------

type searchReq struct {
	URL  string `json:"url"`
	Text string `json:"text"` // 공유 시트가 넘긴 텍스트(URL 포함)

	// 자동으로 못 읽었을 때 사용자가 상품명·가격만 보충해 다시 보내는 경로.
	Title    string `json:"title"`
	PriceKRW int    `json:"price_krw"`
	FromJob  string `json:"from_job"` // 스크린샷 작업을 다시 올리지 않고 재사용
}

const (
	minPriceKRW = 100
	maxPriceKRW = 10_000_000
)

func validManual(title string, price int) (string, bool) {
	title = strings.TrimSpace(title)
	if r := []rune(title); len(r) > 120 {
		title = string(r[:120])
	}
	return title, len([]rune(title)) >= 2 && price >= minPriceKRW && price <= maxPriceKRW
}

func (s *Server) handleSearch(w http.ResponseWriter, r *http.Request) {
	if !s.rl.allow(clientIP(r)) {
		writeErr(w, http.StatusTooManyRequests, "rate_limited", "요청이 너무 많아요. 잠시 후 다시 시도해 주세요.")
		return
	}
	start := time.Now()
	ct := r.Header.Get("Content-Type")

	var job store.Job
	job.ID = newUUID()

	switch {
	case strings.HasPrefix(ct, "multipart/form-data"):
		path, hint, err := s.saveUpload(r)
		if err != nil {
			writeErr(w, http.StatusBadRequest, "bad_image", err.Error())
			return
		}
		job.InputType, job.InputRef = "image", path
		if hint != "" {
			job.InputHint = &hint
		}

	default:
		var req searchReq
		if err := json.NewDecoder(io.LimitReader(r.Body, 1<<16)).Decode(&req); err != nil {
			writeErr(w, http.StatusBadRequest, "bad_request", "요청 형식이 올바르지 않습니다.")
			return
		}
		// 스크린샷 작업 재사용: 이미지는 이미 올라가 있으니 상품명·가격만 받아 새 작업을 만든다.
		if req.FromJob != "" {
			s.retryImageJob(w, r, req)
			return
		}
		raw := req.URL
		if raw == "" {
			raw = req.Text
		}
		n, err := urlnorm.Normalize(raw)
		if err != nil {
			writeErr(w, http.StatusUnprocessableEntity, "unsupported_url", err.Error())
			return
		}
		job.InputType, job.InputRef = "link", n.URL

		// 상품명: 직접 적은 값 > 공유 문구에서 뽑은 값. 페이지를 못 읽어도 다시 쓰지 않게 미리 받아 둔다.
		title := strings.TrimSpace(req.Title)
		if title == "" {
			title = urlnorm.ExtractTitle(req.Text)
		}
		manual := req.PriceKRW > 0
		if manual {
			t, ok := validManual(title, req.PriceKRW)
			if !ok {
				writeErr(w, http.StatusBadRequest, "bad_manual_input", "상품명과 가격(100원~1,000만원)을 확인해 주세요.")
				return
			}
			title = t
			job.InputPrice = &req.PriceKRW
		}
		if title != "" {
			job.InputHint = &title
		}

		// 캐시: 같은 국내 상품을 24시간 안에 매칭한 적이 있으면 큐를 거치지 않고 바로 끝낸다.
		// (사용자가 가격을 직접 적었다면 그 값을 존중하려고 캐시를 쓰지 않는다.)
		if !n.Short && !manual {
			if id, ok, err := s.db.FindFreshSourceID(r.Context(), n.URL); err != nil {
				s.serverError(w, err)
				return
			} else if ok {
				ms := int(time.Since(start).Milliseconds())
				job.Status, job.ResultSourceID, job.LatencyMS = "done", &id, &ms
				if err := s.db.CreateJob(r.Context(), job); err != nil {
					s.serverError(w, err)
					return
				}
				writeJSON(w, http.StatusOK, map[string]any{"job_id": job.ID, "status": "done", "cached": true})
				return
			}
		}
	}

	job.Status = "queued"
	if err := s.db.CreateJob(r.Context(), job); err != nil {
		s.serverError(w, err)
		return
	}
	if err := s.rdb.LPush(r.Context(), JobQueueKey, job.ID).Err(); err != nil {
		s.log.Error("queue push failed", "err", err)
		writeErr(w, http.StatusServiceUnavailable, "queue_unavailable", "지금은 검색을 시작할 수 없어요. 잠시 후 다시 시도해 주세요.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"job_id": job.ID, "status": "queued"})
}

var imageExt = map[string]string{"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

func (s *Server) saveUpload(r *http.Request) (path, hint string, err error) {
	r.Body = http.MaxBytesReader(nil, r.Body, maxUploadBytes+(1<<20))
	if err := r.ParseMultipartForm(maxUploadBytes); err != nil {
		return "", "", errors.New("이미지가 너무 크거나 형식이 올바르지 않아요 (8MB 이하)")
	}
	f, _, err := r.FormFile("image")
	if err != nil {
		return "", "", errors.New("image 필드에 스크린샷 파일을 넣어 주세요")
	}
	defer f.Close()
	head := make([]byte, 512)
	n, _ := io.ReadFull(f, head)
	ext, ok := imageExt[http.DetectContentType(head[:n])]
	if !ok {
		return "", "", errors.New("JPG, PNG, WEBP 이미지만 올릴 수 있어요")
	}
	if _, err := f.Seek(0, io.SeekStart); err != nil {
		return "", "", err
	}
	if err := os.MkdirAll(s.cfg.UploadDir, 0o755); err != nil {
		return "", "", err
	}
	path = filepath.Join(s.cfg.UploadDir, newUUID()+ext)
	out, err := os.Create(path)
	if err != nil {
		return "", "", err
	}
	defer out.Close()
	if _, err := io.Copy(out, f); err != nil {
		return "", "", err
	}
	hint = strings.TrimSpace(r.FormValue("hint"))
	if len([]rune(hint)) > 200 {
		hint = string([]rune(hint)[:200])
	}
	return path, hint, nil
}

// ---------- GET /v1/search/{job_id} ----------

func (s *Server) handleGetJob(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("job_id")
	if _, err := parseUUID(id); err != nil {
		writeErr(w, http.StatusNotFound, "not_found", "없는 검색입니다.")
		return
	}
	job, err := s.db.GetJob(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeErr(w, http.StatusNotFound, "not_found", "없는 검색입니다.")
		return
	} else if err != nil {
		s.serverError(w, err)
		return
	}
	out := map[string]any{"job": jobOut(job)}
	if job.Status == "done" && job.ResultSourceID != nil {
		card, err := s.buildCard(r.Context(), *job.ResultSourceID)
		if err != nil {
			s.serverError(w, err)
			return
		}
		out["card"] = card
	}
	writeJSON(w, http.StatusOK, out)
}

func jobOut(j store.Job) map[string]any {
	m := map[string]any{"id": j.ID, "status": j.Status, "input_type": j.InputType}
	if j.InputHint != nil {
		m["hint"] = *j.InputHint // 실패 화면이 상품명을 미리 채우는 데 쓴다
	}
	if j.InputType == "link" {
		m["url"] = j.InputRef
	}
	if j.Error != nil {
		m["error"] = *j.Error
	}
	if j.ErrorCode != nil {
		m["error_code"] = *j.ErrorCode
	}
	if j.LatencyMS != nil {
		m["latency_ms"] = *j.LatencyMS
	}
	return m
}

// ---------- GET /v1/products/{source_id} ----------

func (s *Server) handleGetProduct(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("source_id"), 10, 64)
	if err != nil {
		writeErr(w, http.StatusNotFound, "not_found", "없는 상품입니다.")
		return
	}
	card, err := s.buildCard(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeErr(w, http.StatusNotFound, "not_found", "없는 상품입니다.")
		return
	} else if err != nil {
		s.serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, card)
}

// ---------- GET /v1/matches/{match_id} (공유 페이지용) ----------

func (s *Server) handleGetMatch(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("match_id"), 10, 64)
	if err != nil {
		writeErr(w, http.StatusNotFound, "not_found", "없는 결과입니다.")
		return
	}
	m, err := s.db.GetMatch(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeErr(w, http.StatusNotFound, "not_found", "없는 결과입니다.")
		return
	} else if err != nil {
		s.serverError(w, err)
		return
	}
	src, err := s.db.GetSource(r.Context(), m.SourceID)
	if err != nil {
		s.serverError(w, err)
		return
	}
	rates := s.rates.Get(r.Context())
	mo := s.matchOut(r.Context(), src, m, rates)
	writeJSON(w, http.StatusOK, map[string]any{
		"source":  sourceOut(src),
		"match":   mo,
		"verdict": verdictOf(mo),
		"fx":      fxOut(rates),
	})
}

// ---------- POST /v1/matches/{match_id}/feedback ----------

func (s *Server) handleFeedback(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("match_id"), 10, 64)
	if err != nil {
		writeErr(w, http.StatusNotFound, "not_found", "없는 결과입니다.")
		return
	}
	var body struct {
		IsSame *bool `json:"is_same"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 1<<10)).Decode(&body); err != nil || body.IsSame == nil {
		writeErr(w, http.StatusBadRequest, "bad_request", "is_same(true/false)을 보내 주세요.")
		return
	}
	if _, err := s.db.GetMatch(r.Context(), id); errors.Is(err, store.ErrNotFound) {
		writeErr(w, http.StatusNotFound, "not_found", "없는 결과입니다.")
		return
	} else if err != nil {
		s.serverError(w, err)
		return
	}
	if err := s.db.UpsertFeedback(r.Context(), id, s.userHash(r), *body.IsSame); err != nil {
		s.serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

// ---------- GET /v1/r/{match_id} : 제휴 리다이렉트 + 클릭 로그 ----------

func (s *Server) handleRedirect(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("match_id"), 10, 64)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	m, err := s.db.GetMatch(r.Context(), id)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	target := "overseas"
	if r.URL.Query().Get("to") == "domestic" {
		target = "domestic"
	}
	var dest string
	switch target {
	case "domestic":
		src, err := s.db.GetSource(r.Context(), m.SourceID)
		if err != nil || src.URL == nil {
			http.NotFound(w, r)
			return
		}
		dest = *src.URL
		if t := s.cfg.DomesticAffiliateTemplate; t != "" {
			dest = strings.ReplaceAll(t, "{url}", url.QueryEscape(*src.URL))
		}
	default:
		if m.Cand.AffiliateURL == nil || *m.Cand.AffiliateURL == "" {
			http.NotFound(w, r)
			return
		}
		dest = *m.Cand.AffiliateURL
	}
	if err := s.db.InsertClick(r.Context(), id, target, s.userHash(r)); err != nil {
		s.log.Error("click log failed", "err", err) // 로그 실패가 이동을 막으면 안 된다
	}
	http.Redirect(w, r, dest, http.StatusFound)
}

// ---------- GET /v1/share/{match_id}.png ----------

// 공유용 카드 이미지는 웹(Next.js ImageResponse, 한글 폰트 포함)이 그린다. API 는 그 주소로 보낸다.
func (s *Server) handleShare(w http.ResponseWriter, r *http.Request) {
	file := r.PathValue("file")
	idStr, ok := strings.CutSuffix(file, ".png")
	if _, err := strconv.ParseInt(idStr, 10, 64); !ok || err != nil || s.cfg.WebBaseURL == "" {
		http.NotFound(w, r)
		return
	}
	http.Redirect(w, r, strings.TrimRight(s.cfg.WebBaseURL, "/")+"/share/"+idStr+"/card.png", http.StatusFound)
}

// ---------- helpers ----------

func (s *Server) serverError(w http.ResponseWriter, err error) {
	s.log.Error("server error", "err", err)
	writeErr(w, http.StatusInternalServerError, "internal", "잠시 후 다시 시도해 주세요.")
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, status int, code, msg string) {
	writeJSON(w, status, map[string]any{"error": map[string]string{"code": code, "message": msg}})
}

func (s *Server) logging(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		next.ServeHTTP(w, r)
		s.log.Info("req", "method", r.Method, "path", r.URL.Path, "ms", time.Since(start).Milliseconds())
	})
}

func clientIP(r *http.Request) string {
	if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
		return strings.TrimSpace(strings.Split(xff, ",")[0])
	}
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

// userHash 는 개인정보를 저장하지 않고 중복 피드백만 막기 위한 익명 해시다.
func (s *Server) userHash(r *http.Request) string {
	h := sha256.Sum256([]byte(s.cfg.HashSecret + "|" + clientIP(r) + "|" + r.UserAgent()))
	return hex.EncodeToString(h[:8])
}

func newUUID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	b[6] = (b[6] & 0x0f) | 0x40
	b[8] = (b[8] & 0x3f) | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:])
}

func parseUUID(s string) ([16]byte, error) {
	var out [16]byte
	h := strings.ReplaceAll(s, "-", "")
	if len(h) != 32 {
		return out, errors.New("bad uuid")
	}
	b, err := hex.DecodeString(h)
	if err != nil {
		return out, err
	}
	copy(out[:], b)
	return out, nil
}

// ---------- rate limiter ----------

type limiter struct {
	mu     sync.Mutex
	limit  int
	window time.Duration
	hits   map[string][]time.Time
}

func newLimiter(limit int, window time.Duration) *limiter {
	return &limiter{limit: limit, window: window, hits: map[string][]time.Time{}}
}

func (l *limiter) allow(key string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := time.Now()
	cut := now.Add(-l.window)
	kept := l.hits[key][:0]
	for _, t := range l.hits[key] {
		if t.After(cut) {
			kept = append(kept, t)
		}
	}
	if len(kept) >= l.limit {
		l.hits[key] = kept
		return false
	}
	l.hits[key] = append(kept, now)
	if len(l.hits) > 10000 { // 메모리 상한: 오래된 키 정리
		for k, v := range l.hits {
			if len(v) == 0 || v[len(v)-1].Before(cut) {
				delete(l.hits, k)
			}
		}
	}
	return true
}

// retryImageJob 은 가격을 못 읽어 실패한 스크린샷 작업을 같은 이미지로 다시 만든다.
func (s *Server) retryImageJob(w http.ResponseWriter, r *http.Request, req searchReq) {
	if _, err := parseUUID(req.FromJob); err != nil {
		writeErr(w, http.StatusNotFound, "not_found", "없는 검색입니다.")
		return
	}
	title, ok := validManual(req.Title, req.PriceKRW)
	if !ok {
		writeErr(w, http.StatusBadRequest, "bad_manual_input", "상품명과 가격(100원~1,000만원)을 확인해 주세요.")
		return
	}
	old, err := s.db.GetJob(r.Context(), req.FromJob)
	if errors.Is(err, store.ErrNotFound) || (err == nil && old.InputType != "image") {
		writeErr(w, http.StatusNotFound, "not_found", "없는 검색입니다.")
		return
	} else if err != nil {
		s.serverError(w, err)
		return
	}
	hint := fmt.Sprintf("%s %d원", title, req.PriceKRW) // 워커의 스크린샷 경로가 힌트에서 상품명·가격을 읽는다
	job := store.Job{ID: newUUID(), InputType: "image", InputRef: old.InputRef, InputHint: &hint, Status: "queued"}
	if err := s.db.CreateJob(r.Context(), job); err != nil {
		s.serverError(w, err)
		return
	}
	if err := s.rdb.LPush(r.Context(), JobQueueKey, job.ID).Err(); err != nil {
		s.log.Error("queue push failed", "err", err)
		writeErr(w, http.StatusServiceUnavailable, "queue_unavailable", "지금은 검색을 시작할 수 없어요. 잠시 후 다시 시도해 주세요.")
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"job_id": job.ID, "status": "queued"})
}
