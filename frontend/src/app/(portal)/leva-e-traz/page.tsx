"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type PickupDelivery } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { InlineError, LoadingRows, PageTitle, Panel, StatusPill } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

export default function PickupPage() {
  const { tenant } = usePortal(); const [rows, setRows] = useState<PickupDelivery[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState("");
  const load = useCallback(async () => { if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pickup_delivery !== true) return; try { setRows(await api.pickups(tenant.tenant_id)); setError(""); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar as entregas."); } finally { setLoading(false); } }, [tenant]);
  // Fetching is an external sync; load updates state only after the API promise settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  if (!tenant || tenant.vertical_type !== "PETSHOP" || tenant.enabled_modules.pickup_delivery !== true) return <><PageTitle eyebrow="Logística essencial" title="Leva e traz" /><Panel title="Módulo indisponível"><p className="text-sm text-slate-600">Leva e traz não está habilitado para este estabelecimento.</p></Panel></>;
  return <><PageTitle eyebrow="Logística essencial" title="Leva e traz" description="Acompanhe as coletas e entregas vinculadas à agenda." />{error && <div className="mb-5"><InlineError message={error} /></div>}<Panel title="Entregas" subtitle={`${rows.length} registro(s)`}>{loading ? <LoadingRows /> : rows.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Nenhuma coleta ou entrega cadastrada.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left"><thead><tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400"><th className="pb-3 font-semibold">Endereço</th><th className="pb-3 font-semibold">Retirada prevista</th><th className="pb-3 font-semibold">Entrega prevista</th><th className="pb-3 font-semibold">Situação</th><th className="pb-3 font-semibold">Observações</th></tr></thead><tbody>{rows.map((row) => <tr key={row.id} className="border-b border-slate-50 last:border-0"><td className="py-4 text-sm font-medium">{row.address_line}</td><td className="py-4 text-sm text-slate-600">{formatDateTime(row.planned_pickup_at, tenant?.timezone)}</td><td className="py-4 text-sm text-slate-600">{formatDateTime(row.planned_delivery_at, tenant?.timezone)}</td><td className="py-4"><StatusPill value={row.status} /></td><td className="py-4 text-sm text-slate-500">{row.notes || "—"}</td></tr>)}</tbody></table></div>}</Panel></>;
}
