import { redirect } from "next/navigation";

// The breed guide became "Guia de Pets" (breed x service matrix).
export default function LegacyBreedsRedirect() {
  redirect("/guia-de-pets");
}
