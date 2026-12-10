package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/julius-ban/findmyway/api/internal/cost"
	"github.com/julius-ban/findmyway/api/internal/fx"
	"github.com/julius-ban/findmyway/api/internal/server"
	"github.com/julius-ban/findmyway/api/internal/store"
	"github.com/redis/go-redis/v9"
)

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func envFloat(key string, def float64) float64 {
	if v, err := strconv.ParseFloat(os.Getenv(key), 64); err == nil {
		return v
	}
	return def
}

func main() {
	log := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	db, err := openDB(ctx, env("DATABASE_URL", "postgres://findmyway:findmyway@localhost:5432/findmyway"), log)
	if err != nil {
		log.Error("database", "err", err)
		os.Exit(1)
	}
	if err := db.Migrate(ctx, env("SCHEMA_PATH", "../db/schema.sql")); err != nil {
		log.Error("migrate", "err", err)
		os.Exit(1)
	}

	ropt, err := redis.ParseURL(env("REDIS_URL", "redis://localhost:6379/0"))
	if err != nil {
		log.Error("redis url", "err", err)
		os.Exit(1)
	}
	rdb := redis.NewClient(ropt)
	if err := rdb.Ping(ctx).Err(); err != nil {
		log.Error("redis", "err", err)
		os.Exit(1)
	}

	// 환율 API 가 막혔을 때 쓰는 기본값. 화면에는 "환율 확인 불가"로 표시된다 (Stale).
	// FX_URL 을 빈 값으로 명시하면 조회를 끄고 항상 기본값(Stale)을 쓴다 (테스트·오프라인용).
	fxURL, ok := os.LookupEnv("FX_URL")
	if !ok {
		fxURL = "https://open.er-api.com/v6/latest/USD"
	}
	rates := fx.New(
		fxURL,
		cost.Rates{USDKRW: envFloat("FX_FALLBACK_USDKRW", 1400), CNYKRW: envFloat("FX_FALLBACK_CNYKRW", 195)},
	)

	srv := server.New(server.Config{
		UploadDir:                 env("UPLOAD_DIR", "./uploads"),
		WebBaseURL:                env("WEB_BASE_URL", ""),
		DomesticAffiliateTemplate: env("DOMESTIC_AFFILIATE_TEMPLATE", ""),
		HashSecret:                env("HASH_SECRET", "dev-secret"),
		SearchesPerMinute:         int(envFloat("SEARCHES_PER_MINUTE", 30)),
	}, db, rdb, rates, log)

	httpSrv := &http.Server{
		Addr:              env("ADDR", ":8080"),
		Handler:           srv.Handler(),
		ReadHeaderTimeout: 5 * time.Second,
	}
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = httpSrv.Shutdown(shutdown)
	}()
	log.Info("api listening", "addr", httpSrv.Addr)
	if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Error("listen", "err", err)
		os.Exit(1)
	}
}

// openDB 는 컨테이너 기동 순서를 고려해 DB가 뜰 때까지 잠시 재시도한다.
func openDB(ctx context.Context, dsn string, log *slog.Logger) (*store.Store, error) {
	var lastErr error
	for i := 0; i < 20; i++ {
		db, err := store.Open(ctx, dsn)
		if err == nil {
			return db, nil
		}
		lastErr = err
		log.Warn("waiting for database", "err", err)
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(time.Second):
		}
	}
	return nil, lastErr
}
