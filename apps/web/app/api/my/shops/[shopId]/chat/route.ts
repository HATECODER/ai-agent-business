import { forwardMyGet } from "@/lib/bff";
import { hasCompleteBffConfiguration } from "@/lib/bff-config";
import { isShopId } from "@/lib/customer-area";

export const runtime = "nodejs";

/** The signed-in customer's earlier chats with this shop. */
export async function GET(_request: Request, { params }: { params: Promise<{ shopId: string }> }): Promise<Response> {
  if (!hasCompleteBffConfiguration()) return Response.json({ detail: "Customer accounts are not set up." }, { status: 503 });
  const { shopId } = await params;
  if (!isShopId(shopId)) return Response.json({ detail: "Not found." }, { status: 404 });
  return forwardMyGet(`/api/v1/my/shops/${shopId}/chat`);
}
