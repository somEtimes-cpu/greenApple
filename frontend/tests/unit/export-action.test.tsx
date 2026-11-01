import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ExportAction } from "../../features/exports/export-action";
import {
  exportFilename,
  ExportOptionsSchema,
  exportTransactions,
} from "../../features/exports/api";
import { ApiFailure } from "../../lib/api";
import { TopBar } from "../../components/ui/top-bar";
import { evidenceEnvironment, deferred, flush, ledger } from "./evidence-support";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
}));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
const options = { format: "csv" as const, date_from: "2026-01-01", date_to: "2026-10-31" };
beforeEach(() => {
  control.env = evidenceEnvironment();
  control.env.request.mockImplementation(async () => new Blob(["synthetic"], { type: "text/csv" }));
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
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => "blob:private-export");
      static revokeObjectURL = vi.fn();
    },
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});
function form() {
  render(<ExportAction />);
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  fireEvent.change(screen.getByLabelText(/From date/), { target: { value: options.date_from } });
  fireEvent.change(screen.getByLabelText(/To date/), { target: { value: options.date_to } });
  return screen.getByRole("form", { name: "Export transactions" });
}

test("export validates dates and ledger before requesting private bytes", async () => {
  expect(ExportOptionsSchema.safeParse({ ...options, date_to: "2025-12-31" }).success).toBe(false);
  expect(ExportOptionsSchema.safeParse({ ...options, date_from: "2026-02-30" }).success).toBe(
    false,
  );
  expect(() =>
    exportTransactions(
      control.env.auth.request,
      "../foreign",
      options,
      new AbortController().signal,
    ),
  ).toThrow(ApiFailure);
  await exportTransactions(
    control.env.auth.request,
    ledger.id,
    options,
    new AbortController().signal,
  );
  expect(control.env.request.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}/exports/transactions?format=csv&date_from=2026-01-01&date_to=2026-10-31&include_voided=false`,
    responseType: "csv",
    cache: "no-store",
  });
  expect(exportFilename(options)).toBe("transactions-2026-01-01-2026-10-31.csv");
});

test.each(["csv", "json"] as const)(
  "%s downloads a Blob using a token-free filename and releases its URL",
  async (format) => {
    vi.useFakeTimers();
    const element = form();
    fireEvent.change(screen.getByRole("combobox", { name: /Format/ }), {
      target: { value: format },
    });
    fireEvent.submit(element);
    await act(flush);
    const clicked = vi.mocked(HTMLAnchorElement.prototype.click).mock
      .instances[0] as HTMLAnchorElement;
    expect(clicked.href).toBe("blob:private-export");
    expect(clicked.download).toBe(`transactions-2026-01-01-2026-10-31.${format}`);
    expect(screen.getByRole("status").textContent).toContain("Download started:");
    await act(() => vi.runOnlyPendingTimersAsync());
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:private-export");
  },
);

test.each([422, 429, 503])(
  "%s keeps safe accessible recovery text without server contents",
  async (status) => {
    control.env.request.mockRejectedValueOnce(new ApiFailure("http", status));
    fireEvent.submit(form());
    await act(flush);
    expect(screen.getByRole("alert").textContent).toContain(
      status === 422
        ? "smaller range"
        : status === 429
          ? "limit reached"
          : "could not be downloaded",
    );
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  },
);

test.each(["close", "scope"])(
  "%s cancels unfinished export and stale bytes cannot download",
  async (reason) => {
    const delayed = deferred<Blob>();
    control.env.request.mockImplementationOnce(() => delayed.promise);
    fireEvent.submit(form());
    const signal = control.env.request.mock.calls[0][0].signal;
    if (reason === "close") fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
    else act(() => control.env.change({ tag: "closed" }));
    expect(signal?.aborted).toBe(true);
    await act(async () => {
      delayed.resolve(new Blob(["stale financial bytes"]));
      await flush();
    });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  },
);

test("viewers can export and duplicate submits stay single-flight", async () => {
  control.env = evidenceEnvironment("viewer");
  const delayed = deferred<Blob>();
  control.env.request.mockImplementationOnce(() => delayed.promise);
  const element = form();
  fireEvent.submit(element);
  fireEvent.submit(element);
  expect(control.env.request).toHaveBeenCalledOnce();
  await act(async () => {
    delayed.resolve(new Blob(["synthetic"]));
    await flush();
  });
});

test("closing export restores focus to the visible Account control", () => {
  render(<TopBar activePath="/evidence" accountAction={<ExportAction />} />);
  screen.getByRole("button", { name: "Account" }).closest("details")!.open = true;
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  expect(document.querySelector("details")?.open).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Account" }));
});

test.each([
  [401, "authentication"],
  [403, "permission"],
  [404, "missing"],
] as const)("export denial %s closes the current private scope", async (status, reason) => {
  control.env.request.mockRejectedValueOnce(new ApiFailure("http", status));
  const owner = control.env.scope.getSnapshot();
  fireEvent.submit(form());
  await act(flush);
  expect(control.env.scope.reject).toHaveBeenCalledWith(owner, reason);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(URL.createObjectURL).not.toHaveBeenCalled();
});
