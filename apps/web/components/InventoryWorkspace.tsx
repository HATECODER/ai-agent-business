"use client";

import { FormEvent, useMemo, useState } from "react";

import {
  filterInventory,
  formatObservedAt,
  hasPermission,
  inventoryStatus,
  inventorySummary,
  latestInventoryObservation,
  type InventoryItem,
  type InventoryStatus,
} from "@/lib/inventory";
import type { AgentProposal } from "@/lib/agent-types";
import { AlertTriangle, Boxes, Download, PackageSearch, PackageX, Package } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { ProposalCard } from "./ProposalCard";
import { EmptyState, MetricCard } from "./ui/EmptyState";
import { Notice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { SortHeader } from "./ui/SortHeader";
import { nextSort, sortRows, type SortState } from "@/lib/table";

type InventorySortKey = "product" | "variant" | "sku" | "location" | "quantity" | "threshold";
const INVENTORY_SORT: Record<InventorySortKey, (item: InventoryItem) => string | number> = {
  product: item => item.product_name, variant: item => item.variant_name, sku: item => item.sku,
  location: item => item.location_name, quantity: item => item.quantity, threshold: item => item.low_stock_threshold,
};

/** Rows drawn at once; search and the counts above the table still cover everything loaded. */
const MAX_TABLE_ROWS = 500;

type ConnectionState = "configuration" | "signed_out" | "denied" | "unavailable" | "ready";

interface InventoryWorkspaceProps {
  workspaceName: string;
  roleLabel: string;
  permissions: string[];
  items: InventoryItem[];
  /** True when the workspace has more stock rows than one load can hold. */
  incomplete: boolean;
  connectionState: ConnectionState;
  previewAvailable: boolean;
}

interface PreviewResult {
  preview_id: string;
  status: "ready" | "requires_review" | "needs_correction";
  filename: string;
  expires_at: string;
  counts: {
    total: number;
    valid: number;
    errors: number;
    new: number;
    changes: number;
    conflicts: number;
    unchanged: number;
  };
  errors: { row_number: number; message: string }[];
  apply_enabled: boolean;
  price_differences: number;
}

const PREVIEW_STATUS: Record<PreviewResult["status"], string> = {
  ready: "Ready to apply",
  requires_review: "Conflicts: stock changed since the file was made. Download a fresh copy and edit that.",
  needs_correction: "Some rows have errors. Fix them and upload the file again.",
};

const statusLabel: Record<InventoryStatus, string> = {
  in_stock: "In stock",
  low_stock: "Low stock",
  out_of_stock: "Out of stock",
};

const connectionMessages: Record<ConnectionState, string> = {
  configuration: "Server setup is incomplete. An administrator must configure the managed identity and workspace settings.",
  signed_out: "Sign in with your managed business account to load this workspace.",
  denied: "Your account does not have an active membership for this workspace.",
  unavailable: "The secure session or inventory service is temporarily unavailable.",
  ready: "",
};

export function InventoryWorkspace({ workspaceName, roleLabel, permissions, items, incomplete, connectionState, previewAvailable }: InventoryWorkspaceProps) {
  const [query, setQuery] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [previewing, setPreviewing] = useState(false);
  const [applyProposal, setApplyProposal] = useState<AgentProposal | null>(null);
  const [requesting, setRequesting] = useState(false);
  const summary = useMemo(() => inventorySummary(items), [items]);
  const latestObservation = useMemo(() => latestInventoryObservation(items), [items]);
  const visibleItems = useMemo(() => filterInventory(items, query, lowStockOnly), [items, query, lowStockOnly]);
  const [sort, setSort] = useState<SortState<InventorySortKey> | null>(null);
  const sortedItems = useMemo(() => sort ? sortRows(visibleItems, INVENTORY_SORT[sort.key], sort.dir) : visibleItems, [visibleItems, sort]);
  const sortBy = (key: InventorySortKey) => setSort(current => nextSort(current, key, key === "quantity" || key === "threshold"));
  const connectionReady = connectionState === "ready";
  const canImport = hasPermission(permissions, "inventory.import");
  const canApprove = hasPermission(permissions, "inventory.adjust");

  async function requestApply() {
    if (!preview) return;
    setRequesting(true);
    setPreviewError("");
    try {
      const response = await fetch(`/api/bff/inventory/imports/${encodeURIComponent(preview.preview_id)}/propose-apply`, { method: "POST", credentials: "same-origin" });
      const payload = (await response.json()) as AgentProposal | { detail?: string };
      if (!response.ok || !("action_type" in payload)) {
        setPreviewError("detail" in payload && payload.detail ? payload.detail : "Could not request apply.");
        return;
      }
      setApplyProposal(payload);
    } catch {
      setPreviewError("Import service is unavailable. Try again later.");
    } finally {
      setRequesting(false);
    }
  }

  async function submitPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || !connectionReady || !canImport) return;
    setPreviewing(true);
    setPreview(null);
    setApplyProposal(null);
    setPreviewError("");
    const body = new FormData();
    body.set("file", selectedFile, selectedFile.name);
    try {
      const response = await fetch("/api/bff/inventory/imports/preview", {
        method: "POST",
        body,
        credentials: "same-origin",
      });
      const payload = (await response.json()) as PreviewResult | { detail?: string };
      if (!response.ok || !("counts" in payload)) {
        setPreviewError("detail" in payload && payload.detail ? payload.detail : "Preview could not be created.");
        return;
      }
      setPreview(payload);
    } catch {
      setPreviewError("Preview service is unavailable. Try again later.");
    } finally {
      setPreviewing(false);
    }
  }

  return (
    <AppShell active="inventory" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(connectionState)}>
        <PageHeader icon={Package} eyebrow="Operations" title="Inventory"
          description="See stock by product, variant, and location without database IDs."
          actions={<a className="secondary-button" href="/inventory-import-template.csv" download><Download size={16} aria-hidden="true" />Download CSV template</a>} />

        {!connectionReady && <Notice tone="warning" title="Secure merchant session required" role="status">{connectionMessages[connectionState]}</Notice>}

        {incomplete && <Notice tone="warning" title="Only part of your stock is shown" role="status">This workspace has more stock rows than one page can load, so the counts below are too low.</Notice>}

        <section className="source-banner" aria-label="Inventory source information">
          <div><span className="source-dot" aria-hidden="true" /><strong>CSV snapshot</strong></div>
          <p>{latestObservation ? `Manual source · observed ${formatObservedAt(latestObservation)}` : "Manual source · no observation time available"}</p>
        </section>

        <section className="metric-grid" aria-label="Inventory summary">
          <MetricCard label="Variants" value={summary.total} icon={Boxes} tone="brand" />
          <MetricCard label="Low stock" value={summary.lowStock} icon={AlertTriangle} tone={summary.lowStock ? "warning" : "neutral"} />
          <MetricCard label="Out of stock" value={summary.outOfStock} icon={PackageX} tone={summary.outOfStock ? "danger" : "neutral"} />
        </section>

        <section className="panel">
          <div className="panel-heading">
            <div><h2>Stock list</h2><p>Search by product, variant, SKU, or location.</p></div>
            <div className="filters">
              <label className="search-field"><span className="sr-only">Search inventory</span><input type="search" placeholder="Search inventory" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
              <label className="check-filter"><input type="checkbox" checked={lowStockOnly} onChange={(event) => setLowStockOnly(event.target.checked)} />Needs attention</label>
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead><tr>
                <SortHeader label="Product" column="product" sort={sort} onSort={sortBy} />
                <SortHeader label="Variant" column="variant" sort={sort} onSort={sortBy} />
                <SortHeader label="SKU" column="sku" sort={sort} onSort={sortBy} />
                <SortHeader label="Location" column="location" sort={sort} onSort={sortBy} />
                <SortHeader label="In stock" column="quantity" sort={sort} onSort={sortBy} numeric />
                <SortHeader label="Low-stock level" column="threshold" sort={sort} onSort={sortBy} numeric />
                <th>Status</th><th>Last updated</th>
              </tr></thead>
              <tbody>{sortedItems.slice(0, MAX_TABLE_ROWS).map((item) => {
                const status = inventoryStatus(item);
                return <tr key={`${item.sku}:${item.location_code}`}><td><strong>{item.product_name}</strong></td><td>{item.variant_name}</td><td><code>{item.sku}</code></td><td>{item.location_name}</td><td className="number">{item.quantity}</td><td className="number">{item.low_stock_threshold}</td><td><span className={`status ${status}`}>{statusLabel[status]}</span></td><td>{formatObservedAt(item.observed_at)}</td></tr>;
              })}</tbody>
            </table>
            {sortedItems.length > MAX_TABLE_ROWS && <p className="muted-small" role="status">Showing {MAX_TABLE_ROWS} of {sortedItems.length} rows. Search to narrow the list.</p>}
            {visibleItems.length === 0 && <EmptyState icon={PackageSearch} title={items.length ? "No matching stock" : "No inventory loaded"}>{items.length ? "Try a different search or remove the filter." : connectionReady ? "This workspace has no inventory rows." : "Sign in to load this workspace."}</EmptyState>}
          </div>
        </section>

        <section className="import-panel">
          <div><span className="eyebrow">Bulk update</span><h2>Import inventory from CSV</h2><p>Download the template, add up to 10,000 rows, then preview every change and error.</p></div>
          {!previewAvailable && <Notice tone="info" title="Live CSV preview is not enabled" role="status">An administrator can switch on CSV import for this workspace (BIZPILOT_IMPORT_MODE).</Notice>}
          <ol className="steps" aria-label="CSV import steps">
            <li><span>1</span><strong>Prepare</strong><small>UTF-8 CSV · 5 MB maximum</small></li>
            <li><span>2</span><strong>Preview</strong><small>New, changed, conflict, and error rows</small></li>
            <li><span>3</span><strong>Approve</strong><small>Stock changes only after an owner or manager approves</small></li>
          </ol>
          <form className="import-form" onSubmit={submitPreview}>
            <label className="file-field"><span>CSV file</span><input type="file" name="file" accept=".csv,text/csv,application/csv" disabled={!previewAvailable || !canImport || !connectionReady || previewing} onChange={(event) => { setSelectedFile(event.target.files?.[0] ?? null); setPreview(null); setApplyProposal(null); setPreviewError(""); }} /></label>
            <button className="primary-button" type="submit" disabled={!previewAvailable || !selectedFile || !canImport || !connectionReady || previewing}>{!previewAvailable ? "Preview unavailable" : !connectionReady ? "Sign in to preview" : !canImport ? "Preview not allowed for your role" : previewing ? "Checking CSV…" : "Preview CSV"}</button>
          </form>
          {previewError && <Notice tone="error" title="Preview failed">{previewError}</Notice>}
          {preview && <section className="preview-summary" aria-live="polite">
            <div><strong>{PREVIEW_STATUS[preview.status] ?? "Preview ready"}</strong><span>{preview.filename}</span></div>
            <dl><div><dt>Total</dt><dd>{preview.counts.total}</dd></div><div><dt>New</dt><dd>{preview.counts.new}</dd></div><div><dt>Changes</dt><dd>{preview.counts.changes}</dd></div><div><dt>Conflicts</dt><dd>{preview.counts.conflicts}</dd></div><div><dt>Errors</dt><dd>{preview.counts.errors}</dd></div></dl>
            {preview.errors.length > 0 && <ul className="preview-errors">{preview.errors.slice(0, 5).map(item => <li key={`${item.row_number}-${item.message}`}>Row {item.row_number}: {item.message}</li>)}</ul>}
            {preview.counts.errors > 5 && <p>…and {preview.counts.errors - 5} more rows with errors.</p>}
            {preview.price_differences > 0 && <p className="notice info">{preview.price_differences} row{preview.price_differences === 1 ? "" : "s"} show a different price. Import never changes prices; change them on the product instead.</p>}
            <p>No inventory has changed yet.</p>
            {preview.apply_enabled && !applyProposal && <button type="button" className="primary-button" disabled={requesting} onClick={requestApply}>{requesting ? "Requesting…" : "Request apply"}</button>}
          </section>}
          {applyProposal && <ProposalCard initial={applyProposal} canApprove={canApprove} />}
          <p className="helper-text">Existing items get the file's quantity and low-stock threshold, and new SKUs are added. Names and prices of existing items are never changed by import.</p>
        </section>
    </AppShell>
  );
}
