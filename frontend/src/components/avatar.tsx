"use client";

import { useState } from "react";

/** Contact avatar: WhatsApp photo when available, initial letter otherwise (also when the temporary link expired). */
export function Avatar({ name, photoUrl, className = "size-10 bg-blue-100 text-xs text-blue-800" }: { name: string; photoUrl?: string | null; className?: string }) {
  const [failedUrl, setFailedUrl] = useState("");
  const initial = name.trim().slice(0, 1).toUpperCase() || "?";
  if (photoUrl && failedUrl !== photoUrl) {
    // eslint-disable-next-line @next/next/no-img-element -- temporary WhatsApp CDN link, not optimizable by next/image
    return <img src={photoUrl} alt="" referrerPolicy="no-referrer" loading="lazy" onError={() => setFailedUrl(photoUrl)} className={`shrink-0 rounded-full object-cover ${className}`} />;
  }
  return <span className={`grid shrink-0 place-items-center rounded-full font-bold ${className}`}>{initial}</span>;
}
