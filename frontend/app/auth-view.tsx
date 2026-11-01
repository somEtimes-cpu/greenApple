"use client";

import {
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type FormEvent,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { useAuth } from "./auth-provider";
import { useReadCooldown, useTransactionWorkspace } from "../features/transactions/workspace";
import { ConfirmDialog } from "../features/transactions/confirm-dialog";
import { Card } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { DotField } from "../components/ui/dot-field";
import { AccountSettings } from "../features/account/account-settings";
import { MfaChallenge } from "../features/account/security";
import { AppShell } from "../components/app-shell";
import { useEvidenceReviewCount } from "../features/evidence/use-review-count";
import { ExportAction } from "../features/exports/export-action";

function WorkspaceAppShell(props: ComponentProps<typeof AppShell>) {
  const reviewCount = useEvidenceReviewCount(props.activePath);
  return (
    <AppShell
      {...props}
      reviewCount={reviewCount}
      accountAction={
        <>
          <ExportAction />
          {props.accountAction}
        </>
      }
    />
  );
}

const control = "ui-input";

function LoginForm() {
  const { state, signIn } = useAuth();
  const submitting = useRef(false);
  const {
    register,
    handleSubmit,
    resetField,
    formState: { isSubmitting },
  } = useForm<{ email: string; password: string }>({ shouldUnregister: true });
  const pending = state.pending || isSubmitting;
  const storageFailed =
    state.tag === "unauthenticated" && state.reason === "storage_cleanup_failed";
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    if (submitting.current || pending || storageFailed) {
      event.preventDefault();
      return;
    }
    submitting.current = true;
    try {
      await handleSubmit(async ({ email, password }) => {
        await signIn(email, password);
      })(event);
    } finally {
      resetField("password", { defaultValue: "" });
      submitting.current = false;
    }
  };
  return (
    <form
      aria-label="Sign in"
      aria-busy={pending}
      onSubmit={submit}
      className="login-form space-y-4"
    >
      {state.tag === "unauthenticated" && state.reason === "invalid_credentials" && (
        <p role="alert">Unable to sign in. Check your details.</p>
      )}
      {state.tag === "unauthenticated" && state.reason === "cleanup_failed" && (
        <>
          <p role="alert">
            You are signed out here. Provider cleanup could not be confirmed. Close other tabs and
            retry sign-out or sign in explicitly.
          </p>
          <SignOut />
        </>
      )}
      {storageFailed && (
        <p role="alert">
          You are signed out here, but persistent cleanup could not be recorded. Close other tabs
          and reload after browser storage is available.
        </p>
      )}
      <label className="block space-y-1">
        <span>Email</span>
        <input
          {...register("email", { required: true })}
          required
          maxLength={320}
          type="email"
          autoComplete="email"
          disabled={pending || storageFailed}
          className={`${control} block w-full`}
        />
      </label>
      <label className="block space-y-1">
        <span>Password</span>
        <input
          {...register("password", { required: true })}
          required
          type="password"
          autoComplete="current-password"
          disabled={pending || storageFailed}
          className={`${control} block w-full`}
        />
      </label>
      <Button type="submit" disabled={pending || storageFailed} variant="primary">
        {pending ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}

function RetryButton({ retryAt = 0 }: { retryAt?: number }) {
  const { state, retry } = useAuth();
  const coolingDown = useReadCooldown(retryAt);
  return (
    <button className={control} disabled={state.pending || coolingDown} onClick={retry}>
      Retry
    </button>
  );
}

function SignOut({ action }: { action?: () => Promise<void> }) {
  const { state, signOut } = useAuth();
  return (
    <button
      type="button"
      className="ui-button ui-button-quiet"
      disabled={state.pending}
      onClick={() => void (action ?? signOut)()}
    >
      Sign out
    </button>
  );
}

function OpenLedger({
  id,
  name,
  destination,
  children,
}: {
  id: string;
  name: string;
  destination: string;
  children: ReactNode;
}) {
  const workspace = useTransactionWorkspace();
  const router = useRouter();
  const [confirm, setConfirm] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  return (
    <>
      <button
        className="ledger-row-button"
        aria-label={`Open ledger: ${name}`}
        type="button"
        onClick={(event) => {
          if (workspace.selectLedger(id)) router.push(destination);
          else {
            setTrigger(event.currentTarget);
            setConfirm(true);
          }
        }}
      >
        {children}
        <span aria-hidden="true">›</span>
      </button>
      <ConfirmDialog
        open={confirm}
        intent="discard"
        returnFocus={trigger}
        onCancel={() => setConfirm(false)}
        onConfirm={() => {
          if (workspace.selectLedger(id, true)) router.push(destination);
          setConfirm(false);
        }}
      />
    </>
  );
}

export function AuthView({
  route,
  children,
  ledgerName,
  readOnly,
  activePath = "/transactions",
  ledgerActions = false,
  signOutAction,
  workspaceLocked = false,
  topBarAction,
  ledgerDestination = "/transactions",
}: {
  route: "login" | "app";
  children?: ReactNode;
  ledgerName?: string;
  readOnly?: boolean;
  activePath?: string;
  ledgerActions?: boolean;
  signOutAction?: () => Promise<void>;
  workspaceLocked?: boolean;
  topBarAction?: ReactNode;
  ledgerDestination?: string;
}) {
  const { state, getSnapshot } = useAuth();
  const router = useRouter();
  const replaced = useRef<string | null>(null);
  const status = useRef<HTMLDivElement>(null);
  const destination =
    route === "app" && state.tag === "unauthenticated"
      ? "/login"
      : route === "login" && state.tag === "authenticated"
        ? "/"
        : null;
  useEffect(() => {
    if (!destination) {
      replaced.current = null;
      return;
    }
    if (getSnapshot() === state && replaced.current !== destination) {
      replaced.current = destination;
      router.replace(destination);
    }
  }, [destination, getSnapshot, router, state]);
  useEffect(() => {
    // Tall route content must not scroll its heading behind the floating bar on focus.
    status.current?.focus({ preventScroll: true });
  }, [state.tag]);

  let content;
  if (route === "login" && (state.tag === "unauthenticated" || state.tag === "authenticating"))
    content = <LoginForm />;
  else if (route === "app" && state.tag === "authenticated" && workspaceLocked)
    content = (
      <>
        <p role="alert">
          Session verification is required or ledger access changed. Protected results are hidden.
          Signing out clears this tab’s draft. Sign in again to continue.
        </p>
        <SignOut action={signOutAction} />
      </>
    );
  else if (route === "app" && state.tag === "authenticated")
    content = (
      <>
        {children ?? (
          <ul aria-label="Ledgers" className="ledger-list">
            {state.me.ledgers.map((ledger) => {
              const information = (
                <span className="ledger-row-information">
                  <span className="ledger-row-name" role="heading" aria-level={2}>
                    {ledger.name}
                  </span>
                  <span className="ledger-row-meta">
                    {ledger.role}, {ledger.base_currency}, {ledger.timezone}
                  </span>
                </span>
              );
              return (
                <li key={ledger.id}>
                  <div className="ledger-row">
                    {ledgerActions ? (
                      <OpenLedger id={ledger.id} name={ledger.name} destination={ledgerDestination}>
                        {information}
                      </OpenLedger>
                    ) : (
                      information
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </>
    );
  else if (state.tag === "mfa_required") content = <MfaChallenge factors={state.factors} />;
  else if (state.tag === "temporarily_unavailable")
    content = (
      <>
        <p role="alert">
          {state.reason === "verification"
            ? "Sign-in verification is temporarily unavailable."
            : state.reason === "provisioning"
              ? "Account setup is temporarily unavailable."
              : "Sign-in is temporarily unavailable. Please retry."}
        </p>
        <div className="flex flex-wrap gap-3">
          <RetryButton retryAt={state.retryAt} />
          <SignOut />
        </div>
      </>
    );
  else if (state.tag === "provisioning_conflict")
    content = (
      <>
        <p role="alert">Your account setup needs attention.</p>
        <div className="flex gap-3">
          <RetryButton />
          <SignOut />
        </div>
      </>
    );
  else if (state.tag === "auth_error") {
    const terminal = state.reason === "configuration" || state.reason === "storage";
    content = (
      <>
        <p role="alert">
          {state.reason === "configuration"
            ? "Sign-in is not configured correctly."
            : state.reason === "account_deleted"
              ? "Your local account has been deleted. Contact your operator about your Supabase sign-in account."
              : state.reason === "storage"
                ? "Sign-in requires available browser storage and synchronization."
                : state.reason === "invalid_token" || state.reason === "authentication_required"
                  ? "Your session could not be verified. Sign in again."
                  : "Something went wrong loading your account."}
        </p>
        {terminal ? (
          <button className={control} onClick={() => window.location.reload()}>
            Reload
          </button>
        ) : (
          <div className="flex gap-3">
            <RetryButton />
            <SignOut />
          </div>
        )}
      </>
    );
  } else content = <p role="status">Connecting securely…</p>;
  const Shell = ledgerActions ? WorkspaceAppShell : AppShell;
  if (route === "app" && state.tag === "authenticated" && !workspaceLocked)
    return (
      <Shell
        ledgerName={ledgerName}
        readOnly={readOnly}
        activePath={activePath}
        accountAction={
          <>
            <AccountSettings />
            <SignOut action={signOutAction} />
          </>
        }
        topBarAction={topBarAction}
      >
        <div className={!children ? "ledger-select" : undefined}>
          {!children ? (
            <Card className="auth-card fluid-ledger-picker">
              <div className="auth-brand">
                <span className="auth-mark" aria-hidden="true">
                  pe
                </span>
                <p className="auth-wordmark">Personal Expense Intelligence</p>
              </div>
              <h1>Choose ledger</h1>
              <div ref={status} tabIndex={-1} className="outline-none">
                {content}
              </div>
            </Card>
          ) : (
            <div ref={status} tabIndex={-1} className="outline-none">
              {content}
            </div>
          )}
        </div>
      </Shell>
    );
  return (
    <main className="auth-content">
      {route === "login" && <DotField />}
      <Card className="auth-card">
        <div className="auth-brand">
          <span className="auth-mark" aria-hidden="true">
            pe
          </span>
          <p className="auth-wordmark">Personal Expense Intelligence</p>
        </div>
        <h1>{route === "login" ? "Sign in" : "Personal Expense Intelligence"}</h1>
        <div ref={status} tabIndex={-1} className="space-y-4 outline-none">
          {content}
        </div>
      </Card>
    </main>
  );
}
