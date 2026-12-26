import type { Metadata, Viewport } from "next";
import { Hind_Siliguri, Inter } from "next/font/google";
import { cookies } from "next/headers";
import type { ReactNode } from "react";

import { ToastProvider } from "@/components/ui/Toast";
import { SIDEBAR_COOKIE, THEME_COOKIE, parseSidebar, parseTheme } from "@/lib/ui-prefs";

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/components.css";
import "./styles/pages.css";
import "./styles/revenue.css";
import "./styles/widget.css";
import "./styles/dashboard.css";
import "./styles/chat.css";
import "./styles/command.css";
import "./styles/landing.css";

// Fonts are downloaded at build time and served from this site, so the CSP keeps font-src 'self'.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const bangla = Hind_Siliguri({ subsets: ["bengali", "latin"], weight: ["400", "500", "600", "700"], variable: "--font-bangla", display: "swap" });

export const metadata: Metadata = {
  title: "BizPilot · AI business team",
  description: "AI agents that run your shop's numbers in English and বাংলা, and ask before they change anything.",
  // App, pay and invite pages are private; only the landing page (app/page.tsx) opts back in.
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6f8f7" },
    { media: "(prefers-color-scheme: dark)", color: "#0b1210" },
  ],
};

export default async function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  const store = await cookies();
  const theme = parseTheme(store.get(THEME_COOKIE)?.value);
  const sidebar = parseSidebar(store.get(SIDEBAR_COOKIE)?.value);
  return (
    <html lang="en" className={`${inter.variable} ${bangla.variable}`} data-theme={theme === "system" ? undefined : theme} data-sidebar={sidebar}>
      <body><ToastProvider>{children}</ToastProvider></body>
    </html>
  );
}
