import { hasCompleteBffConfiguration } from "@/lib/bff-config";
import { forwardDownload } from "@/lib/bff";
import { QUOTE_KEY_PATTERN } from "@/lib/quotations";

export const runtime = "nodejs";

/** The quotation as a PDF file for the signed-in member. */
export async function GET(_request: Request, { params }: { params: Promise<{ quoteKey: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Merchant session is not configured." }, { status: 503 });
  const { quoteKey } = await params;
  if (!QUOTE_KEY_PATTERN.test(quoteKey)) return Response.json({ detail: "Quotation not found." }, { status: 404 });
  return forwardDownload(`/api/v1/quotations/${quoteKey}/pdf`, `${quoteKey}.pdf`, "application/pdf");
}
