import { act, cleanup, render, screen } from "@testing-library/react";
import { StrictMode, useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AuthProvider, useAuth } from "../../app/auth-provider";
import type { AuthState } from "../../lib/auth/session";
const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  listeners: new Set<() => void>(),
  created: vi.fn(),
  start: vi.fn(),
  dispose: vi.fn(),
  request: vi.fn(),
}));
vi.mock("../../lib/auth/session", async (load) => ({
  ...(await load<typeof import("../../lib/auth/session")>()),
  createSessionCoordinator: () => {
    control.created();
    return {
      getSnapshot: () => control.state,
      subscribe: (listener: () => void) => {
        control.listeners.add(listener);
        return () => control.listeners.delete(listener);
      },
      start: control.start,
      dispose: control.dispose,
      signIn: async () => {},
      retry: () => {},
      signOut: async () => {},
      request: control.request,
    };
  },
}));
const me = {
  user: { id: "00000000-0000-4000-8000-000000000001", email: null, display_name: null },
  ledgers: [
    {
      id: "00000000-0000-4000-8000-000000000002",
      name: "Ledger",
      role: "owner" as const,
      base_currency: "USD",
      timezone: "UTC",
    },
  ],
};
function emit(state: AuthState) {
  control.state = state;
  for (const listener of control.listeners) listener();
}
beforeEach(() => {
  control.state = { tag: "initializing", pending: false };
  control.listeners.clear();
});
afterEach(cleanup);

test("observer sees every batched intermediate transition and clears before new-account render", () => {
  const observed: string[] = [];
  const rendered: string[] = [];
  let retained = false;
  let leak = false;
  function Probe() {
    const auth = useAuth();
    const { observeState } = auth;
    useLayoutEffect(
      () =>
        observeState((state) => {
          observed.push(state.tag);
          if (state.tag !== "authenticated") retained = false;
          if (state.tag === "authenticated" && state.me.user.id === me.user.id) retained = true;
        }),
      [observeState],
    );
    if (auth.state.tag === "authenticated" && auth.state.me.user.id !== me.user.id && retained)
      leak = true;
    rendered.push(auth.state.tag);
    return <p>{auth.state.tag}</p>;
  }
  render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  );
  expect(observed[0] === "initializing").toBe(true);
  act(() => emit({ tag: "authenticated", pending: false, me }));
  act(() => {
    emit({ tag: "unauthenticated", pending: false });
    expect(retained).toBe(false);
    emit({ tag: "authenticating", pending: true });
    emit({
      tag: "authenticated",
      pending: false,
      me: { ...me, user: { ...me.user, id: me.ledgers[0].id } },
    });
  });
  expect(observed.slice(-3).join() === "unauthenticated,authenticating,authenticated").toBe(true);
  expect(
    !leak && rendered.at(-1) === "authenticated" && control.created.mock.calls.length === 1,
  ).toBe(true);
});
test("immediate registration and unregister share root lifetime; disposal invalidates", () => {
  let auth!: ReturnType<typeof useAuth>;
  const observed: string[] = [];
  function Probe() {
    auth = useAuth();
    return null;
  }
  const root = render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  );
  let unsubscribe!: () => void;
  act(() => {
    unsubscribe = auth.observeState((state) => observed.push(state.tag));
  });
  expect(observed.length === 1).toBe(true);
  act(() =>
    emit({ tag: "temporarily_unavailable", reason: "verification", retryAt: 0, pending: false }),
  );
  expect(observed.at(-1) === "temporarily_unavailable").toBe(true);
  unsubscribe();
  const count = observed.length;
  act(() => emit({ tag: "unauthenticated", pending: false }));
  expect(observed.length === count).toBe(true);
  const disposal: string[] = [];
  act(() => {
    auth.observeState((state) => disposal.push(state.tag));
  });
  root.unmount();
  expect(disposal.at(-1) === "unauthenticated" && control.listeners.size === 0).toBe(true);
});
test("Strict Mode lifetimes unsubscribe without keeping private observers", () => {
  const active = new Set<symbol>();
  let last = "";
  function Probe() {
    const { observeState } = useAuth();
    useLayoutEffect(() => {
      const key = Symbol();
      active.add(key);
      const off = observeState((state) => {
        last = state.tag;
      });
      return () => {
        off();
        active.delete(key);
      };
    }, [observeState]);
    return null;
  }
  const root = render(
    <StrictMode>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </StrictMode>,
  );
  expect(active.size === 1 && control.listeners.size === 1).toBe(true);
  act(() => emit({ tag: "authenticated", pending: false, me }));
  expect(last === "authenticated").toBe(true);
  root.unmount();
  expect(active.size === 0 && control.listeners.size === 0).toBe(true);
});
test("observer failure closes private rendering and requests without exposing its error", async () => {
  let auth!: ReturnType<typeof useAuth>;
  const safe: string[] = [];
  function Probe() {
    auth = useAuth();
    return <p>Private child</p>;
  }
  render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  );
  act(() => {
    auth.observeState((state) => safe.push(state.tag));
    auth.observeState((state) => {
      if (state.tag === "authenticated") throw new Error("private-sentinel");
    });
  });
  act(() => emit({ tag: "authenticated", pending: false, me }));
  expect(screen.queryByText("Private child") === null && safe.at(-1) === "auth_error").toBe(true);
  expect(
    auth.getSnapshot().tag === "auth_error" &&
      !document.body.textContent?.includes("private-sentinel"),
  ).toBe(true);
  const outcome = await auth
    .request({ path: "/api/v1/me", schema: (await import("../../lib/me")).MeResponseSchema })
    .catch((error: unknown) => error);
  expect(outcome instanceof Error && control.request.mock.calls.length === 0).toBe(true);
});
