"use client";

import { createContext, useContext } from "react";
import type { Me, TenantMembership } from "@/lib/api";

export type PortalState = {
  me: Me | null;
  tenant: TenantMembership | null;
  userEmail: string;
  refresh: () => Promise<void>;
};

export const PortalContext = createContext<PortalState | null>(null);

export function usePortal(): PortalState {
  const value = useContext(PortalContext);
  if (!value) throw new Error("usePortal must be used inside PortalShell");
  return value;
}
