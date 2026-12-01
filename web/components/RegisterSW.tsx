"use client";

import { useEffect } from "react";

/** 공유 시트("공유하기 → 원가 찾기")에 앱이 뜨려면 PWA 로 설치되어야 하고, 설치에는 서비스 워커가 필요하다. */
export function RegisterSW() {
  useEffect(() => {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }, []);
  return null;
}
