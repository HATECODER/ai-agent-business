import { History } from "lucide-react";

import { eventName, type TimelinePage } from "@/lib/leads";
import { EmptyState } from "./ui/EmptyState";

const when = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short", year: "numeric" });

/** One date-ordered history, 50 rows a page. `href` is the page that shows it. */
export function Timeline({ page, href, older }: { page: TimelinePage; href: string; older: boolean }) {
  return <section className="panel purchase-section" aria-labelledby="timeline-title">
    <h2 id="timeline-title">Timeline</h2>
    {page.events.length === 0
      ? <EmptyState icon={History} title={older ? "Nothing older" : "No history yet"}>Orders, payments, calls and notes appear here.</EmptyState>
      : <ol className="history-list">
          {page.events.map((event, index) => <li key={`${event.at}-${index}`}>
            <time dateTime={event.at}>{when.format(new Date(event.at))}</time>
            <strong>{eventName(event.kind)}</strong>
            <span>{event.summary}</span>
          </li>)}
        </ol>}
    {(older || page.next_cursor) && <nav className="page-actions" aria-label="Timeline pages">
      {older && <a className="secondary-button" href={href}>Newest</a>}
      {page.next_cursor && <a className="secondary-button" href={`${href}?before=${encodeURIComponent(page.next_cursor)}`}>Older</a>}
    </nav>}
  </section>;
}
