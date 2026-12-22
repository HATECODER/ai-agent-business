import type { MetadataRoute } from "next";

/** Only the public landing page is meant for search engines; app, pay and invite pages stay out. */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: "/$", disallow: ["/api/", "/auth/", "/pay/", "/join/", "/start", "/dashboard", "/approvals", "/copilot", "/agents", "/drafts", "/workflows", "/inventory", "/invoices", "/purchases", "/appointments", "/profile", "/members"] }],
  };
}
