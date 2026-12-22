import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

interface Props {
  icon?: LucideIcon;
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: { href: string; label: string };
}

/** Page title block: icon tile, eyebrow, h1, one-paragraph description and actions on the right. */
export function PageHeader({ icon: Icon, eyebrow, title, description, actions, back }: Props) {
  return <header className="page-header">
    <div className="page-heading">
      {back && <a className="back-link" href={back.href}>← {back.label}</a>}
      <div className="page-title-row">
        {Icon && <span className="page-icon" aria-hidden="true"><Icon size={22} /></span>}
        <div>
          <span className="eyebrow">{eyebrow}</span>
          <h1>{title}</h1>
        </div>
      </div>
      {description && <p className="page-description">{description}</p>}
    </div>
    {actions && <div className="page-actions">{actions}</div>}
  </header>;
}
