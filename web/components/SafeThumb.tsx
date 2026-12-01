"use client";

import { useState } from "react";

/** 외부 상품 이미지는 막히거나 만료될 수 있다. 실패하면 깨진 아이콘 대신 라벨을 보여준다. */
export function SafeThumb({ src, label }: { src: string | null; label: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="thumb">
      {src && !failed ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          width={72}
          height={72}
          style={{ width: 72, height: 72, objectFit: "cover" }}
          referrerPolicy="no-referrer"
          loading="lazy"
          onError={() => setFailed(true)}
        />
      ) : (
        <span>{label}</span>
      )}
    </div>
  );
}
