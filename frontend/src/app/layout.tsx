import type { Metadata } from "next";
import { ThemeInitializer } from "@/components/theme-initializer";
import "./globals.css";

const themeBootstrapScript = `try{if(window.localStorage.getItem("zuxoia.theme")==="dark"){document.documentElement.classList.add("dark")}}catch(e){}`;

export const metadata: Metadata = {
  title: { default: "ZuxoIA", template: "%s | ZuxoIA" },
  description: "Agenda, clientes e atendimento do seu estabelecimento em um só lugar.",
  icons: { icon: "/icon.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" suppressHydrationWarning>
    <head><script dangerouslySetInnerHTML={{ __html: themeBootstrapScript }} /></head>
    <body><ThemeInitializer />{children}</body>
  </html>;
}
