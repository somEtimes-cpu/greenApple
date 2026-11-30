import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MonthlyReportProvider, useMonthlyReport } from "../../features/reports/provider";
import { categoryBarValue } from "../../components/ui/bar-list";
import { MonthlyReportView } from "../../features/reports/monthly-report";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { config } from "../../proxy";
import { reportGold, reportZero } from "../e2e/report-support";

const control = vi.hoisted(() => ({ request: vi.fn() }));
const id = "00000000-0000-4000-8000-000000000001";
const authState = {
  tag: "authenticated" as const,
  pending: false,
  me: {
    user: { id, email: null, display_name: null },
    ledgers: [
      {
        id,
        name: "Synthetic ledger",
        role: "viewer" as const,
        base_currency: "USD",
        timezone: "UTC",
      },
    ],
  },
};
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    getSnapshot: () => authState,
    request: control.request,
    signOut: async () => {},
    observeState: (listener: (value: typeof authState) => void) => {
      listener(authState);
      return () => {};
    },
  }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/reports" }));
let report!: ReturnType<typeof useMonthlyReport>;
function Probe() {
  const current = useMonthlyReport();
  useLayoutEffect(() => {
    report = current;
  });
  return null;
}
function mount() {
  return render(
    <TransactionWorkspaceProvider>
      <MonthlyReportProvider>
        <Probe />
        <MonthlyReportView />
      </MonthlyReportProvider>
    </TransactionWorkspaceProvider>,
  );
}
function reads() {
  return control.request.mock.calls.filter(([options]) =>
    options.path.includes("/reports/monthly?"),
  );
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((yes) => {
    resolve = yes;
  });
  return { promise, resolve };
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-15T12:00:00Z"));
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : reportGold(
              new URL(options.path, "https://greenapple.invalid").searchParams.get("month")!,
            ),
    ),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("reports inherit the existing nonce CSP route boundary", () => {
  expect(config.matcher.includes("/reports/:path*")).toBe(true);
});

test("report renders separate currencies, exact split totals and current inactive/Unclassified labels accessibly", async () => {
  mount();
  await act(async () => {});
  expect(screen.getByRole("heading", { name: "Monthly cash flow" })).toBeTruthy();
  expect(screen.getByText("Each currency is shown on its own.")).toBeTruthy();
  const usd = screen.getByRole("region", { name: "USD cash flow" });
  const eur = screen.getByRole("region", { name: "EUR cash flow" });
  expect(within(usd).getByRole("list", { name: "USD category cash flow" })).toBeTruthy();
  expect(within(eur).getByRole("list", { name: "EUR category cash flow" })).toBeTruthy();
  expect(within(usd).getByText("+$0.8001")).toBeTruthy();
  expect(within(usd).getAllByText("$0.1501").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Unclassified").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Inactive").length).toBeGreaterThan(0);
  expect(within(usd).getAllByText("Renamed shared category").length).toBeGreaterThan(0);
  expect(screen.queryByText(/current category labels/i)).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Applied month: 2026-09");
  expect(
    within(screen.getByRole("region", { name: "September 2026 USD summary" }))
      .getAllByRole("term")
      .map((cell) => cell.textContent),
  ).toEqual(["Money out", "Money in", "Net"]);
});

test("invalid month focuses its described error and preserves applied totals without another request", async () => {
  mount();
  await act(async () => {});
  const current = report.getSnapshot().resource;
  const count = reads().length;
  const month = screen.getByLabelText("Month");
  fireEvent.change(month, { target: { value: "" } });
  fireEvent.submit(screen.getByRole("form", { name: "Report controls" }));
  await act(async () => {});
  expect(document.activeElement).toBe(month);
  expect(month.getAttribute("aria-invalid")).toBe("true");
  expect(month.getAttribute("aria-describedby")).toContain("report-month-error");
  expect(document.getElementById("report-month-error")?.textContent).toBeTruthy();
  expect(report.getSnapshot().resource).toBe(current);
  expect(report.getSnapshot().appliedMonth).toBe("2026-09");
  expect(reads()).toHaveLength(count);
});

