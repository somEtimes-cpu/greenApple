import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { AuthState } from "../../lib/auth/session";
import { AuthProvider } from "../../app/auth-provider";
import { AuthView } from "../../app/auth-view";
import { OAuthCallbackView } from "../../app/auth/callback/callback-view";

const controlled = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  listeners: new Set<() => void>(),
  replace: vi.fn(),
  signIn: vi.fn(),
  startOAuth: vi.fn(),
  completeOAuth: vi.fn(),
  retry: vi.fn(),
  signOut: vi.fn(),
  start: vi.fn(),
  dispose: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: controlled.replace }) }));
vi.mock("../../lib/auth/session", async (load) => ({
  ...(await load<typeof import("../../lib/auth/session")>()),
  createSessionCoordinator: () => ({
    start: controlled.start,
    dispose: controlled.dispose,
    getSnapshot: () => controlled.state,
    subscribe: (listener: () => void) => {
      controlled.listeners.add(listener);
      return () => controlled.listeners.delete(listener);
    },
    signIn: controlled.signIn,
    startOAuth: controlled.startOAuth,
    completeOAuth: controlled.completeOAuth,
    retry: controlled.retry,
    signOut: controlled.signOut,
    request: vi.fn(),
  }),
}));
const me = {
  user: {
    id: "00000000-0000-4000-8000-000000000001",
    email: "synthetic@example.invalid",
    display_name: "<script>display only</script>",
  },
  ledgers: [
    {
      id: "00000000-0000-4000-8000-000000000002",
      name: "Shared",
      role: "viewer" as const,
      base_currency: "EUR",
      timezone: "UTC",
    },
    {
      id: "00000000-0000-4000-8000-000000000003",
      name: "Personal",
      role: "owner" as const,
      base_currency: "USD",
      timezone: "America/Chicago",
    },
  ],
};
function emit(state: AuthState) {
  act(() => {
    controlled.state = state;
    for (const listener of controlled.listeners) listener();
  });
}
function view(route: "login" | "app" = "app") {
  return (
    <AuthProvider>
      <AuthView route={route} />
    </AuthProvider>
  );
}
beforeEach(() => {
  controlled.state = { tag: "initializing", pending: false };
  controlled.listeners.clear();
  controlled.signIn.mockResolvedValue(undefined);
  controlled.signOut.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

test.each(["initializing", "bootstrapping"] as const)(
  "%s never reveals private children or redirects",
  (tag) => {
    controlled.state = { tag, pending: false };
    render(view());
    expect(screen.getByRole("status").textContent?.length).toBeGreaterThan(0);
    expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
    expect(controlled.replace).not.toHaveBeenCalled();
  },
);

test("only resolved unauthenticated app replaces to fixed login once", () => {
  const root = render(view());
  emit({ tag: "unauthenticated", pending: false });
  root.rerender(view());
  expect(controlled.replace).toHaveBeenCalledTimes(1);
  expect(controlled.replace).toHaveBeenCalledWith("/login");
});

test("login does not redirect until me; stable recovery states stay put", () => {
  render(view("login"));
  emit({ tag: "bootstrapping", pending: false });
  expect(controlled.replace).not.toHaveBeenCalled();
  emit({ tag: "provisioning_conflict", pending: false });
  expect(screen.getByRole("alert").textContent).toContain("Your account setup needs attention.");
  expect(controlled.replace).not.toHaveBeenCalled();
  emit({ tag: "authenticated", pending: false, me });
  expect(controlled.replace).toHaveBeenCalledWith("/");
});

test.each(["login", "app"] as const)(
  "%s invite-only screen hides data and offers only sign-out",
  (route) => {
    controlled.state = { tag: "not_invited", pending: false };
    render(view(route));
    expect(screen.getByRole("alert").textContent).toContain("This app is invite-only");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
    expect(screen.queryByText(me.user.display_name)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(controlled.signOut).toHaveBeenCalledTimes(1);
    expect(controlled.replace).not.toHaveBeenCalled();
  },
);

test("ordered memberships are display-only, escaped and continuously mounted on refresh", () => {
  controlled.state = { tag: "authenticated", me, pending: false };
  const root = render(view());
  const shell = screen.getByRole("list", { name: "Ledgers" });
  expect(shell.textContent!.indexOf("Shared") < shell.textContent!.indexOf("Personal")).toBe(true);
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(root.container.querySelector("script")).toBeNull();
  emit({ tag: "authenticated", me, pending: false });
  expect(screen.getByRole("list", { name: "Ledgers" })).toBe(shell);
});

test("password form is labeled, masked, disabled during one owned submit, and cleared after failure", async () => {
  controlled.state = { tag: "unauthenticated", pending: false };
  render(view("login"));
  const email = screen.getByLabelText("Email");
  const password = screen.getByLabelText("Password") as HTMLInputElement;
  expect(email.getAttribute("autocomplete")).toBe("email");
  expect(password.type).toBe("password");
  expect(password.autocomplete).toBe("current-password");
  let resolve!: () => void;
  controlled.signIn.mockReturnValueOnce(
    new Promise<void>((done) => {
      resolve = done;
    }),
  );
  fireEvent.change(email, { target: { value: "synthetic@example.invalid" } });
  fireEvent.change(password, { target: { value: "password-private-sentinel" } });
  fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
  await vi.waitFor(() => expect(controlled.signIn).toHaveBeenCalledTimes(1));
  emit({ tag: "authenticating", pending: true });
  expect((screen.getByRole("button", { name: "Signing in…" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  fireEvent.submit(screen.getByRole("form", { name: "Sign in" }));
  await act(async () => {
    resolve();
  });
  emit({ tag: "unauthenticated", reason: "invalid_credentials", pending: false });
  expect(controlled.signIn).toHaveBeenCalledTimes(1);
  expect(password.value.length).toBe(0);
  expect(screen.getByRole("alert").textContent).toContain(
    "That email and password don’t match. Try again.",
  );
});

test("outage has bounded cooldown and no previous private shell; logout stays usable", async () => {
  vi.useFakeTimers();
  controlled.state = {
    tag: "temporarily_unavailable",
    reason: "verification",
    retryAt: Date.now() + 1000,
    pending: false,
  };
  render(view());
  expect(screen.getByRole("alert").textContent).toContain(
    "We can’t verify sign-ins right now. Try again in a moment.",
  );
  expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
  expect((screen.getByRole("button", { name: "Retry" }) as HTMLButtonElement).disabled).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(controlled.retry).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(controlled.signOut).toHaveBeenCalledTimes(1);
  expect(controlled.replace).not.toHaveBeenCalled();
});

test("logout presentation removes private shell before pending cleanup settles", () => {
  controlled.state = { tag: "authenticated", me, pending: false };
  render(view());
  emit({ tag: "unauthenticated", reason: "signed_out", pending: true });
  expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
  expect(controlled.replace).toHaveBeenCalledWith("/login");
});

test("provider unavailable removes ledger children and offers no entry bypass", () => {
  controlled.state = { tag: "authenticated", me, pending: false };
  render(
    <AuthProvider>
      <AuthView route="app">
        <p>Private ledger data</p>
      </AuthView>
    </AuthProvider>,
  );
  emit({ tag: "temporarily_unavailable", reason: "provider", retryAt: 0, pending: false });
  expect(screen.getByRole("alert").textContent).toContain("Sign-in isn’t available right now");
  expect(screen.queryByText("Private ledger data")).toBeNull();
  expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([
    "Retry",
    "Sign out",
  ]);
  emit({ tag: "temporarily_unavailable", reason: "provider", retryAt: 0, pending: true });
  const signOut = screen.getByRole("button", { name: "Sign out" }) as HTMLButtonElement;
  expect(signOut.disabled).toBe(false);
  fireEvent.click(signOut);
  expect(controlled.signOut).toHaveBeenCalledTimes(1);
});

test("failed provider cleanup offers a non-submit sign-out retry", () => {
  controlled.state = { tag: "unauthenticated", reason: "cleanup_failed", pending: false };
  render(view("login"));
  const retry = screen.getByRole("button", { name: "Sign out" });
  expect(retry.getAttribute("type")).toBe("button");
  fireEvent.click(retry);
  expect(controlled.signOut).toHaveBeenCalledTimes(1);
  expect(controlled.signIn).not.toHaveBeenCalled();
});

test("root subscription disposes its lifetime on unmount", () => {
  const root = render(view());
  expect(controlled.start).toHaveBeenCalledTimes(1);
  root.unmount();
  expect(controlled.dispose).toHaveBeenCalledTimes(1);
  expect(controlled.listeners.size).toBe(0);
});

test("protected children are hidden until verification and do not duplicate the default ledger shell", () => {
  const content = (
    <AuthProvider>
      <AuthView route="app">
        <p>Protected synthetic content</p>
      </AuthView>
    </AuthProvider>
  );
  render(content);
  expect(screen.queryByText("Protected synthetic content")).toBeNull();
  emit({ tag: "authenticated", me, pending: false });
  expect(
    screen.getByText("Protected synthetic content") !== null &&
      screen.queryByRole("list", { name: "Ledgers" }) === null &&
      screen.getAllByRole("main").length === 1 &&
      screen.getAllByRole("button", { name: "Sign out" }).length === 1,
  ).toBe(true);
});
test("workspace lock closes all private account and ledger presentation with draft-loss copy", () => {
  controlled.state = { tag: "authenticated", me, pending: false };
  render(
    <AuthProvider>
      <AuthView route="app" workspaceLocked>
        <p>Protected synthetic content</p>
      </AuthView>
    </AuthProvider>,
  );
  expect(
    screen.queryByText("Protected synthetic content") === null &&
      screen.queryByText(me.user.display_name) === null &&
      screen.queryByRole("list", { name: "Ledgers" }) === null &&
      screen.getByRole("alert").textContent?.includes("clears this tab’s draft"),
  ).toBe(true);
});

test("each ledger has one full-row button with its metadata and unchanged accessible name", async () => {
  const { TransactionWorkspaceProvider } = await import("../../features/transactions/workspace");
  controlled.state = { tag: "authenticated", me, pending: false };
  render(
    <AuthProvider>
      <TransactionWorkspaceProvider>
        <AuthView route="app" ledgerActions />
      </TransactionWorkspaceProvider>
    </AuthProvider>,
  );
  for (const ledger of me.ledgers) {
    const button = screen.getByRole("button", { name: `Open ledger: ${ledger.name}` });
    expect(button.textContent).toContain(
      `${ledger.role}, ${ledger.base_currency}, ${ledger.timezone}`,
    );
    expect(within(button.closest("li")!).getAllByRole("button")).toHaveLength(1);
  }
});

test("Continue with Google is a labeled, keyboard-reachable button outside the password submit", () => {
  controlled.state = { tag: "unauthenticated", pending: false };
  render(view("login"));
  const google = screen.getByRole("button", { name: "Continue with Google" }) as HTMLButtonElement;
  expect(google.type).toBe("button");
  expect(google.className).toContain("ui-button-secondary");
  fireEvent.click(google);
  expect(controlled.startOAuth).toHaveBeenCalledTimes(1);
  expect(controlled.signIn).not.toHaveBeenCalled();
  emit({ tag: "authenticating", pending: true });
  expect(
    (screen.getByRole("button", { name: "Continue with Google" }) as HTMLButtonElement).disabled,
  ).toBe(true);
});

test.each([
  ["oauth_failed", "Google sign-in didn’t finish. Try again."],
  ["oauth_not_invited", "This app is invite-only. Ask the person who runs it for access."],
] as const)("a Google %s outcome is explained in plain language", (reason, text) => {
  controlled.state = { tag: "unauthenticated", reason, pending: false };
  render(view("login"));
  expect(screen.getByRole("alert").textContent).toBe(text);
  expect(screen.getByRole("button", { name: "Continue with Google" })).toBeTruthy();
});

test("the callback strips its code from the address bar and completes once the session starts", () => {
  window.history.replaceState(null, "", "/auth/callback?code=synthetic-code&sb_flow_id=x");
  render(
    <AuthProvider>
      <OAuthCallbackView />
    </AuthProvider>,
  );
  expect(window.location.pathname + window.location.search).toBe("/auth/callback");
  expect(controlled.completeOAuth).not.toHaveBeenCalled();
  emit({ tag: "unauthenticated", pending: false });
  expect(controlled.completeOAuth).toHaveBeenCalledWith({ code: "synthetic-code" });
  emit({ tag: "authenticating", pending: true });
  emit({ tag: "mfa_required", factors: [], pending: false });
  expect(controlled.completeOAuth).toHaveBeenCalledTimes(1);
  window.history.replaceState(null, "", "/");
});
