"use client";

import { useEffect, useState } from "react";

const slides = [
  {
    title: "Mais tempo para cuidar do que importa.",
    body: "Organize a agenda, acompanhe os clientes e mantenha cada conversa em boas mãos.",
  },
  {
    title: "Atendimento inteligente 24h no WhatsApp.",
    body: "A IA consulta horários livres e preços reais do estabelecimento e agenda direto no sistema.",
  },
  {
    title: "Operação adaptada ao seu negócio.",
    body: "Painel sob medida para cada segmento, com acesso individual para a equipe no celular.",
  },
];

const AUTO_ADVANCE_MS = 6000;

export function LoginShowcase() {
  const [active, setActive] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const paused = hovered || focused;

  useEffect(() => {
    if (paused) return;
    const timer = window.setTimeout(() => {
      setActive((current) => (current + 1) % slides.length);
    }, AUTO_ADVANCE_MS);
    return () => window.clearTimeout(timer);
  }, [active, paused]);

  const slide = slides[active];

  return (
    <div
      className="relative max-w-lg"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      <div aria-live="polite" aria-atomic="true" className="min-h-[190px] sm:min-h-[176px]">
        <h1 className="text-4xl font-semibold leading-[1.12] tracking-tight text-white sm:text-5xl">{slide.title}</h1>
        <p className="mt-5 max-w-md text-base leading-7 text-blue-100/75">{slide.body}</p>
      </div>
      <div className="mt-10 flex items-center gap-2" role="group" aria-label="Benefícios da plataforma">
        {slides.map((item, index) => {
          const isActive = index === active;
          return (
            <button
              key={item.title}
              type="button"
              aria-label={`Mostrar benefício ${index + 1}: ${item.title}`}
              aria-current={isActive ? "true" : undefined}
              onClick={() => setActive(index)}
              className={`h-2 rounded-full transition-all ${isActive ? "w-7 bg-blue-300" : "w-2 bg-white/30 hover:bg-white/50"}`}
            />
          );
        })}
      </div>
    </div>
  );
}
