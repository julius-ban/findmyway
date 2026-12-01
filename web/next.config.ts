import type { NextConfig } from "next";

// 브라우저는 같은 출처의 /api/* 로 호출하고, Next 가 Go API 로 넘긴다 (CORS 불필요).
const API_URL = process.env.API_URL ?? "http://localhost:8080";

const config: NextConfig = {
  output: "standalone",
  // 공유 카드 이미지가 런타임에 읽는 한글 폰트를 standalone 번들에 포함시킨다.
  outputFileTracingIncludes: { "/share/[matchId]/card.png": ["./assets/fonts/**/*"] },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
  },
  async headers() {
    return [
      { source: "/sw.js", headers: [{ key: "Cache-Control", value: "no-cache" }] },
    ];
  },
};

export default config;
