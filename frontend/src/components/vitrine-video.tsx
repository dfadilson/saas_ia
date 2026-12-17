"use client";

import { useState } from "react";

// YouTube video id (11 chars), set at build time (EasyPanel build arg NEXT_PUBLIC_YOUTUBE_VIDEO_ID).
// Empty or invalid hides the whole section, so the page is safe to deploy before the video exists.
const RAW_VIDEO_ID = (process.env.NEXT_PUBLIC_YOUTUBE_VIDEO_ID ?? "").trim();
const VIDEO_ID = /^[\w-]{11}$/.test(RAW_VIDEO_ID) ? RAW_VIDEO_ID : "";

/**
 * Lightweight YouTube "facade": shows the thumbnail with a play button and only loads
 * the real player (youtube-nocookie) after the visitor clicks, keeping the page fast.
 */
export function VitrineVideo() {
  const [playing, setPlaying] = useState(false);
  if (!VIDEO_ID) return null;
  const title = "Apresentação da plataforma ZuxoIA";
  return (
    <section aria-labelledby="video-title" className="mx-auto max-w-4xl px-5 pb-20">
      <div className="text-center">
        <p className="text-xs font-bold uppercase tracking-[.2em] text-blue-700">Veja na prática</p>
        <h2 id="video-title" className="mt-3 text-3xl font-semibold tracking-tight">Apresentando a plataforma ZuxoIA</h2>
        <p className="mx-auto mt-4 max-w-2xl text-lg leading-8 text-slate-600">Atendimento inteligente no WhatsApp, agenda, entregas e equipe conectados em um só lugar, para pequenos e médios negócios.</p>
      </div>
      <div className="relative mt-8 aspect-video overflow-hidden rounded-3xl border border-slate-200 bg-slate-900 shadow-lg">
        {playing ? (
          <iframe
            className="absolute inset-0 size-full"
            src={`https://www.youtube-nocookie.com/embed/${VIDEO_ID}?autoplay=1&rel=0&modestbranding=1`}
            title={title}
            allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
            allowFullScreen
            referrerPolicy="strict-origin-when-cross-origin"
          />
        ) : (
          <button
            type="button"
            onClick={() => setPlaying(true)}
            aria-label={`Reproduzir vídeo: ${title}`}
            className="group absolute inset-0 size-full cursor-pointer bg-cover bg-center"
            style={{ backgroundImage: `url(https://i.ytimg.com/vi/${VIDEO_ID}/hqdefault.jpg)` }}
          >
            <span className="absolute inset-0 bg-slate-950/25 transition group-hover:bg-slate-950/10" />
            <span className="absolute left-1/2 top-1/2 grid size-20 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full bg-blue-700 text-white shadow-xl transition group-hover:scale-105">
              <svg viewBox="0 0 24 24" className="ml-1 size-9" fill="currentColor" aria-hidden="true"><path d="M8 5.14v13.72a1 1 0 0 0 1.52.85l11.1-6.86a1 1 0 0 0 0-1.7L9.52 4.29A1 1 0 0 0 8 5.14Z" /></svg>
            </span>
          </button>
        )}
      </div>
    </section>
  );
}
