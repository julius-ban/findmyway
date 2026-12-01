// 설치 가능(PWA)하게 하기 위한 최소 서비스 워커. 오프라인 캐시는 하지 않는다 — 가격이 낡아 보이면 안 되기 때문.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
