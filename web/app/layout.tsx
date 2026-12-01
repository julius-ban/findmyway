import type { Metadata, Viewport } from "next";
import "./globals.css";
import { SITE_URL } from "@/lib/format";
import { RegisterSW } from "@/components/RegisterSW";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "원가 찾기 — 쿠팡·네이버 상품, 직구하면 실제로 얼마?", template: "%s · 원가 찾기" },
  description: "쿠팡·네이버 상품 링크나 스크린샷을 넣으면 알리익스프레스·1688에서 같은 상품을 찾아 배송비·관세까지 포함한 총비용을 비교해 드려요.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icons/icon-192.png", apple: "/icons/icon-192.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6f7f9" },
    { media: "(prefers-color-scheme: dark)", color: "#0f1216" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <div className="wrap">
          <header className="top">
            <a className="logo" href="/">원가<b>찾기</b></a>
          </header>
          <main>{children}</main>
        </div>
        <RegisterSW />
      </body>
    </html>
  );
}
