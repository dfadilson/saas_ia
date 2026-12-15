import { redirect } from "next/navigation";
import { PortalShell } from "@/components/portal-shell";
import { createClient } from "@/lib/supabase/server";

export default async function PortalLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const supabase = await createClient();
  const { data, error } = await supabase.auth.getClaims();
  if (error || !data?.claims?.sub) redirect("/login");
  return <PortalShell>{children}</PortalShell>;
}
