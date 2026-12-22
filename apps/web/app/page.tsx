import type { Metadata } from "next";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { Landing } from "@/components/landing/Landing";
import { hasMerchantSession } from "@/lib/bff";
import { LANDING_COPY } from "@/lib/landing-copy";
import { LANG_COOKIE, parseLang } from "@/lib/ui-prefs";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "BizPilot · AI business team for Bangladeshi shops",
  description: "18 AI agents that read your stock, sales and invoices, answer in English, বাংলা or Banglish, and ask before they change anything.",
  robots: { index: true, follow: true },
  openGraph: {
    type: "website",
    siteName: "BizPilot",
    title: "BizPilot · Your shop’s AI team. You stay in charge.",
    description: "AI proposes, you approve. Stock, invoices, bKash/Nagad pay links and marketing drafts in English, বাংলা or Banglish.",
  },
};

/** Signed-in visitors go to their dashboard; everyone else sees the public landing page. */
export default async function Home() {
  if (await hasMerchantSession()) redirect("/dashboard");
  const lang = parseLang((await cookies()).get(LANG_COOKIE)?.value);
  return <Landing lang={lang} copy={LANDING_COPY[lang]} />;
}
