"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { MfaPolicyFailure } from "../../lib/auth/session";
import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Field, Input, Select } from "../../components/ui/field";
import {
  ProviderFailure,
  type MfaEnrollment,
  type MfaFactor,
  type MfaStatus,
} from "../../lib/auth/provider";

export function securityError(error: unknown) {
  if (error instanceof MfaPolicyFailure) {
    if (error.kind === "restore")
      return "Security protection could not be restored. Contact your operator before signing out or changing authenticators.";
    if (error.kind === "removal")
      return "Authenticator removal could not be confirmed. Protection is still required. Reopen security settings before trying again.";
    return "Your authenticator was verified, but account protection could not be saved. Verify a new code to retry.";
  }
  return error instanceof ProviderFailure && error.kind === "invalid_credentials"
    ? "Unable to verify your password. Check your details."
    : error instanceof ProviderFailure && error.kind === "invalid_code"
      ? "Unable to verify this code. Enter a new code from your authenticator."
      : "Security verification is unavailable. Please retry.";
}

export function AuthenticatorCode({
  code,
  onChange,
  disabled,
}: {
  code: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <Field label="Authenticator code" hint="Enter the six-digit code from your authenticator app.">
      <Input
        value={code}
        onChange={(event) => onChange(event.target.value)}
        required
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9]{6}"
        maxLength={6}
        disabled={disabled}
      />
    </Field>
  );
}

export function FactorSelect({
  factors,
  value,
  onChange,
  disabled,
}: {
  factors: MfaFactor[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <Field label="Authenticator">
      <Select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        required
      >
        {factors.map((factor) => (
          <option value={factor.id} key={factor.id}>
            {factor.name}
          </option>
        ))}
      </Select>
    </Field>
  );
}

export function MfaChallenge({ factors }: { factors: MfaFactor[] }) {
  const { verifyFactor, signOut } = useAuth();
  const [factorId, setFactorId] = useState(factors[0]?.id ?? "");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The challenge is shown while the sign-in that needs it is still pending, so
  // only this form's own submission may lock it; the coordinator queues the rest.
  const locked = busy;
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (locked) return;
    setBusy(true);
    setError(null);
    try {
      await verifyFactor(factorId || factors[0]?.id, code);
    } catch (failure) {
      setError(securityError(failure));
    } finally {
      setCode("");
      setBusy(false);
    }
  }
  return (
    <form
      className="space-y-4"
      onSubmit={submit}
      aria-label="Verify authenticator"
      aria-busy={locked}
    >
      <p>Verify your authenticator before opening your financial data.</p>
      {error && <p role="alert">{error}</p>}
      {factors.length > 0 ? (
        <>
          <FactorSelect
            factors={factors}
            value={factorId || factors[0].id}
            onChange={setFactorId}
            disabled={locked}
          />
          <AuthenticatorCode code={code} onChange={setCode} disabled={locked} />
          <Button type="submit" disabled={locked}>
            Verify and continue
          </Button>
        </>
      ) : (
        <p role="alert">No supported authenticator is available. Contact your account operator.</p>
      )}
      <Button type="button" variant="quiet" disabled={locked} onClick={() => void signOut()}>
        Sign out
      </Button>
    </form>
  );
}

export function SecuritySettings() {
  const { readSecurity, enrollFactor, discardFactor, verifyFactor, removeFactor } = useAuth();
  const [status, setStatus] = useState<MfaStatus | null>(null);
  const [enrollment, setEnrollment] = useState<MfaEnrollment | null>(null);
  const [removing, setRemoving] = useState<MfaFactor | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    void readSecurity()
      .then((value) => {
        if (mounted.current) setStatus(value);
      })
      .catch((failure) => {
        if (mounted.current) setError(securityError(failure));
      });
    return () => {
      mounted.current = false;
    };
  }, [readSecurity]);
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (failure) {
      if (mounted.current) setError(securityError(failure));
    } finally {
      if (mounted.current) {
        setBusy(false);
        setCode("");
      }
    }
  }
  async function discard(factorId: string) {
    await run(async () => {
      await discardFactor(factorId);
      if (!mounted.current) return;
      setEnrollment(null);
      setNotice("Incomplete setup discarded.");
      const value = await readSecurity();
      if (mounted.current) setStatus(value);
    });
  }
  async function verify(event: FormEvent) {
    event.preventDefault();
    await run(async () => {
      if (removing) await removeFactor(removing.id, code);
      else if (enrollment) await verifyFactor(enrollment.id, code);
      if (!mounted.current) return;
      setNotice(removing ? "Authenticator removed." : "Authenticator enabled.");
      setEnrollment(null);
      setRemoving(null);
      const value = await readSecurity();
      if (mounted.current) setStatus(value);
    });
  }
  return (
    <div className="space-y-4">
      <p>Add an authenticator app to protect sign-in with a second factor.</p>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!status && !error && <p role="status">Loading security settings…</p>}
      {status && (
        <>
          <p>
            {status.factors.some((factor) => factor.verified)
              ? "Two-factor authentication is enabled."
              : "Two-factor authentication is not enabled."}
          </p>
          <ul aria-label="Authenticators" className="space-y-3">
            {status.factors.map((factor) => (
              <li key={factor.id}>
                <span>
                  {factor.name} — {factor.verified ? "Verified" : "Setup incomplete"}
                </span>{" "}
                {!factor.verified && (
                  <Button
                    variant="quiet"
                    disabled={busy || !!enrollment || !!removing}
                    onClick={() => void discard(factor.id)}
                  >
                    Discard incomplete setup
                  </Button>
                )}
                {factor.verified && (
                  <Button
                    variant="quiet"
                    disabled={busy || !!enrollment || !!removing}
                    onClick={() => {
                      setRemoving(factor);
                      setCode("");
                    }}
                  >
                    Remove {factor.name}
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {!enrollment && !removing && (
            <Button
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  const value = await enrollFactor();
                  if (mounted.current) setEnrollment(value);
                })
              }
            >
              Add authenticator
            </Button>
          )}
        </>
      )}
      {enrollment && (
        <div className="space-y-3">
          <p>
            Scan this QR code in your authenticator app, or enter the setup key manually. Keep this
            key private.
          </p>
          {/* Provider SVG stays in an image context; never inject its markup. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={
              enrollment.qrCode.startsWith("data:image/svg+xml;") ? enrollment.qrCode : undefined
            }
            alt="Authenticator setup QR code"
            width={220}
            height={220}
          />
          <Field label="Manual setup key">
            <Input readOnly value={enrollment.secret} autoComplete="off" />
          </Field>
        </div>
      )}
      {(enrollment || removing) && (
        <form onSubmit={verify} className="space-y-4" aria-busy={busy}>
          {removing && (
            <p>
              Verify a fresh code from {removing.name} to remove it. Removing your last
              authenticator disables two-factor authentication.
            </p>
          )}
          <AuthenticatorCode code={code} onChange={setCode} disabled={busy} />
          <Button type="submit" disabled={busy}>
            {removing ? "Verify and remove" : "Verify authenticator"}
          </Button>
          {enrollment && (
            <Button variant="quiet" disabled={busy} onClick={() => void discard(enrollment.id)}>
              Cancel setup
            </Button>
          )}
          {removing && (
            <Button
              variant="quiet"
              disabled={busy}
              onClick={() => {
                setRemoving(null);
                setCode("");
              }}
            >
              Cancel removal
            </Button>
          )}
        </form>
      )}
    </div>
  );
}
