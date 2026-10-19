import type { BrowserContext } from "@playwright/test";
import type { MonthlyTarget } from "../../features/targets/contracts";

type Outcome = {
  status?: number;
  code?: string;
  abort?: boolean;
  malformed?: boolean;
  wait?: Promise<void>;
};
export async function targetResources(context: BrowserContext, issuedTokens: Set<string>) {
  const records = new Map<string, MonthlyTarget>();
  const controls = {
    records,
    reads: 0,
    writes: [] as string[],
    bearerCorrect: true,
    cookies: 0,
    fixedRequest: true,
    queue: [] as Outcome[],
  };
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/monthly-targets(?:[/?]|$)/, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const itemId = url.pathname.split("/")[6];
    const bearer = request.headers().authorization ?? "";
    controls.bearerCorrect &&= bearer.startsWith("Bearer ") && issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    const body = request.postData()
      ? (request.postDataJSON() as Record<string, string | null>)
      : null;
    const month = url.searchParams.get("month") ?? body?.month ?? "";
    const currency = url.searchParams.get("currency") ?? body?.currency ?? "";
    const key = `${url.pathname.split("/")[4]}/${month}/${currency}`;
    if (method === "GET") {
      controls.reads += 1;
      controls.fixedRequest &&= !body && [...url.searchParams.keys()].join() === "month,currency";
    } else controls.writes.push(method);
    const outcome = controls.queue.shift() ?? {};
    const headers = { "cache-control": "no-store", "retry-after": "1" };
    if (outcome.status) {
      await outcome.wait;
      await route.fulfill({
        status: outcome.status,
        headers,
        json: {
          error: { code: outcome.code, message: "target-private-error-sentinel", details: {} },
        },
      });
      return;
    }
    let response: unknown;
    if (method === "GET") response = { month, currency, target: records.get(key) ?? null };
    else if (method === "DELETE") {
      const entry = [...records].find(([, target]) => target.id === itemId);
      if (entry) records.delete(entry[0]);
      controls.fixedRequest &&= body === null;
      response = { cleared: true };
    } else {
      const entry = itemId ? [...records].find(([, target]) => target.id === itemId) : undefined;
      const original = entry?.[1];
      const [whole, fraction = ""] = (body?.target_amount ?? original?.target_amount ?? "0").split(
        ".",
      );
      const target: MonthlyTarget = {
        id: original?.id ?? crypto.randomUUID(),
        month: original?.month ?? month,
        currency: original?.currency ?? currency,
        target_amount: `${whole}.${fraction.padEnd(4, "0")}`,
        notes: body && Object.hasOwn(body, "notes") ? body.notes : (original?.notes ?? null),
        created_at: "2026-09-01T00:00:00.000000Z",
        updated_at: "2026-09-01T00:00:00.000000Z",
      };
      records.set(entry?.[0] ?? key, target);
      response = target;
    }
    await outcome.wait;
    if (outcome.abort) await route.abort("failed");
    else
      await route.fulfill({
        status: method === "POST" ? 201 : 200,
        headers,
        json: outcome.malformed ? {} : response,
      });
  });
  return controls;
}
