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
    <Link className={STYLES[variant]} {...link}>
      {children}
    </Link>
  );
}
