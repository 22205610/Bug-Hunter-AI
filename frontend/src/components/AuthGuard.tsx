"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { authErrorMessage, useMe } from "@/lib/auth";

/**
 * Shows its children only to a signed-in user; anyone else goes to /login and comes back here
 * afterwards. This is for the user's convenience: the API enforces access on every request.
 */
export function AuthGuard({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const me = useMe();

  useEffect(() => {
    if (me.data === null) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [me.data, pathname, router]);

  if (me.isError) {
    return (
      <div className="mx-auto flex max-w-md flex-col gap-4 px-6 py-16">
        <FormError message={authErrorMessage(me.error, "login")} />
        <Button variant="secondary" onClick={() => me.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!me.data) {
    return (
      <p role="status" className="px-6 py-16 text-center text-slate-600">
        Loading…
      </p>
    );
  }
  return children;
}
