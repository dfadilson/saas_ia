"use client";

import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { api, type ChatMessage, type Conversation } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, StatusPill } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

// The inbox is sized to the visible viewport so only the conversation list and the message area scroll,
// keeping the header and the reply box on screen. 76px is the sticky top bar; 3rem/4rem is the vertical
// padding of <main> (mobile / sm and up); the last term is the page title block, hidden on mobile while a chat is open.
const FRAME_LIST = "h-[calc(100dvh_-_76px_-_3rem_-_9rem)] sm:h-[calc(100dvh_-_76px_-_4rem_-_9rem)]";
const FRAME_CHAT = "h-[calc(100dvh_-_76px_-_3rem)] sm:h-[calc(100dvh_-_76px_-_4rem)]";
const FRAME_DESKTOP = "lg:h-[calc(100dvh_-_76px_-_4rem_-_8rem)] lg:min-h-[480px]";

export default function WhatsAppPage() {
  return <Suspense fallback={<div className="grid min-h-[45vh] place-items-center"><LoadingRows label="Carregando conversas..." /></div>}><WhatsAppContent /></Suspense>;
}

function WhatsAppContent() {
  const { tenant } = usePortal();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const selected = searchParams.get("chat") ?? "";
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [messagesFor, setMessagesFor] = useState("");
  const [filter, setFilter] = useState("ALL");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const messagesRef = useRef<HTMLDivElement>(null);

  function chatUrl(chatId?: string) {
    const params = new URLSearchParams(searchParams.toString());
    if (chatId) params.set("chat", chatId);
    else params.delete("chat");
    const query = params.toString();
    return query ? `${pathname}?${query}` : pathname;
  }

  const loadConversations = useCallback(async () => {
    if (!tenant) return;
    try {
      const data = await api.conversations(tenant.tenant_id, filter === "ALL" ? undefined : filter);
      setConversations(data);
      setError("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar as conversas."); }
    finally { setLoading(false); }
  }, [tenant, filter]);

  // Fetching is an external sync; state changes happen after the API response arrives.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void loadConversations(); }, [loadConversations]);
  useEffect(() => {
    if (!tenant || !selected) return;
    let active = true;
    api.messages(tenant.tenant_id, selected).then((data) => { if (active) { setMessages(data); setMessagesFor(selected); setError(""); } }).catch((cause: unknown) => { if (active) { setMessagesFor(selected); setError(cause instanceof Error ? cause.message : "Não foi possível carregar as mensagens."); } });
    return () => { active = false; };
  }, [tenant, selected]);
  // Keep the newest message in view when a conversation opens or a message arrives.
  useEffect(() => {
    const area = messagesRef.current;
    if (area) area.scrollTop = area.scrollHeight;
  }, [messages, messagesFor]);

  const current = conversations.find((item) => item.id === selected) ?? null;

  function changeFilter(value: string) {
    setFilter(value);
    router.replace(chatUrl(), { scroll: false });
  }

  function openConversation(chatId: string) {
    router.push(chatUrl(chatId), { scroll: false });
  }

  function closeConversation() {
    router.replace(chatUrl(), { scroll: false });
  }

  async function changeMode(action: "handoff" | "resume") {
    if (!tenant || !current) return;
    setBusy(true); setError("");
    try {
      if (action === "handoff") await api.handoff(tenant.tenant_id, current.id);
      else await api.resumeAi(tenant.tenant_id, current.id);
      await loadConversations();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível atualizar o atendimento."); }
    finally { setBusy(false); }
  }

  async function sendReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenant || !current || !text.trim()) return;
    setBusy(true); setError("");
    try {
      await api.reply(tenant.tenant_id, current.id, text.trim());
      setText("");
      setMessages(await api.messages(tenant.tenant_id, current.id));
      setMessagesFor(current.id);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível enviar a resposta."); }
    finally { setBusy(false); }
  }

  const initial = (conversation: Conversation) => (conversation.customer_name || conversation.remote_phone_e164).trim().slice(0, 1).toUpperCase();

  return <>
    <div className={selected ? "hidden lg:block" : ""}>
      <PageTitle eyebrow="Atendimento ao cliente" title="WhatsApp" description="Acompanhe as conversas atendidas pela IA e assuma quando a equipe precisar intervir." />
    </div>
    {error && <div className="mb-4"><InlineError message={error} /></div>}
    <div className={`grid min-h-[420px] grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,1fr)] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_2px_8px_rgba(15,23,42,.025)] lg:grid-cols-[320px_minmax(0,1fr)] ${selected ? FRAME_CHAT : FRAME_LIST} ${FRAME_DESKTOP}`}>
      <aside className={`${selected ? "hidden lg:flex" : "flex"} min-h-0 flex-col border-r border-slate-100`}>
        <div className="shrink-0 border-b border-slate-100 p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Conversas</h2>
            <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] text-slate-500">{conversations.length}</span>
          </div>
          <div className="mt-4 flex rounded-lg bg-slate-100 p-1">
            {[["ALL", "Todas"], ["HUMAN_HANDOFF", "Equipe"], ["AI_ACTIVE", "IA"]].map(([value, label]) => <button key={value} onClick={() => changeFilter(value)} className={`flex-1 rounded-md px-2 py-2.5 text-xs font-semibold lg:py-2 lg:text-[11px] ${filter === value ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"}`}>{label}</button>)}
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {loading ? <div className="p-4"><LoadingRows /></div> : conversations.length === 0 ? <div className="p-7 text-center text-xs leading-5 text-slate-500">Nenhuma conversa neste filtro.</div> : conversations.map((conversation) => <button key={conversation.id} onClick={() => openConversation(conversation.id)} className={`flex w-full items-start gap-3 border-b border-slate-50 p-4 text-left hover:bg-slate-50 ${selected === conversation.id ? "bg-blue-50/60" : ""}`}>
            <span className="grid size-10 shrink-0 place-items-center rounded-full bg-blue-100 text-xs font-bold text-blue-800">{initial(conversation)}</span>
            <span className="min-w-0 flex-1">
              <span className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-semibold text-slate-800">{conversation.customer_name || conversation.remote_phone_e164}</span>
                <span className="shrink-0 text-[10px] text-slate-400">{formatDateTime(conversation.updated_at, tenant?.timezone)}</span>
              </span>
              <span className="mt-0.5 block truncate text-[11px] text-slate-500">{conversation.pet_name ? `Pet: ${conversation.pet_name}` : conversation.remote_phone_e164}</span>
              <span className="mt-1 block"><StatusPill value={conversation.mode} /></span>
            </span>
          </button>)}
        </div>
      </aside>
      <section className={`${selected ? "flex" : "hidden lg:flex"} min-h-0 min-w-0 flex-col`}>
        {current ? <>
          <div className="shrink-0 border-b border-slate-100 px-3 py-3 sm:px-6 sm:py-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-3">
              <div className="flex min-w-0 flex-1 items-center gap-3">
                <button onClick={closeConversation} aria-label="Voltar para conversas" title="Voltar para conversas" className="grid size-10 shrink-0 place-items-center rounded-lg border border-slate-200 text-base font-semibold text-slate-600 lg:hidden">←</button>
                <span className="grid size-10 shrink-0 place-items-center rounded-full bg-blue-100 text-xs font-bold text-blue-800">{initial(current)}</span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold">{current.customer_name || current.remote_phone_e164}</p>
                  <p className="truncate text-[11px] text-slate-500">{current.pet_name ? `Pet: ${current.pet_name} · ` : ""}{current.remote_phone_e164}</p>
                </div>
              </div>
              <div className="flex w-full items-center justify-between gap-2 sm:w-auto sm:justify-end">
                <StatusPill value={current.mode} />
                {current.mode === "AI_ACTIVE" ? <button disabled={busy} onClick={() => void changeMode("handoff")} className="shrink-0 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-60">Assumir conversa</button> : current.mode === "HUMAN_HANDOFF" ? <button disabled={busy} onClick={() => void changeMode("resume")} className="shrink-0 rounded-lg bg-blue-700 px-3 py-2.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-60">Reativar IA</button> : null}
              </div>
            </div>
          </div>
          <div ref={messagesRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain bg-[#f8faf9] p-4 sm:p-6">
            {messagesFor !== selected ? <LoadingRows label="Carregando mensagens..." /> : messages.length === 0 ? <p className="py-16 text-center text-sm text-slate-400">Nenhuma mensagem registrada.</p> : messages.map((message) => <div key={message.id} className={`flex ${message.direction === "OUTBOUND" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[85%] rounded-2xl px-4 py-3 shadow-sm sm:max-w-[72%] ${message.direction === "OUTBOUND" ? "rounded-br-md bg-blue-800 text-white" : "rounded-bl-md border border-slate-100 bg-white text-slate-800"}`}>
                <p className="whitespace-pre-wrap text-sm leading-6 [overflow-wrap:anywhere]">{message.content}</p>
                <p className={`mt-1.5 text-right text-[10px] ${message.direction === "OUTBOUND" ? "text-blue-100/75" : "text-slate-400"}`}>{message.sender_type === "AI_AGENT" ? "Assistente IA · " : message.sender_type === "HUMAN_AGENT" ? "Equipe · " : ""}{formatDateTime(message.created_at, tenant?.timezone)}</p>
              </div>
            </div>)}
          </div>
          {current.mode === "HUMAN_HANDOFF" && <form onSubmit={sendReply} className="flex shrink-0 gap-2 border-t border-slate-100 p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:p-5"><input value={text} onChange={(event) => setText(event.target.value)} maxLength={4000} placeholder="Escreva uma resposta para o cliente..." className="min-w-0 flex-1 rounded-xl border border-slate-200 px-4 py-3 text-base outline-none focus:border-blue-700 sm:text-sm" /><button disabled={busy || !text.trim()} className="shrink-0 rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">Enviar</button></form>}
          {current.mode === "AI_ACTIVE" && <div className="shrink-0 border-t border-slate-100 bg-white px-5 py-4 text-center text-xs text-slate-500">A IA está conduzindo esta conversa. Assuma o atendimento para enviar uma mensagem manual.</div>}
        </> : <div className="grid flex-1 place-items-center p-8 text-center"><div>{selected && <button onClick={closeConversation} aria-label="Voltar para conversas" className="mx-auto mb-4 flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2.5 text-xs font-semibold text-slate-600 lg:hidden">← Conversas</button>}<span className="text-4xl text-blue-700">◉</span><p className="mt-3 text-sm font-semibold text-slate-800">Escolha uma conversa</p><p className="mt-1 text-xs text-slate-500">O histórico e as ações aparecem aqui.</p></div></div>}
      </section>
    </div>
  </>;
}
