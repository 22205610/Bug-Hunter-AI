import Link, { type LinkProps } from "next/link";
import type { ReactNode } from "react";

import { STYLES } from "./Button";

/** A link that looks like a button (it navigates, so it is a link for assistive tech). */
export function ButtonLink({
  variant = "primary",
  children,
  ...link
}: LinkProps & { variant?: keyof typeof STYLES; children: ReactNode }) {
  return (
    <Link
      className={`inline-block rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 ${STYLES[variant]}`}
      {...link}
    >
      {children}
    </Link>
  );
}
