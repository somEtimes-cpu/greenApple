import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AccountSettings } from "../../features/account/account-settings";
import { ApiFailure } from "../../lib/api";
import { MfaPolicyFailure, type AuthState } from "../../lib/auth/session";
import { TopBar } from "../../components/ui/top-bar";
import { evidenceEnvironment } from "./evidence-support";
import { MfaChallenge } from "../../features/account/security";
import { ProviderFailure } from "../../lib/auth/provider";

const auth = vi.hoisted(() => ({
  state: {} as AuthState,
  readSecurity: vi.fn(),
  enrollFactor: vi.fn(),
  discardFactor: vi.fn(),
  verifyFactor: vi.fn(),
  removeFactor: vi.fn(),
  reauthenticate: vi.fn(),
  request: vi.fn(),
  signOut: vi.fn(),
  workspace: null as unknown as ReturnType<typeof evidenceEnvironment>,
}));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => auth.workspace.scope,
}));
const ledger = {
  id: "00000000-0000-4000-8000-000000000002",
  name: "Personal",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "UTC",
};
beforeEach(() => {
  auth.workspace = evidenceEnvironment();
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = false;
    },
  });
  auth.state = {
    tag: "authenticated",
    pending: false,
    me: {
      user: {
        id: "00000000-0000-4000-8000-000000000001",
        email: "synthetic@example.invalid",
        display_name: null,
      },
      ledgers: [ledger],
    },
  };
  auth.readSecurity.mockResolvedValue({ required: false, factors: [] });
  auth.reauthenticate.mockResolvedValue(undefined);
  auth.request.mockResolvedValue(undefined);
  auth.signOut.mockResolvedValue(undefined);
  auth.enrollFactor.mockResolvedValue({
    id: "factor-id",
    qrCode: "data:image/svg+xml;utf8,synthetic",
    secret: "setup-private-sentinel",
  });
  auth.verifyFactor.mockResolvedValue(undefined);
  auth.discardFactor.mockResolvedValue(undefined);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 404 })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});
