"use client";

import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import { z } from "zod";
import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Sheet } from "../../components/ui/dialog";
import { Field, Input, Select } from "../../components/ui/field";
import { ApiFailure } from "../../lib/api";
import type { MeResponse } from "../../lib/me";
import type { MfaFactor } from "../../lib/auth/provider";
import { AuthenticatorCode, FactorSelect, SecuritySettings, securityError } from "./security";
import { ExportAction } from "../exports/export-action";

type Ledger = MeResponse["ledgers"][number];
type Deletion = { kind: "account" } | { kind: "ledger" | "leave"; ledger: Ledger };

export function accountError(error: unknown) {
  if (!(error instanceof ApiFailure)) return securityError(error);
  switch (error.code) {
    case "confirmation_mismatch":
      return "The confirmation did not match. Check the exact text and try again.";
    case "recent_auth_required":
      return "Your verification expired. Enter your password again to continue.";
    case "mfa_required":
      return "Verify your authenticator before continuing.";
    case "last_owner":
      return "You are the last owner. Delete this ledger or arrange another owner before leaving.";
    case "account_deleted":
      return "Your local account has already been deleted. Sign out to finish.";
    case "forbidden":
    case "insufficient_ledger_role":
    case "not_found":
      return "You no longer have permission to perform this action. Sign out and sign in to refresh your access.";
    default:
      return "The deletion could not be confirmed. Check your account before trying again.";
  }
}

