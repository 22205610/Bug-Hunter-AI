"use client";

import { useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { CardHeading } from "@/components/ui/PageHeader";
import { useToast } from "@/components/ui/Toast";
import { TextField } from "@/components/ui/TextField";
import {
  loginErrors,
  projectErrorMessage,
  useRemoveLogin,
  useSaveLogin,
  type LoginErrors,
  type Project,
} from "@/lib/projects";

function LoginForm({ project, onDone }: { project: Project; onDone?: () => void }) {
  const save = useSaveLogin(project.id);
  const toast = useToast();
  const [username, setUsername] = useState(project.credentials_username ?? "");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<LoginErrors>({});
  const server = save.error?.fieldErrors ?? {};

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = loginErrors({ username, password });
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    save.mutate(
      { username: username.trim(), password },
      {
        onSuccess: () => {
          toast("Login saved");
          setPassword(""); // not kept in the page once stored
          onDone?.();
        },
      },
    );
  }

  return (
    <form noValidate onSubmit={submit} aria-label="Site login" className="flex flex-col gap-4">
      <FormError message={save.error ? projectErrorMessage(save.error) : null} />
      <TextField
        label="Username or email on the site"
        name="site-username"
        autoComplete="off"
        value={username}
        onChange={(e) => setUsername(e.target.value)}
        error={errors.username ?? server.username}
      />
      <TextField
        label="Password on the site"
        name="site-password"
        type="password"
        autoComplete="off"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        error={errors.password ?? server.password}
      />
      <div className="flex gap-3">
        <Button type="submit" busy={save.isPending}>
          Save login
        </Button>
        {onDone && (
          <Button variant="secondary" onClick={onDone}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

/**
 * The test account the agent signs in with (FR-5). Stored encrypted; the password is never
 * shown or sent back, and the AI model only sees placeholders (ADR 0017).
 */
export function SiteLoginSection({ project }: { project: Project }) {
  const remove = useRemoveLogin(project.id);
  const toast = useToast();
  const [replacing, setReplacing] = useState(false);

  return (
    <section aria-labelledby="login-heading" className="card flex flex-col gap-4">
      <CardHeading
        id="login-heading"
        icon="key"
        title={<>Site login <span className="text-sm font-normal text-slate-600">(optional)</span></>}
      >
        {project.has_credentials && <Badge tone="good">Saved</Badge>}
      </CardHeading>
      <p className="text-sm text-slate-700">
        With a test account, runs can sign in and test pages behind the login. Use a test
        account, not a real one. It is stored encrypted, the password is never shown again, and
        the AI model never sees it: the browser types it.
      </p>
      {project.has_credentials && !replacing ? (
        <div className="flex flex-col gap-3">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-slate-600">Username</dt>
            <dd>{project.credentials_username}</dd>
            <dt className="text-slate-600">Password</dt>
            <dd>
              <span aria-hidden="true">••••••••</span>
              <span className="sr-only">hidden</span>
            </dd>
          </dl>
          <FormError message={remove.error ? projectErrorMessage(remove.error) : null} />
          <div className="flex gap-3">
            <Button variant="secondary" onClick={() => setReplacing(true)}>
              Replace login
            </Button>
            <Button variant="secondary" busy={remove.isPending} onClick={() => remove.mutate(undefined, { onSuccess: () => toast("Login removed") })}>
              Remove login
            </Button>
          </div>
        </div>
      ) : (
        <LoginForm
          project={project}
          onDone={project.has_credentials ? () => setReplacing(false) : undefined}
        />
      )}
    </section>
  );
}