test("month auto-applies, preserves focus and suppresses superseded totals before icon refresh", async () => {
  mount();
  await act(async () => {});
  const next = deferred<unknown>();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(await next.promise),
  );
  const month = screen.getByLabelText("Month");
  month.focus();
  fireEvent.change(month, { target: { value: "2026-10" } });
  await act(async () => {});
  expect(screen.queryByRole("button", { name: "Apply month" })).toBeNull();
  expect(document.activeElement).toBe(month);
  expect(screen.queryByText("+$0.8001")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Loading report");
  fireEvent.change(month, { target: { value: "2026-11" } });
  await act(async () => {});
  await act(async () => {
    next.resolve(reportGold("2026-10"));
  });
  expect((month as HTMLInputElement).value).toBe("2026-11");
  expect(report.getSnapshot().appliedMonth).toBe("2026-11");
  const refresh = screen.getByRole("button", { name: "Refresh" });
  refresh.focus();
  fireEvent.click(refresh);
  await act(async () => {});
  expect(refresh.querySelector("svg")).toBeTruthy();
  expect(refresh.textContent).toBe("");
  expect(document.activeElement).toBe(refresh);
  expect(reads().at(-1)?.[0].path.endsWith("month=2026-11")).toBe(true);
});

test("empty month differs from zero transactions and fixed state conflict allows explicit retry", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : { month: "2026-09", transaction_count: "0", currencies: [] },
    ),
  );
  mount();
  await act(async () => {});
  expect(screen.getByText("No transactions this month.")).toBeTruthy();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(reportZero("2026-09")),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  expect(screen.queryByText("No transactions this month.")).toBeNull();
  expect(
    within(screen.getByRole("region", { name: "September 2026 USD summary" })).getByText("Net")
      .nextElementSibling?.textContent,
  ).toBe("$0.00");
  expect(screen.getByText("Nothing categorized in this currency.")).toBeTruthy();
  control.request.mockRejectedValueOnce(
    Object.assign(new ApiFailure("http", 409, "report_state_conflict"), {
      message: "Private backend copy",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  const error = screen.getByRole("alert");
  expect(error.textContent).toContain("Stored transaction state requires correction.");
  expect(document.body.textContent).not.toContain("Private backend copy");
  expect(screen.queryByRole("region", { name: "September 2026 USD summary" })).toBeNull();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(reportGold("2026-09")),
  );
  fireEvent.click(within(error).getByRole("button", { name: "Retry" }));
  await act(async () => {});
  expect(screen.getByText("+$0.8001")).toBeTruthy();
});

test("view preserves signed 34-digit strings and escapes category text", async () => {
  const wire = reportGold("2026-09");
  wire.currencies = [
    {
      ...wire.currencies[1],
      outflows: "9999999999999999999999999999999999.9999",
      net: "-9999999999999999999999999999999999.9999",
      categories: [{ ...wire.currencies[1].categories[0], name: "<img src=x onerror=alert(1)>" }],
    },
  ];
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : wire,
    ),
  );
  mount();
  await act(async () => {});
  expect(screen.getByText("-$9,999,999,999,999,999,999,999,999,999,999,999.9999")).toBeTruthy();
  expect(screen.getAllByText("<img src=x onerror=alert(1)>").length).toBeGreaterThan(0);
  expect(document.querySelector("img")).toBeNull();
});

test("bar scaling is bounded and exact for zero, tiny and 34-digit aggregates", () => {
  expect(categoryBarValue("0.0000", BigInt(0))).toBe(0);
  expect(categoryBarValue("0.0001", BigInt(2))).toBe(5000);
  const maximum = BigInt("99999999999999999999999999999999999999");
  expect(categoryBarValue("9999999999999999999999999999999999.9999", maximum)).toBe(10000);
  expect(categoryBarValue("0.0001", maximum)).toBe(0);
});

test("month arrows read once each and rapid changes discard superseded responses", async () => {
  mount();
  await act(async () => {});
  const baseline = reads().length;
  const late = deferred<unknown>();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(await late.promise),
  );
  const previous = screen.getByRole("button", { name: "Previous month" });
  previous.focus();
  fireEvent.click(previous);
  await act(async () => {});
  expect(reads()).toHaveLength(baseline + 1);
  expect(reads().at(-1)?.[0].path).toContain("month=2026-08");
  const abandoned = reads().at(-1)?.[0].signal;
  expect(document.activeElement).toBe(previous);
  expect(screen.queryByText("+$0.8001")).toBeNull();
  fireEvent.click(previous);
  await act(async () => {});
  expect(reads()).toHaveLength(baseline + 2);
  expect(abandoned.aborted).toBe(true);
  await act(async () => late.resolve(reportGold("2026-08")));
  expect(report.getSnapshot().resource).toMatchObject({ tag: "ready", data: { month: "2026-07" } });
  fireEvent.click(screen.getByRole("button", { name: "Next month" }));
  await act(async () => {});
  expect(reads()).toHaveLength(baseline + 3);
  expect(report.getSnapshot().resource).toMatchObject({ tag: "ready", data: { month: "2026-08" } });
});