function DataSettings() {
  const { state, readSecurity, reauthenticate, request, signOut } = useAuth();
  const [deletion, setDeletion] = useState<Deletion | null>(null);
  const [ledgerId, setLedgerId] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [factors, setFactors] = useState<MfaFactor[] | null>(null);
  const [factorId, setFactorId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    void readSecurity()
      .then((status) => {
        if (!active.current) return;
        const verified = status.factors.filter((factor) => factor.verified);
        setFactors(verified);
        setFactorId(verified[0]?.id ?? "");
      })
      .catch((failure) => {
        if (active.current) setError(accountError(failure));
      });
    return () => {
      active.current = false;
    };
  }, [readSecurity]);
  if (state.tag !== "authenticated") return null;
  const ledgers = state.me.ledgers;
  const ledger = ledgers.find((value) => value.id === ledgerId) ?? ledgers[0];
  const expected = deletion?.kind === "account" ? "DELETE MY DATA" : (deletion?.ledger.name ?? "");
  const label =
    deletion?.kind === "account"
      ? "Delete my data"
      : deletion?.kind === "leave"
        ? "Leave ledger"
        : "Delete ledger";
  function choose(value: Deletion) {
    setDeletion(value);
    setConfirmation("");
    setPassword("");
    setCode("");
    setError(null);
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !deletion || confirmation !== expected || !factors) return;
    setBusy(true);
    setError(null);
    try {
      await reauthenticate(password, factorId || undefined, code || undefined);
      setPassword("");
      setCode("");
      if (!active.current) return;
      const path =
        deletion.kind === "account"
          ? "/api/v1/me"
          : deletion.kind === "leave"
            ? `/api/v1/ledgers/${deletion.ledger.id}/members/${state.tag === "authenticated" ? state.me.user.id : ""}`
            : `/api/v1/ledgers/${deletion.ledger.id}`;
      await request({
        path,
        method: "DELETE",
        ...(deletion.kind === "leave" ? {} : { json: { confirmation } }),
        schema: z.undefined(),
      });
      // The root logout boundary clears every private workspace before provider cleanup.
      await signOut();
    } catch (failure) {
      if (active.current) setError(accountError(failure));
      if (failure instanceof ApiFailure && failure.code === "account_deleted") await signOut();
    } finally {
      if (active.current) {
        setBusy(false);
        setPassword("");
        setCode("");
      }
    }
  }
  return (
    <div className="space-y-4">
      <ExportAction />
      {error && <p role="alert">{error}</p>}
      {!deletion ? (
        <>
          <Field label="Ledger">
            <Select value={ledger?.id ?? ""} onChange={(event) => setLedgerId(event.target.value)}>
              {ledgers.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} ({item.role})
                </option>
              ))}
            </Select>
          </Field>
          {ledger && (
            <div className="space-y-3">
              <p>
                Your role: {ledger.role}. Leaving removes your access and keeps the ledger’s data.
              </p>
              <Button variant="secondary" onClick={() => choose({ kind: "leave", ledger })}>
                Leave ledger
              </Button>{" "}
              {ledger.role === "owner" && (
                <Button variant="danger" onClick={() => choose({ kind: "ledger", ledger })}>
                  Delete ledger
                </Button>
              )}
            </div>
          )}
          <p>
            Delete my data removes your local account and ledgers where you are the sole owner.
            Shared ledgers remain with their other owners.
          </p>
          <Button variant="danger" onClick={() => choose({ kind: "account" })}>
            Delete my data
          </Button>
        </>
      ) : (
        <form aria-label={label} onSubmit={submit} className="space-y-4" aria-busy={busy}>
          <h3>{label}</h3>
          <p>
            {deletion.kind === "account"
              ? "This permanently deletes your local account and sole-owner ledgers, including their transactions and private evidence. Shared ledger records remain with their other owners, and your access is removed. Your Supabase sign-in account remains; contact your operator to delete it separately."
              : deletion.kind === "leave"
                ? "This removes your access only. Ledger records and evidence remain. The last owner cannot leave."
                : "This permanently deletes the entire ledger for every member, including transactions and private evidence."}
          </p>
          {deletion.kind !== "leave" && (
            <p>
              Deletion cannot be undone. Private file cleanup may finish after sign-out; backup
              retention is managed separately by your operator.
            </p>
          )}
          <Field label={`Type ${expected} to confirm`}>
            <Input
              value={confirmation}
              autoComplete="off"
              disabled={busy}
              onChange={(event) => setConfirmation(event.target.value)}
              required
            />
          </Field>
          <Field label="Current password" hint="Verify your sign-in again before continuing.">
            <Input
              type="password"
              autoComplete="current-password"
              value={password}
              disabled={busy}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </Field>
          {factors && factors.length > 0 && (
            <>
              <FactorSelect
                factors={factors}
                value={factorId}
                onChange={setFactorId}
                disabled={busy}
              />
              <AuthenticatorCode code={code} onChange={setCode} disabled={busy} />
            </>
          )}
          <Button
            type="submit"
            variant="danger"
            disabled={
              busy ||
              !factors ||
              confirmation !== expected ||
              !password ||
              (!!factors.length && !/^\d{6}$/.test(code))
            }
          >
            Confirm {label.toLowerCase()}
          </Button>{" "}
          <Button
            variant="quiet"
            disabled={busy}
            onClick={() => {
              setDeletion(null);
              setPassword("");
              setCode("");
              setConfirmation("");
            }}
          >
            Cancel
          </Button>
        </form>
      )}
    </div>
  );
}

export function AccountSettings() {
  const [sheet, setSheet] = useState<"security" | "data" | null>(null);
  function openSheet(event: MouseEvent<HTMLButtonElement>, next: "security" | "data") {
    const menu = event.currentTarget.closest("details");
    if (menu) {
      menu.open = false;
      menu.querySelector("summary")?.focus();
    }
    setSheet(next);
  }
  return (
    <>
      <button type="button" onClick={(event) => openSheet(event, "security")}>
        Security
      </button>
      <button type="button" onClick={(event) => openSheet(event, "data")}>
        Data &amp; account
      </button>
      {sheet &&
        createPortal(
          <Sheet
            open
            title={sheet === "security" ? "Security" : "Data & account"}
            onClose={() => setSheet(null)}
          >
            {sheet === "security" ? <SecuritySettings /> : <DataSettings />}
          </Sheet>,
          document.body,
        )}
    </>
  );
}
