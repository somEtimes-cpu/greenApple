import { readFileSync } from "node:fs";
import { useState } from "react";
import { fireEvent, render, screen, cleanup } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { z } from "zod";
import { AuthProvider, useAuth } from "../../app/auth-provider";
import { ApiFailure } from "../../lib/api";

const provider = vi.hoisted(() => ({
  readCredential: vi.fn(),
  readSecurity: vi.fn().mockResolvedValue({ required: false, factors: [] }),
}));
vi.mock("../../lib/auth/provider", () => ({
  createProviderSession: () => ({ ...provider, subscribe: () => () => {}, dispose: () => {} }),
}));
const localStorage = (globalThis as unknown as { jsdom: { window: Window } }).jsdom.window
  .localStorage;
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

test("edited display role does not alter the current bearer or backend authorization", async () => {
  const privatePath = process.env.GREENAPPLE_BROWSER_FIXTURE_PATH;
  let token = "access-private-sentinel";
  let backend: string | undefined;
  let shared = "00000000-0000-4000-8000-000000000002";
  if (privatePath) {
    const fixture = JSON.parse(readFileSync(privatePath, "utf8")) as {
      backend: string;
      projects: Record<string, { roles: { token: string; shared: string } }>;
    };
    token = fixture.projects["desktop-chromium"].roles.token;
    shared = fixture.projects["desktop-chromium"].roles.shared;
    backend = fixture.backend;
  }
  localStorage.clear();
  vi.stubGlobal("localStorage", localStorage);
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  provider.readCredential.mockResolvedValue({
    accessToken: token,
    principal: "viewer",
    revision: 1,
    expiresAt: Date.now() + 3600_000,
  });
  const nativeFetch = globalThis.fetch;
  let exactBearer = false;
  let probes = 0;
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (path === "/api/v1/me")
      return Response.json({
        user: { id: "00000000-0000-4000-8000-000000000001", email: null, display_name: null },
        ledgers: [
          { id: shared, name: "Shared", role: "viewer", base_currency: "USD", timezone: "UTC" },
        ],
      });
    probes += 1;
    exactBearer = (options.headers as Record<string, string>).Authorization === `Bearer ${token}`;
    return backend
      ? nativeFetch(new URL(path, backend), options)
      : Response.json(
          { error: { code: "forbidden", message: "Forbidden.", details: {} } },
          { status: 403 },
        );
  });
  function Display() {
    const auth = useAuth();
    const [edited, edit] = useState(false);
    const [status, result] = useState(0);
    if (auth.state.tag !== "authenticated") return <p>Pending</p>;
    const role = edited ? "owner" : auth.state.me.ledgers[0].role;
    return (
      <>
        <p>{role}</p>
        <button onClick={() => edit(true)}>Edit display</button>
        <button
          onClick={async () => {
            try {
              await auth.request({
                path: `/api/v1/_test/ledgers/${shared}/owner`,
                schema: z.unknown(),
              });
              result(200);
            } catch (error) {
              result(error instanceof ApiFailure ? (error.status ?? 0) : 0);
            }
          }}
        >
          Probe
        </button>
        <output>{status}</output>
      </>
    );
  }
  render(
    <AuthProvider>
      <Display />
    </AuthProvider>,
  );
  await screen.findByText("viewer");
  fireEvent.click(screen.getByText("Edit display"));
  await screen.findByText("owner");
  fireEvent.click(screen.getByText("Probe"));
  await screen.findByText("403");
  expect(probes).toBe(1);
  expect(exactBearer).toBe(true);
});
