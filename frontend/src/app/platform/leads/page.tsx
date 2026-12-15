"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type PlatformLead } from "@/lib/api";

export default function LeadsPage() {
  const [leads, setLeads] = useState<PlatformLead[]>([]); const [error, setError] = useState("");
  const load = useCallback(async () => { try { setLeads(await api.platformLeads()); } catch (e) { setError(e instanceof Error ? e.message : "Falha ao carregar leads."); } }, []);
  // Load leads after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  async function change(id: string, status: PlatformLead["status"]) { await api.updatePlatformLead(id, status); await load(); }
  return <><p className="text-xs font-bold uppercase tracking-widest text-blue-700">Administração global</p><h1 className="mt-2 text-3xl font-semibold">Leads recebidos</h1><p className="mt-2 text-sm text-slate-500">Contatos enviados pela vitrine institucional.</p>{error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}<div className="mt-6 overflow-x-auto rounded-2xl border border-slate-200 bg-white p-4"><table className="w-full min-w-[900px] text-left text-sm"><thead><tr className="border-b text-xs text-slate-500"><th className="p-3">Contato</th><th className="p-3">Negócio</th><th className="p-3">Local</th><th className="p-3">Interesses</th><th className="p-3">Status</th><th className="p-3">WhatsApp</th></tr></thead><tbody>{leads.map((lead) => <tr key={lead.id} className="border-b border-slate-100"><td className="p-3">{lead.contact_name}<br/><a className="text-xs text-blue-700" href={`mailto:${lead.email}`}>{lead.email}</a></td><td className="p-3">{lead.business_name}<br/><span className="text-xs text-slate-500">{lead.establishment_type} · {lead.employee_count} pessoa(s)</span></td><td className="p-3">{lead.city_state}</td><td className="p-3 text-xs">{lead.interests.join(", ")}</td><td className="p-3"><select aria-label={`Status ${lead.business_name}`} value={lead.status} onChange={(e) => void change(lead.id, e.target.value as PlatformLead["status"])} className="rounded-lg border px-2 py-1">{["NEW", "CONTACTED", "QUALIFIED", "DISMISSED"].map((s) => <option key={s}>{s}</option>)}</select></td><td className="p-3"><a target="_blank" rel="noreferrer" className="font-semibold text-green-700" href={`https://wa.me/${lead.phone_e164.replace(/\D/g, "")}`}>Abrir WhatsApp</a></td></tr>)}</tbody></table>{leads.length === 0 && <p className="p-8 text-center text-sm text-slate-500">Nenhum lead encontrado.</p>}</div></>;
}