test("cooldown arrows retain focus without reads or replay after expiry", async () => {
  mount();
  await act(async () => {});
  control.request.mockRejectedValueOnce(new ApiFailure("http", 503, "report_unavailable", 2));
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  const count = reads().length;
  for (const name of ["Previous month", "Next month"]) {
    const arrow = screen.getByRole("button", { name });
    expect(arrow.getAttribute("aria-disabled")).toBe("true");
    arrow.focus();
    fireEvent.click(arrow);
    expect(document.activeElement).toBe(arrow);
  }
  fireEvent.change(screen.getByLabelText("Month", { exact: true }), {
    target: { value: "2026-12" },
  });
  await act(async () => vi.advanceTimersByTime(30000));
  expect(reads()).toHaveLength(count);
  expect(report.getSnapshot().appliedMonth).toBe("2026-09");
  expect((screen.getByLabelText("Month", { exact: true }) as HTMLInputElement).value).toBe(
    "2026-12",
  );
});

test("response-owned instruments keep currency order, signed readouts and positive-only glow without extra reads", async () => {
  mount();
  await act(async () => {});
  const panels = screen.getAllByRole("region", { name: /September 2026 .* summary/ });
  expect(panels.map((panel) => panel.getAttribute("aria-label"))).toEqual([
    "September 2026 EUR summary",
    "September 2026 USD summary",
  ]);
  expect(
    within(panels[0])
      .getAllByRole("definition")
      .map((value) => value.textContent),
  ).toEqual(["€2.00", "€0.00", "-€2.00"]);
  expect(
    within(panels[1])
      .getAllByRole("definition")
      .map((value) => value.textContent),
  ).toEqual(["$0.3001", "+$1.1002", "+$0.8001"]);
  expect(panels[0].querySelector(".instrument-glow")).toBeNull();
  expect(panels[1].querySelector(".instrument-glow dt")?.textContent).toBe("Net");
  expect(reads()).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("Month", { exact: true }), { target: { value: "" } });
  expect(screen.getByRole("region", { name: "September 2026 USD summary" })).toBeTruthy();
  expect(reads()).toHaveLength(1);
});

test("money in omits exact zero categories while money out keeps every category and exact amount", async () => {
  mount();
  await act(async () => {});
  const out = within(screen.getByRole("list", { name: "USD category cash flow" })).getAllByRole(
    "listitem",
  );
  const incoming = within(screen.getByRole("list", { name: "USD money in" })).getAllByRole(
    "listitem",
  );
  const names = [
    "Renamed shared category",
    "Unclassified",
    "Private outflow category",
    "Private inflow category",
  ];
  expect(out).toHaveLength(4);
  expect(incoming).toHaveLength(2);
  names.forEach((name, i) => {
    expect(within(out[i]).getByText(name)).toBeTruthy();
  });
  expect(
    out.map((row) =>
      within(row)
        .getAllByRole("definition")
        .map((value) => value.textContent),
    ),
  ).toEqual([
    ["$0.05", "+$0.9752"],
    ["$0.1501", "-$0.1501"],
    ["$0.10", "-$0.10"],
    ["$0.00", "+$0.075"],
  ]);
  expect(incoming.map((row) => within(row).getByRole("heading").textContent)).toEqual([
    "Renamed shared categoryInactive",
    "Private inflow category",
  ]);
  expect(incoming.map((row) => within(row).getByRole("definition").textContent)).toEqual([
    "+$1.0252",
    "+$0.075",
  ]);
  expect(
    within(screen.getByRole("region", { name: "EUR cash flow" })).getByText(
      "No money came in this month.",
    ),
  ).toBeTruthy();
  expect(screen.queryByRole("list", { name: "EUR money in" })).toBeNull();
  expect(out.map((row) => row.querySelector("meter")?.value)).toEqual([3331, 10000, 6662, 0]);
  expect(
    screen.getByRole("list", { name: "EUR category cash flow" }).querySelector("meter")?.value,
  ).toBe(10000);
  for (const rows of [out, incoming]) expect(within(rows[0]).getByText("Inactive")).toBeTruthy();
  expect(within(out[0]).getByText("Out")).toBeTruthy();
  expect(within(out[0]).getByText("Net")).toBeTruthy();
  expect(within(incoming[0]).getByText("In")).toBeTruthy();
});

