import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { CustomerNotice } from "@/components/customer/CustomerFrame";
import { CustomerShopPage } from "@/components/customer/CustomerShopPage";
import { loadMyShop } from "@/lib/bff";
import { isShopId } from "@/lib/customer-area";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Your orders · BizPilot", robots: { index: false, follow: false } };

const dhakaToday = (): string => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Dhaka" }).format(new Date());

export default async function MyShopPage({ params }: { params: Promise<{ shopId: string }> }) {
  const { shopId } = await params;
  if (!isShopId(shopId)) notFound();
  const result = await loadMyShop(shopId);
  if (result.state === "not_found") notFound();
  if (result.state !== "ready") return <CustomerNotice state={result.state} returnTo={`/my/${shopId}`} />;
  return <CustomerShopPage shopId={shopId} view={result.view} today={dhakaToday()} />;
}
