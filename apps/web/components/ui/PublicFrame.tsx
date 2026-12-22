import type { ReactNode } from "react";

/** Frame for pages without the app shell: sign-in, workspace choice, invitations, pay links. */
export function PublicFrame({ children, brand = true }: { children: ReactNode; brand?: boolean }) {
  return <div className="public-page">
    {brand && <span className="public-brand"><span className="brand-mark" aria-hidden="true">B</span>BizPilot</span>}
    <main className="pay-page">{children}</main>
  </div>;
}
