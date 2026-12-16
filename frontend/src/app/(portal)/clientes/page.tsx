"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Customer, type Pet, type TenantBreed } from "@/lib/api";
import { InlineError, LoadingRows, PageTitle, Panel } from "@/components/page-title";
import { usePortal } from "@/components/portal-context";

export default function CustomersPage() {
  const { tenant } = usePortal();
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [pets, setPets] = useState<Pet[]>([]);
  const [breeds, setBreeds] = useState<TenantBreed[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const [petOwner, setPetOwner] = useState<Customer | null>(null);
  const [addressOwner, setAddressOwner] = useState<Customer | null>(null);
  const canCreate = tenant ? ["TENANT_ADMIN", "MANAGER", "RECEPTIONIST"].includes(tenant.role) : false;
  const hasPetModule = tenant?.vertical_type === "PETSHOP" && tenant.enabled_modules.pets === true;
  const load = useCallback(async () => {
    if (!tenant) return;
    try {
      const [customerRows, petRows, breedRows] = await Promise.all([api.customers(tenant.tenant_id), tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pets ? api.pets(tenant.tenant_id) : Promise.resolve([] as Pet[]), tenant.vertical_type === "PETSHOP" && tenant.enabled_modules.pets ? api.breeds(tenant.tenant_id) : Promise.resolve([] as TenantBreed[])]);
      setCustomers(customerRows); setPets(petRows); setBreeds(breedRows); setError("");
    }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível carregar os clientes."); }
    finally { setLoading(false); }
  }, [tenant]);
  // Fetching is an external sync; load updates state only after the API promise settles.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void load(); }, [load]);
  return <>
    <PageTitle eyebrow="Relacionamento" title={hasPetModule ? "Clientes e pets" : "Clientes"} description="Consulte os clientes vinculados ao seu estabelecimento." action={canCreate ? <button onClick={() => setOpen(true)} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white">＋ Novo cliente</button> : undefined} />
    {error && <div className="mb-5"><InlineError message={error} /></div>}
    <Panel title="Clientes cadastrados" subtitle={`${customers.length} cadastro(s)`}>
      {loading ? <LoadingRows /> : customers.length === 0 ? <p className="py-10 text-center text-sm text-slate-500">Ainda não há clientes cadastrados.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left"><thead><tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400"><th className="pb-3 font-semibold">Cliente</th><th className="pb-3 font-semibold">Telefone</th>{hasPetModule && <th className="pb-3 font-semibold">Endereço</th>}<th className="pb-3 font-semibold">Observações</th>{hasPetModule && <th />}</tr></thead><tbody>{customers.map((customer) => <tr key={customer.id} className="border-b border-slate-50 last:border-0"><td className="py-4"><span className="flex items-center gap-3"><span className="grid size-9 place-items-center rounded-full bg-blue-50 text-xs font-bold text-blue-800">{customer.full_name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase()}</span><span className="min-w-0"><span className="block text-sm font-semibold text-slate-800">{customer.full_name}</span>{hasPetModule && <PetChips pets={pets.filter((pet) => pet.customer_id === customer.id)} breeds={breeds} />}</span></span></td><td className="py-4 text-sm text-slate-600">{customer.phone_e164}</td>{hasPetModule && <td className="max-w-xs py-4 text-sm text-slate-600"><span className="block truncate" title={customer.address_line ?? undefined}>{customer.address_line || "—"}</span>{canCreate && <button onClick={() => setAddressOwner(customer)} className="mt-0.5 text-xs font-semibold text-blue-800">{customer.address_line ? "Editar endereço" : "＋ Endereço"}</button>}</td>}<td className="max-w-xs truncate py-4 text-sm text-slate-500">{customer.notes || "—"}</td>{hasPetModule && <td className="py-4 text-right">{canCreate && <button onClick={() => setPetOwner(customer)} className="text-xs font-semibold text-blue-800">＋ Pet</button>}</td>}</tr>)}</tbody></table></div>}
    </Panel>
    {addressOwner && tenant && <AddressDialog tenantId={tenant.tenant_id} customer={addressOwner} onClose={() => setAddressOwner(null)} onSaved={() => { setAddressOwner(null); void load(); }} />}
    {open && tenant && <CustomerDialog tenantId={tenant.tenant_id} withAddress={hasPetModule} onClose={() => setOpen(false)} onCreated={() => { setOpen(false); void load(); }} />}
    {petOwner && tenant && hasPetModule && <PetDialog tenantId={tenant.tenant_id} owner={petOwner} breeds={breeds.filter((breed) => breed.is_active)} onClose={() => setPetOwner(null)} onCreated={() => { setPetOwner(null); void load(); }} />}
  </>;
}

const sizeLabel: Record<string, string> = { SMALL: "Pequeno", MEDIUM: "Médio", LARGE: "Grande", GIANT: "Gigante" };

// Pets are always shown under their tutor, so none looks unlinked.
function PetChips({ pets, breeds }: { pets: Pet[]; breeds: TenantBreed[] }) {
  if (pets.length === 0) return <span className="mt-1 block text-xs text-slate-400">Nenhum pet vinculado</span>;
  const names = pets.map((pet) => pet.name.trim().toLowerCase());
  return <span className="mt-1.5 flex flex-wrap gap-1.5">{pets.map((pet, index) => {
    const breed = breeds.find((item) => item.id === pet.breed_id)?.name ?? pet.breed ?? "Raça não informada";
    const duplicated = names.filter((name) => name === names[index]).length > 1;
    return <span key={pet.id} className={`rounded-lg px-2 py-1 text-[11px] ${duplicated ? "bg-amber-50 text-amber-900" : "bg-slate-50 text-slate-600"}`}><span className="font-semibold text-slate-800">{pet.name}</span> · {breed} · {pet.size ? sizeLabel[pet.size] ?? pet.size : "Porte não informado"}{duplicated && " · nome repetido"}</span>;
  })}</span>;
}

function PetDialog({ tenantId, owner, breeds, onClose, onCreated }: { tenantId: string; owner: Customer; breeds: TenantBreed[]; onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState(""); const [species, setSpecies] = useState("DOG"); const [breedId, setBreedId] = useState(""); const [size, setSize] = useState(""); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  const selected = breeds.find((breed) => breed.id === breedId);
  const sizes = ["SMALL", "MEDIUM", "LARGE", "GIANT"];
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-3 text-sm outline-none focus:border-blue-700";
  async function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); setBusy(true); setError(""); try { await api.createPet(tenantId, { customer_id: owner.id, name: name.trim(), species, breed: selected?.name ?? null, breed_id: breedId || null, size: size || selected?.default_size || null }); onCreated(); } catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o pet."); } finally { setBusy(false); } }
  return <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"><section role="dialog" aria-modal="true" className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"><div className="mb-5 flex justify-between"><div><h2 className="text-lg font-semibold">Novo pet</h2><p className="mt-1 text-xs text-slate-500">Tutor: {owner.full_name}</p></div><button aria-label="Fechar" onClick={onClose}>×</button></div><form onSubmit={submit} className="space-y-4"><label className="block text-xs font-semibold">Nome<input required maxLength={120} className={field} value={name} onChange={(event) => setName(event.target.value)} /></label><label className="block text-xs font-semibold">Espécie<select className={field} value={species} onChange={(event) => { setSpecies(event.target.value); setBreedId(""); }}><option value="DOG">Cão</option><option value="CAT">Gato</option><option value="OTHER">Outro</option></select></label><label className="block text-xs font-semibold">Raça<select className={field} value={breedId} onChange={(event) => { setBreedId(event.target.value); const breed = breeds.find((item) => item.id === event.target.value); if (breed) setSize(breed.default_size); }}><option value="">Sem raça definida</option>{breeds.filter((breed) => breed.species === species || breed.species === "OTHER").map((breed) => <option key={breed.id} value={breed.id}>{breed.name} · sugestão {breed.default_size}</option>)}</select></label><label className="block text-xs font-semibold">Porte (ajustável)<select className={field} value={size || selected?.default_size || ""} onChange={(event) => setSize(event.target.value)}><option value="">Não informado</option>{sizes.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>{error && <InlineError message={error} />}<div className="flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-xl border px-4 py-2.5 text-sm">Cancelar</button><button disabled={busy} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white">{busy ? "Salvando..." : "Cadastrar pet"}</button></div></form></section></div>;
}

function AddressDialog({ tenantId, customer, onClose, onSaved }: { tenantId: string; customer: Customer; onClose: () => void; onSaved: () => void }) {
  const [address, setAddress] = useState(customer.address_line ?? ""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try { await api.updateCustomerAddress(tenantId, customer.id, address.trim() || null); onSaved(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível salvar o endereço."); }
    finally { setBusy(false); }
  }
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-3 text-sm outline-none focus:border-blue-700";
  return <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"><section role="dialog" aria-modal="true" className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"><div className="mb-5 flex justify-between"><div><h2 className="text-lg font-semibold">Endereço do cliente</h2><p className="mt-1 text-xs text-slate-500">{customer.full_name} · usado no leva e traz. A IA confirma com o cliente se continua o mesmo.</p></div><button aria-label="Fechar" onClick={onClose}>×</button></div><form onSubmit={submit} className="space-y-4"><label className="block text-xs font-semibold">Endereço completo<textarea minLength={5} maxLength={500} rows={3} className={field} placeholder="Rua, número, bloco/apartamento, bairro, referência" value={address} onChange={(event) => setAddress(event.target.value)} /></label>{error && <InlineError message={error} />}<div className="flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-xl border px-4 py-2.5 text-sm">Cancelar</button><button disabled={busy} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Salvar endereço"}</button></div></form></section></div>;
}

function CustomerDialog({ tenantId, withAddress, onClose, onCreated }: { tenantId: string; withAddress: boolean; onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState(""); const [phone, setPhone] = useState(""); const [notes, setNotes] = useState(""); const [address, setAddress] = useState(""); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try { await api.createCustomer(tenantId, { full_name: name.trim(), phone_e164: phone.trim(), notes: notes.trim() || null, address_line: address.trim() || null }); onCreated(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Não foi possível cadastrar o cliente."); }
    finally { setBusy(false); }
  }
  const field = "mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-3 text-sm outline-none focus:border-blue-700";
  return <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/40 p-4"><section role="dialog" aria-modal="true" className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"><div className="mb-5 flex justify-between"><div><h2 className="text-lg font-semibold">Novo cliente</h2><p className="mt-1 text-xs text-slate-500">O cadastro não registra consentimento automaticamente.</p></div><button aria-label="Fechar" onClick={onClose}>×</button></div><form onSubmit={submit} className="space-y-4"><label className="block text-xs font-semibold">Nome completo<input required maxLength={200} className={field} value={name} onChange={(event) => setName(event.target.value)} /></label><label className="block text-xs font-semibold">Telefone em formato internacional<input required pattern="\+[1-9][0-9]{7,14}" className={field} placeholder="+5511999990000" value={phone} onChange={(event) => setPhone(event.target.value)} /></label>{withAddress && <label className="block text-xs font-semibold">Endereço (leva e traz)<textarea minLength={5} maxLength={500} rows={2} className={field} placeholder="Rua, número, bloco/apartamento, bairro" value={address} onChange={(event) => setAddress(event.target.value)} /></label>}<label className="block text-xs font-semibold">Observações<textarea maxLength={4000} rows={3} className={field} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>{error && <InlineError message={error} />}<div className="flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-xl border px-4 py-2.5 text-sm">Cancelar</button><button disabled={busy} className="rounded-xl bg-blue-800 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Salvando..." : "Cadastrar cliente"}</button></div></form></section></div>;
}