async function data() {
  render(<AccountSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Data & account" }));
  await waitFor(() => expect(auth.readSecurity).toHaveBeenCalled());
}

test("MFA code has an accessible name and is editable again after an invalid code", async () => {
  const factors = [{ id: "factor-id", name: "Authenticator", verified: true }];
  auth.state = { tag: "mfa_required", factors, pending: false };
  auth.verifyFactor.mockRejectedValueOnce(new ProviderFailure("invalid_code"));
  render(<MfaChallenge factors={factors} />);
  const code = screen.getByRole("textbox", {
    name: "Authenticator code",
  }) as HTMLInputElement;
  expect(code.disabled || code.readOnly).toBe(false);
  fireEvent.change(code, { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and continue" }));
  await screen.findByRole("alert");
  expect(code.disabled || code.readOnly).toBe(false);
  fireEvent.change(code, { target: { value: "234567" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and continue" }));
  await waitFor(() => expect(auth.verifyFactor).toHaveBeenLastCalledWith("factor-id", "234567"));
});

test("ledger deletion requires exact confirmation and explicit reauthentication before request, then signs out", async () => {
  await data();
  fireEvent.click(screen.getByRole("button", { name: "Delete ledger" }));
  fireEvent.change(screen.getByLabelText(/Type Personal to confirm/), {
    target: { value: "personal" },
  });
  fireEvent.change(screen.getByLabelText(/Current password/), {
    target: { value: "synthetic-password" },
  });
  expect(
    (screen.getByRole("button", { name: "Confirm delete ledger" }) as HTMLButtonElement).disabled,
  ).toBe(true);
  fireEvent.change(screen.getByLabelText(/Type Personal to confirm/), {
    target: { value: "Personal" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete ledger" }));
  await waitFor(() => expect(auth.signOut).toHaveBeenCalledTimes(1));
  expect(
    auth.reauthenticate.mock.invocationCallOrder[0] < auth.request.mock.invocationCallOrder[0],
  ).toBe(true);
  expect(auth.request.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}`,
    method: "DELETE",
    json: { confirmation: "Personal" },
  });
});

test.each(["confirmation_mismatch", "recent_auth_required", "last_owner"])(
  "%s keeps the sheet open and clears password without replay",
  async (code) => {
    auth.request.mockRejectedValueOnce(new ApiFailure("http", 422, code));
    await data();
    fireEvent.click(screen.getByRole("button", { name: "Delete my data" }));
    expect(screen.getByRole("form").textContent?.includes("Supabase sign-in account remains")).toBe(
      true,
    );
    fireEvent.change(screen.getByLabelText(/Type DELETE MY DATA to confirm/), {
      target: { value: "DELETE MY DATA" },
    });
    fireEvent.change(screen.getByLabelText(/Current password/), {
      target: { value: "synthetic-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete my data" }));
    await screen.findByRole("alert");
    expect(auth.request).toHaveBeenCalledTimes(1);
    expect(auth.signOut).not.toHaveBeenCalled();
    expect((screen.getByLabelText(/Current password/) as HTMLInputElement).value === "").toBe(true);
  },
);

test("viewers can leave and export but cannot delete a ledger", async () => {
  if (auth.state.tag === "authenticated") auth.state.me.ledgers[0] = { ...ledger, role: "viewer" };
  await data();
  expect(screen.queryByRole("button", { name: "Delete ledger" })).toBeNull();
  expect(screen.getByRole("button", { name: "Export" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Leave ledger" })).toBeTruthy();
});

test("enrollment secret is cleared on close and verification uses the coordinator", async () => {
  render(<AccountSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Security" }));
  fireEvent.click(await screen.findByRole("button", { name: "Add authenticator" }));
  await screen.findByLabelText("Manual setup key");
  fireEvent.change(screen.getByLabelText(/Authenticator code/), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify authenticator" }));
  await waitFor(() => expect(auth.verifyFactor).toHaveBeenCalledWith("factor-id", "123456"));
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(document.body.innerHTML.includes("setup-private-sentinel")).toBe(false);
});

test("cancel setup discards only the incomplete factor and clears the manual key", async () => {
  render(<AccountSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Security" }));
  fireEvent.click(await screen.findByRole("button", { name: "Add authenticator" }));
  await screen.findByLabelText("Manual setup key");
  fireEvent.click(screen.getByRole("button", { name: "Cancel setup" }));
  await waitFor(() => expect(auth.discardFactor).toHaveBeenCalledWith("factor-id"));
  await waitFor(() => expect(screen.queryByLabelText("Manual setup key")).toBeNull());
});

test("an abandoned incomplete setup can be discarded after reopening security", async () => {
  auth.readSecurity.mockResolvedValue({
    required: false,
    factors: [{ id: "incomplete-id", name: "Authenticator app", verified: false }],
  });
  render(<AccountSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Security" }));
  fireEvent.click(await screen.findByRole("button", { name: "Discard incomplete setup" }));
  await waitFor(() => expect(auth.discardFactor).toHaveBeenCalledWith("incomplete-id"));
  expect(auth.removeFactor).not.toHaveBeenCalled();
});

test("Data settings opens the existing export dialog and restores focus without an availability probe", async () => {
  await data();
  const action = screen.getByRole("button", { name: "Export" });
  action.focus();
  fireEvent.click(action);
  const dialog = screen.getByRole("dialog", { name: "Export transactions" });
  expect(within(dialog).getByRole("combobox", { name: "Format" })).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "Export" })).toHaveLength(1);
  fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
  expect(screen.queryByRole("dialog", { name: "Export transactions" })).toBeNull();
  expect(document.activeElement).toBe(action);
  expect(fetch).not.toHaveBeenCalled();
});

test("security setup stays outside the closed Account menu and returns focus to Account", async () => {
  render(<TopBar activePath="/" accountAction={<AccountSettings />} />);
  const account = screen.getByRole("button", { name: "Account" });
  const menu = account.closest("details")!;
  menu.open = true;
  const security = screen.getByRole("button", { name: "Security" });
  security.focus();
  fireEvent.click(security);
  const dialog = screen.getByRole("dialog", { name: "Security" });
  expect(menu.open).toBe(false);
  expect(dialog.closest("details")).toBeNull();
  fireEvent.click(await within(dialog).findByRole("button", { name: "Add authenticator" }));
  expect(
    await within(dialog).findByRole("img", { name: "Authenticator setup QR code" }),
  ).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
  expect(document.activeElement).toBe(account);
});

test("a failed policy restoration shows operator guidance and no removal success", async () => {
  auth.readSecurity.mockResolvedValue({
    required: false,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  });
  auth.removeFactor.mockRejectedValueOnce(new MfaPolicyFailure("restore"));
  render(<AccountSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Security" }));
  fireEvent.click(await screen.findByRole("button", { name: "Remove Authenticator" }));
  fireEvent.change(screen.getByLabelText(/Authenticator code/), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and remove" }));
  expect((await screen.findByRole("alert")).textContent?.includes("Contact your operator")).toBe(
    true,
  );
  expect(screen.queryByText("Authenticator removed.")).toBeNull();
});

test("leaving a ledger removes only the current membership after verification", async () => {
  await data();
  fireEvent.click(screen.getByRole("button", { name: "Leave ledger" }));
  fireEvent.change(screen.getByLabelText(/Type Personal to confirm/), {
    target: { value: "Personal" },
  });
  fireEvent.change(screen.getByLabelText(/Current password/), {
    target: { value: "synthetic-password" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Confirm leave ledger" }));
  await waitFor(() => expect(auth.signOut).toHaveBeenCalledTimes(1));
  expect(auth.request.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}/members/00000000-0000-4000-8000-000000000001`,
    method: "DELETE",
  });
  expect(auth.request.mock.calls[0][0].json).toBeUndefined();
});
