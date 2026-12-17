"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type WhatsAppChannelStatus } from "@/lib/api";
import { Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

const STATUS_LABEL = { CONNECTED: "Conectado", CONNECTING: "Aguardando leitura do QR Code", DISCONNECTED: "Desconectado" } as const;
const STATUS_STYLE = { CONNECTED: "bg-blue-50 text-blue-900", CONNECTING: "bg-amber-50 text-amber-900", DISCONNECTED: "bg-slate-100 text-slate-600" } as const;
const STATUS_POLL_MS = 3000;
const QR_REFRESH_MS = 25000; // the pairing QR code expires quickly

// Only TENANT_ADMIN and MANAGER can manage the connection; the backend enforces the same rule (and MFA for admins).
export function WhatsAppConnectionPanel() {
  const { tenant } = usePortal();
  const tenantId = tenant?.tenant_id ?? "";
  const allowed = tenant?.role === "TENANT_ADMIN" || tenant?.role === "MANAGER";
  const [channel, setChannel] = useState<WhatsAppChannelStatus | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [pairing, setPairing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [error, setError] = useState("");
  const qrTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPairing = useCallback(() => {
    setPairing(false);
    setQr(null);
  }, []);

  const requestQr = useCallback(async () => {
    const result = await api.connectWhatsapp(tenantId);
    setChannel(result);
    if (result.status === "CONNECTED") stopPairing();
    else setQr(result.qr_code);
  }, [tenantId, stopPairing]);

  useEffect(() => {
    if (!allowed || !tenantId) return;
    let active = true;
    api.whatsappChannel(tenantId)
      .then((result) => { if (active) setChannel(result); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Não foi possível consultar o WhatsApp."); });
    return () => { active = false; };
  }, [allowed, tenantId]);

  // While the QR code is on screen: poll the status and renew the QR before it expires.
  useEffect(() => {
    if (!pairing || !tenantId) return;
    let active = true;
    const poll = setInterval(() => {
      api.whatsappChannel(tenantId)
        .then((result) => {
          if (!active) return;
          setChannel(result);
          if (result.status === "CONNECTED") stopPairing();
        })
        .catch(() => undefined);
    }, STATUS_POLL_MS);
    qrTimer.current = setInterval(() => {
      requestQr().catch(() => undefined);
    }, QR_REFRESH_MS);
    return () => {
      active = false;
      clearInterval(poll);
      if (qrTimer.current) clearInterval(qrTimer.current);
    };
  }, [pairing, tenantId, requestQr, stopPairing]);

  async function connect() {
    setBusy(true);
    setError("");
    try {
      await requestQr();
      setPairing(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Não foi possível gerar o QR Code.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    try {
      setChannel(await api.disconnectWhatsapp(tenantId));
      stopPairing();
      setConfirmDisconnect(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Não foi possível desconectar.");
    } finally {
      setBusy(false);
    }
  }

  if (!allowed) return null;
  const status = channel?.status ?? "DISCONNECTED";

  return (
    <Panel title="Conexão do WhatsApp" subtitle="Número usado pela IA e pela equipe para atender seus clientes">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${STATUS_STYLE[status]}`}>{STATUS_LABEL[status]}</span>
        {status === "CONNECTED" && !confirmDisconnect && (
          <button disabled={busy} onClick={() => setConfirmDisconnect(true)} className="rounded-lg border border-slate-200 px-3 py-2.5 text-xs font-semibold text-slate-700 disabled:opacity-60">Desconectar</button>
        )}
        {status !== "CONNECTED" && !pairing && (
          <button disabled={busy || !channel} onClick={() => void connect()} className="rounded-xl bg-blue-800 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">
            {busy ? "Gerando QR Code..." : "Conectar WhatsApp"}
          </button>
        )}
      </div>

      {channel && !channel.provider_reachable && (
        <p role="status" className="mt-4 rounded-lg bg-amber-50 p-3 text-xs leading-5 text-amber-900">Não foi possível confirmar o estado agora. Exibindo o último status conhecido.</p>
      )}

      {channel?.send_paused && (
        <p role="alert" className="mt-4 rounded-lg bg-rose-50 p-3 text-xs leading-5 text-rose-800">
          O envio de mensagens está pausado por segurança{channel.send_paused_reason === "disconnect_401" ? " porque o WhatsApp encerrou a sessão deste número. Reconecte o número com o QR Code" : ". Fale com o suporte da ZuxoIA para liberar"}. Enquanto isso, a IA não responde e as conversas ficam com a equipe.
        </p>
      )}

      {confirmDisconnect && (
        <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4">
          <p className="text-sm font-semibold text-rose-800">Desconectar o WhatsApp?</p>
          <p className="mt-1 text-xs leading-5 text-rose-700">A IA e a equipe deixam de receber e enviar mensagens até você conectar novamente. As conversas continuam salvas.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button disabled={busy} onClick={() => void disconnect()} className="rounded-lg bg-rose-700 px-3 py-2.5 text-xs font-semibold text-white disabled:opacity-60">{busy ? "Desconectando..." : "Desconectar"}</button>
            <button disabled={busy} onClick={() => setConfirmDisconnect(false)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700">Cancelar</button>
          </div>
        </div>
      )}

      {pairing && status !== "CONNECTED" && (
        <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <ol className="mb-4 list-decimal space-y-1 pl-5 text-xs leading-5 text-slate-600">
            <li>Abra o WhatsApp no celular do estabelecimento.</li>
            <li>Toque em <strong>Aparelhos conectados</strong> e depois em <strong>Conectar um aparelho</strong>.</li>
            <li>Aponte a câmera para o QR Code abaixo.</li>
          </ol>
          {qr ? (
            <img src={qr} alt="QR Code para conectar o WhatsApp" width={256} height={256} className="mx-auto size-64 max-w-full rounded-lg border bg-white p-2" />
          ) : (
            <p className="rounded-lg bg-white p-6 text-center text-xs text-slate-500">Gerando um novo QR Code...</p>
          )}
          <p className="mt-3 text-center text-[11px] text-slate-500">O QR Code é renovado automaticamente. A tela atualiza sozinha quando o celular conectar.</p>
          <button onClick={stopPairing} className="mx-auto mt-3 block rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700">Cancelar</button>
        </div>
      )}

      {error && <p role="alert" className="mt-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
    </Panel>
  );
}
