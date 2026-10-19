import { z } from "zod";
import { afterEach, expect, test, vi } from "vitest";
import { requestApi } from "../../lib/api";

afterEach(() => vi.unstubAllGlobals());

test("test_target_error_code_survives_shared_transport", async () => {
  const credential = {
    accessToken: "synthetic-test-only",
    principal: "synthetic-user",
    revision: 1,
    expiresAt: Date.now() + 3600_000,
  };
  const authenticatedWiring = {
    readCredential: vi.fn().mockResolvedValue(credential),
    reconcile: vi.fn(),
    isCurrent: (revision?: number) => revision === undefined || revision === credential.revision,
  };
  const options = {
    path: "/api/v1/ledgers/00000000-0000-4000-8000-000000000001/monthly-targets",
    method: "POST" as const,
    json: { month: "2026-09", currency: "USD", target_amount: "0" },
    schema: z.unknown(),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      Response.json(
        {
          error: {
            code: "monthly_target_conflict",
            message: "Monthly reference already exists.",
            details: {},
          },
        },
        { status: 409 },
      ),
    ),
  );

  await expect(requestApi(options, authenticatedWiring)).rejects.toMatchObject({
    name: "ApiFailure",
    kind: "http",
    status: 409,
    code: "monthly_target_conflict",
  });
});
