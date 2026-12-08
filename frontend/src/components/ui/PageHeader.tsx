import Link from "next/link";
import type { ReactNode } from "react";

import { Icon, type IconName } from "./Icon";

/** The top of a page: a way back, an icon, the title (the page's h1), details and actions. */
export function PageHeader({
  back,
  icon,
  eyebrow,
  title,
  children,
  actions,
}: {
  back?: { href: string; label: string };
  icon?: IconName;
  eyebrow?: string;
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4">
      {back && (
        <Link href={back.href} className="back-link">
          {`← ${back.label}`}
        </Link>
      )}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 items-start gap-4">
          {icon && (
            <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-xl bg-white text-brand-600 shadow-card ring-1 ring-slate-200">
              <Icon name={icon} className="size-6" />
            </span>
          )}
          <div className="flex min-w-0 flex-col gap-1.5">
            {eyebrow && <p className="eyebrow">{eyebrow}</p>}
            <h1 className="page-title break-words">{title}</h1>
            {children}
          </div>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
      </div>
    </header>
  );
}

/** A card's heading (h2) with an icon chip; `children` sits next to it (a badge, an action). */
export function CardHeading({
  id,
  icon,
  title,
  children,
}: {
  id: string;
  icon: IconName;
  title: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-brand-50 text-brand-600">
          <Icon name={icon} className="size-[18px]" />
        </span>
        <h2 id={id} className="card-title">
          {title}
        </h2>
      </div>
      {children}
    </div>
  );
}
