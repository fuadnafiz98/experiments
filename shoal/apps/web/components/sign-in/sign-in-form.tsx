"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@workspace/ui/components/field";
import { UsersIcon } from "@workspace/ui/components/icons";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { getSignInOptions, signIn } from "../../lib/api";
import type { SignInOptions } from "../../lib/contract";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { errorText, useResource } from "../use-resource";
import { announceSessionChange } from "../workspace-provider";

/** The page to open afterwards. Addresses of other sites are ignored. */
function pageAfter(next: string | null): string {
  if (!next || !URL.canParse(next, window.location.origin)) return "/";
  const address = new URL(next, window.location.origin);
  return address.origin === window.location.origin ? address.pathname + address.search : "/";
}

export function SignInForm() {
  const { data, error, reload } = useResource("sign-in", getSignInOptions);
  return (
    <main className="flex min-h-svh flex-col items-center justify-center p-4">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <h1 className="text-2xl tracking-tight">Sign in to Shoal</h1>
        {error ? <ErrorState title="Shoal did not load" message={error} onRetry={reload} />
          : !data ? <LoadingRows rows={2} label="Loading people" />
            : !data.people.length ? <EmptyState icon={UsersIcon} title="Nobody can sign in yet" description="The app database is empty. Run npm run setup." />
              : <Fields {...data} />}
      </div>
    </main>
  );
}

function Fields({ people, samplePassphrase }: SignInOptions) {
  const next = useSearchParams().get("next");
  const [personId, setPersonId] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string>();

  async function submit() {
    if (sending) return;
    setSending(true);
    setProblem(undefined);
    try {
      await signIn(personId, passphrase);
      announceSessionChange();
      // A full page load, so that nothing of the last person stays in memory.
      window.location.assign(pageAfter(next));
    } catch (reason) {
      setProblem(errorText(reason));
      setSending(false);
    }
  }

  return (
    <form onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="person">Person</FieldLabel>
          <NativeSelect id="person" className="w-full" required value={personId} onChange={(event) => setPersonId(event.target.value)}>
            <NativeSelectOption value="">Choose your name</NativeSelectOption>
            {people.map(({ id, name }) => <NativeSelectOption key={id} value={id}>{name}</NativeSelectOption>)}
          </NativeSelect>
        </Field>
        <Field data-invalid={problem ? true : undefined}>
          <FieldLabel htmlFor="passphrase">Passphrase</FieldLabel>
          <Input id="passphrase" type="password" autoComplete="current-password" required maxLength={200} aria-invalid={problem ? true : undefined} value={passphrase} onChange={(event) => setPassphrase(event.target.value)} />
          {samplePassphrase && <FieldDescription>The people of this sample company are not real. Their passphrase is <code>{samplePassphrase}</code>.</FieldDescription>}
          <FieldError>{problem}</FieldError>
        </Field>
        <Button type="submit" disabled={sending}>{sending && <Spinner />}Sign in</Button>
      </FieldGroup>
    </form>
  );
}
