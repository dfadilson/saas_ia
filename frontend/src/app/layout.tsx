import type { Metadata } from "next";
import { ThemeInitializer } from "@/components/theme-initializer";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "ZuxoIA", template: "%s | ZuxoIA" },
  description: "Agenda, clientes e atendimento do seu estabelecimento em um só lugar.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" suppressHydrationWarning><body><ThemeInitializer />{children}</body></html>;
}
