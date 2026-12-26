import { money, type QuotationLine } from "@/lib/quotations";

interface Props { lines: QuotationLine[]; subtotal: number; discount: number; total: number; }

/** The same lines in two columns, which fit a customer's phone without scrolling. */
export function QuoteSummary({ lines, subtotal, discount, total }: Props) {
  return <table className="supplier-table quote-summary">
    <thead><tr><th>Product · পণ্য</th><th className="number">Total · মোট</th></tr></thead>
    <tbody>{lines.map((line, index) => <tr key={`${index}-${line.product}`}>
      <td>{line.product}<small>{line.quantity} × {money(line.unit_price_minor)}</small></td><td className="number">{money(line.line_total_minor)}</td>
    </tr>)}</tbody>
    <tfoot>
      {discount > 0 && <tr><th>Subtotal · উপমোট</th><td className="number">{money(subtotal)}</td></tr>}
      {discount > 0 && <tr><th>Discount · ছাড়</th><td className="number">−{money(discount)}</td></tr>}
      <tr><th>Total · সর্বমোট</th><th className="number">{money(total)}</th></tr>
    </tfoot>
  </table>;
}

/** The priced lines with subtotal, discount and total, as the API worked them out. */
export function QuoteLines({ lines, subtotal, discount, total }: Props) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label="Quoted products"><table className="supplier-table quote-table">
    <thead><tr><th>Product · পণ্য</th><th className="number">Qty · পরিমাণ</th><th className="number">Price · দাম</th><th className="number">Total · মোট</th></tr></thead>
    <tbody>{lines.map((line, index) => <tr key={`${index}-${line.product}`}>
      <td>{line.product}{line.sku && <small> {line.sku}</small>}</td><td className="number">{line.quantity}</td>
      <td className="number">{money(line.unit_price_minor)}</td><td className="number">{money(line.line_total_minor)}</td>
    </tr>)}</tbody>
    <tfoot>
      {discount > 0 && <tr><th colSpan={3}>Subtotal · উপমোট</th><td className="number">{money(subtotal)}</td></tr>}
      {discount > 0 && <tr><th colSpan={3}>Discount · ছাড়</th><td className="number">−{money(discount)}</td></tr>}
      <tr><th colSpan={3}>Total · সর্বমোট</th><th className="number">{money(total)}</th></tr>
    </tfoot>
  </table></div>;
}