test("genuine zero has no glow and empty categories have quiet messages and no lists", async () => {
  mount();
  await act(async () => {});
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(reportZero("2026-09")),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  expect(
    screen
      .getByRole("region", { name: "September 2026 USD summary" })
      .querySelector(".instrument-glow"),
  ).toBeNull();
  expect(screen.getAllByText("Nothing categorized in this currency.")).toHaveLength(1);
  expect(screen.getAllByText("No money came in this month.")).toHaveLength(1);
  expect(screen.queryByRole("list")).toBeNull();
});

test("report content stays neutral through month changes, refresh and retry", async () => {
  mount();
  await act(async () => {});
  const entry = () =>
    document.querySelector(".report-currency-content")?.getAttribute("data-entry");
  expect(entry()).toBe("neutral");
  fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
  await act(async () => {});
  expect(entry()).toBe("neutral");
  fireEvent.click(screen.getByRole("button", { name: "Next month" }));
  await act(async () => {});
  expect(entry()).toBe("neutral");
  fireEvent.change(screen.getByLabelText("Month", { exact: true }), {
    target: { value: "2025-01" },
  });
  await act(async () => {});
  expect(entry()).toBe("neutral");
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(async () => {});
  expect(entry()).toBe("neutral");
  control.request.mockRejectedValueOnce(new ApiFailure("http", 409, "report_state_conflict"));
  fireEvent.click(screen.getByRole("button", { name: "Next month" }));
  await act(async () => {});
  expect(entry()).toBeUndefined();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await act(async () => {});
  expect(entry()).toBe("neutral");
});

test("rapid opposite month changes animate only the accepted response without count-up frames", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const frames = new Map<number, FrameRequestCallback>();
  let sequence = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    frames.set(++sequence, callback);
    return sequence;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  const { unmount } = mount();
  await act(async () => {});
  expect(frames.size).toBe(0);
  const late = deferred<unknown>();
  control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
    options.schema.parse(await late.promise),
  );
  fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
  await act(async () => {});
  expect(frames.size).toBe(0);
  expect(document.querySelector(".report-currency-content")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Next month" }));
  await act(async () => {});
  const accepted = document.querySelector(".report-currency-content");
  expect(accepted?.getAttribute("data-entry")).toBe("neutral");
  await act(async () => late.resolve(reportGold("2026-08")));
  expect(document.querySelector(".report-currency-content")).toBe(accepted);
  expect(screen.queryByRole("region", { name: "August 2026 USD summary" })).toBeNull();
  unmount();
  expect(frames.size).toBe(0);
});

test("reduced motion renders new signed instrument and bar values immediately", async () => {
  const frame = vi.fn();
  vi.stubGlobal("requestAnimationFrame", frame);
  mount();
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
  await act(async () => {});
  expect(
    within(screen.getByRole("region", { name: "August 2026 USD summary" })).getByText("Net")
      .nextElementSibling?.textContent,
  ).toBe("+$0.8001");
  expect(
    within(screen.getByRole("list", { name: "USD category cash flow" })).getByText("$0.1501"),
  ).toBeTruthy();
  expect(frame).not.toHaveBeenCalled();
});

test("control resize updates the sticky currency offset and disconnects on unmount", async () => {
  let measure!: ResizeObserverCallback;
  const observe = vi.fn();
  const disconnect = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: ResizeObserverCallback) {
        measure = callback;
      }
      observe = observe;
      disconnect = disconnect;
    },
  );
  const { unmount } = mount();
  await act(async () => {});
  const controls = screen.getByRole("form", { name: "Report controls" });
  const rect = vi.spyOn(controls, "getBoundingClientRect");
  expect(observe).toHaveBeenCalledWith(controls);
  for (const height of [92, 180]) {
    rect.mockReturnValue({ height } as DOMRect);
    act(() => measure([], {} as ResizeObserver));
    expect(controls.parentElement?.style.getPropertyValue("--report-controls-height")).toBe(
      `${height}px`,
    );
  }
  unmount();
  expect(disconnect).toHaveBeenCalledOnce();
});

