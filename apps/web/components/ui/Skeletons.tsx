import { AppShell } from "../shell/AppShell";
import { PublicFrame } from "./PublicFrame";

/** Shown while a signed-in page loads: the real frame with placeholders where data will be. */
export function AppPageSkeleton() {
  return <AppShell workspaceName="" roleLabel="" account="unknown" loading>
    <div className="skeleton-page" aria-busy="true" aria-label="Loading page">
      <span className="skeleton skeleton-line skeleton-short" />
      <span className="skeleton skeleton-title" />
      <span className="skeleton skeleton-text" />
      <div className="skeleton-grid">
        <span className="skeleton skeleton-card" />
        <span className="skeleton skeleton-card" />
        <span className="skeleton skeleton-card" />
      </div>
      <span className="skeleton skeleton-panel" />
    </div>
  </AppShell>;
}

/** Shown while a public page (pay link, invitation, workspace choice) loads. */
export function PublicPageSkeleton({ brand = true }: { brand?: boolean }) {
  return <PublicFrame brand={brand}>
    <section className="panel pay-card" aria-busy="true" aria-label="Loading page">
      <span className="skeleton skeleton-line skeleton-short" />
      <span className="skeleton skeleton-title" />
      <span className="skeleton skeleton-text" />
      <span className="skeleton skeleton-block" />
    </section>
  </PublicFrame>;
}
