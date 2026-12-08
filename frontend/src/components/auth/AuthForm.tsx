"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { TextField } from "@/components/ui/TextField";
import {
  PASSWORD_MAX,
  PASSWORD_MIN,
  authErrorMessage,
  safeNext,
  useLogin,
  useMe,
  useRegister,
} from "@/lib/auth";

type Mode = "login" | "register";
type Errors = { email?: string; password?: string };

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Checks done before anything is sent; the API checks again (US-1, US-2). */
export function validate(mode: Mode, email: string, password: string): Errors {
  const errors: Errors = {};
  if (!email.trim()) errors.email = "Enter your email address.";
  else if (!EMAIL.test(email.trim()) || email.trim().length > 254)
    errors.email = "Enter a valid email address, like name@example.com.";
  if (!password) errors.password = "Enter your password.";
  else if (mode === "register" && password.length < PASSWORD_MIN)
    errors.password = `Use at least ${PASSWORD_MIN} characters.`;
  else if (mode === "register" && password.length > PASSWORD_MAX)
    errors.password = `Use at most ${PASSWORD_MAX} characters.`;
  return errors;
}

const TEXT = {
  login: {
    heading: "Sign in",
    intro: "Welcome back. Sign in to see your projects and runs.",
    submit: "Sign in",
    busy: "Signing in…",
    other: { prompt: "No account yet?", link: "Create one", href: "/register" },
  },
  register: {
    heading: "Create an account",
    intro: "Start testing your sites in a few minutes. The account stays on this computer.",
    submit: "Create account",
    busy: "Creating account…",
    other: { prompt: "Already have an account?", link: "Sign in", href: "/login" },
  },
} as const;

/** The sign-in and registration form. Reads `?next=` to return the user where they were. */
export function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const me = useMe();
  const login = useLogin();
  const register = useRegister();
  const mutation = mode === "login" ? login : register;
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const text = TEXT[mode];

  // Signed in already (or just now): go on to where the user was headed.
  useEffect(() => {
    if (me.data) router.replace(next);
  }, [me.data, next, router]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = validate(mode, email, password);
    setErrors(found);
    if (found.email || found.password) return;
    mutation.mutate({ email: email.trim(), password });
  }

  const otherHref = next === "/projects" ? text.other.href : `${text.other.href}?next=${encodeURIComponent(next)}`;

  return (
    <div className="flex w-full max-w-sm animate-slide-up flex-col gap-8">
      <div className="flex flex-col gap-2">
        <h1 className="page-title">{text.heading}</h1>
        <p className="text-slate-600">{text.intro}</p>
      </div>
      <form noValidate onSubmit={submit} className="flex flex-col gap-4" aria-label={text.heading}>
        <FormError message={mutation.error ? authErrorMessage(mutation.error, mode) : null} />
        <TextField
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={errors.email}
        />
        <TextField
          label="Password"
          name="password"
          type="password"
          autoComplete={mode === "login" ? "current-password" : "new-password"}
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
          hint={mode === "register" ? `At least ${PASSWORD_MIN} characters.` : undefined}
        />
        <Button type="submit" busy={mutation.isPending} className="mt-2 w-full py-2.5">
          {mutation.isPending ? text.busy : text.submit}
        </Button>
      </form>
      <p className="border-t border-slate-200 pt-6 text-center text-sm text-slate-600">
        {text.other.prompt}{" "}
        <Link href={otherHref} className="link">
          {text.other.link}
        </Link>
      </p>
    </div>
  );
}