test("ledger scope replacement resets month entry to neutral", async () => {
  const other = { ...authState.me.ledgers[0], id: "00000000-0000-4000-8000-000000000099" };
  authState.me.ledgers.push(other);
  function SwitchLedger() {
    const workspace = useTransactionWorkspace();
    return (
      <>
        <button onClick={() => workspace.selectLedger(id)}>Choose initial ledger</button>
        <button onClick={() => workspace.selectLedger(other.id)}>Switch synthetic ledger</button>
      </>
    );
  }
  try {
    render(
      <TransactionWorkspaceProvider>
        <MonthlyReportProvider>
          <MonthlyReportView />
          <SwitchLedger />
        </MonthlyReportProvider>
      </TransactionWorkspaceProvider>,
    );
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "Choose initial ledger" }));
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
    await act(async () => {});
    expect(document.querySelector(".report-currency-content")?.getAttribute("data-entry")).toBe(
      "neutral",
    );
    fireEvent.click(screen.getByRole("button", { name: "Switch synthetic ledger" }));
    await act(async () => {});
    expect(document.querySelector(".report-currency-content")?.getAttribute("data-entry")).toBe(
      "neutral",
    );
    expect(reads().at(-1)?.[0].path).toContain(`/ledgers/${other.id}/`);
  } finally {
    cleanup();
    authState.me.ledgers.pop();
  }
});

test("money in keeps the smallest positive decimal and a 34-digit aggregate exactly", async () => {
  const wire = reportGold("2026-09");
  const currency = wire.currencies[1];
  currency.categories[0].inflows = "0.0001";
  currency.categories[3].inflows = "9999999999999999999999999999999999.9999";
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(
      options.path.includes("/categories?")
        ? { categories: [] }
        : options.path.includes("/payment-methods?")
          ? { payment_methods: [] }
          : wire,
    ),
  );
  mount();
  await act(async () => {});
  const incoming = screen.getByRole("list", { name: "USD money in" });
  expect(within(incoming).getAllByRole("listitem")).toHaveLength(2);
  expect(within(incoming).getByText("+$0.0001")).toBeTruthy();
  expect(
    within(incoming).getByText("+$9,999,999,999,999,999,999,999,999,999,999,999.9999"),
  ).toBeTruthy();
});

test("F5 report figures roll from their last value after loading unmounts them", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const animate = vi.fn().mockImplementation(() => ({ cancel: vi.fn() }));
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
  try {
    mount();
    await act(async () => {});
    animate.mockClear();
    const wire = reportGold("2026-08");
    const usd = wire.currencies[1];
    usd.outflows = "0.4001";
    usd.inflows = "1.2003";
    usd.net = "0.8002";
    usd.categories[0].outflows = "0.1500";
    usd.categories[0].inflows = "1.1253";
    usd.categories[0].net = "0.9753";
    control.request.mockImplementationOnce(async (options: ApiRequest<unknown>) =>
      options.schema.parse(wire),
    );
    fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
    await act(async () => {});
    const finalNames = ["$0.4001", "+$1.2003", "+$0.8002", "$0.15", "+$1.1253", "+$0.9753"];
    for (const name of finalNames) {
      const figure = screen.getByRole("img", { name });
      const calls = animate.mock.calls.filter((_, i) =>
        figure.contains(animate.mock.contexts[i] as Node),
      );
      expect(calls.length, name).toBeGreaterThan(0);
    }
    const net = screen.getByRole("img", { name: "+$0.8002" });
    const netIndex = animate.mock.contexts.findIndex((node) => net.contains(node as Node));
    expect(animate.mock.calls[netIndex]?.[0]).toEqual([
      { transform: "translateY(-10%)" },
      { transform: "translateY(-20%)" },
    ]);
    expect(document.querySelector(".report-currency-content")?.getAttribute("data-entry")).toBe(
      "neutral",
    );
  } finally {
    cleanup();
    Reflect.deleteProperty(Element.prototype, "animate");
  }
});

test("URL month changed during cooldown is read only on explicit retry", async () => {
  const tree = (month: string) => (
    <TransactionWorkspaceProvider>
      <MonthlyReportProvider>
        <Probe />
        <MonthlyReportView initialMonth={month} />
      </MonthlyReportProvider>
    </TransactionWorkspaceProvider>
  );
  const view = render(tree("2026-09"));
  await act(async () => {});
  control.request.mockRejectedValueOnce(new ApiFailure("http", 503, "report_unavailable", 2));
  view.rerender(tree("2026-08"));
  await act(async () => {});
  expect(report.state.appliedMonth).toBe("2026-08");
  const count = reads().length;
  view.rerender(tree("2026-09"));
  expect((screen.getByLabelText("Month", { exact: true }) as HTMLInputElement).value).toBe(
    "2026-09",
  );
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(reads()).toHaveLength(count);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2100);
  });
  expect(reads()).toHaveLength(count);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await act(async () => {});
  expect(reads().at(-1)![0].path).toContain("month=2026-09");
  expect(report.state.appliedMonth).toBe("2026-09");
});
