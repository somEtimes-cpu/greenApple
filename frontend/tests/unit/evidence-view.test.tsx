import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { EvidenceView } from "../../features/evidence/evidence-view";
import { EvidenceProvider } from "../../features/evidence/provider";
import { AppShell } from "../../components/app-shell";
import { bundle, deferred, evidenceEnvironment, flush, ledger } from "./evidence-support";
import { ApiFailure } from "../../lib/api";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
  pathname: "/evidence",
}));
vi.mock("next/navigation", () => ({ usePathname: () => control.pathname }));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
beforeEach(() => {
  window.history.replaceState(null, "", "/evidence");
  control.pathname = "/evidence";
  control.env = evidenceEnvironment();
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
  let next = 0;
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => `blob:synthetic-${++next}`);
      static revokeObjectURL = vi.fn();
    },
  );
});

test("segmented filters show counts, update URLs, and restore navigation with scoped empty states", async () => {
  const original = control.env.request.getMockImplementation()!;
  control.env.request.mockImplementation(async (options) => {
    if (options.path.endsWith("/counts"))
      return { all: 1, review: 0, processing: 0, failed: 0, saved: 0 };
    if (options.path.includes("&state=")) return { items: [], next_cursor: null };
    return original(options);
  });
  await mount();
  expect((screen.getByRole("radio", { name: "All (1)" }) as HTMLInputElement).checked).toBe(true);
  for (const [label, state, empty] of [
    ["To check", "review", "Nothing to check."],
    ["In progress", "processing", "Nothing in progress."],
    ["Failed", "failed", "No failed receipts."],
    ["Saved", "saved", "No saved receipts yet."],
  ]) {
    fireEvent.click(screen.getByRole("radio", { name: `${label} (0)` }));
    await act(flush);
    expect(window.location.search).toBe(`?state=${state}`);
    expect(screen.getByText(empty)).toBeTruthy();
    expect(
      control.env.request.mock.calls.some(([options]) => options.path.endsWith(`&state=${state}`)),
    ).toBe(true);
  }
  window.history.replaceState(null, "", "/evidence?state=review");
  fireEvent.popState(window);
  await act(flush);
  expect((screen.getByRole("radio", { name: "To check (0)" }) as HTMLInputElement).checked).toBe(
    true,
  );
  fireEvent.click(screen.getByRole("radio", { name: "All (1)" }));
  await act(flush);
  expect(window.location.search).toBe("");
  expect(screen.getByRole("button", { name: "Open Synthetic evidence" })).toBeTruthy();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
async function mount() {
  const root = render(
    <EvidenceProvider>
      <EvidenceView />
    </EvidenceProvider>,
  );
  await act(flush);
  return root;
}

test.each(["failed", "review_required"])(
  "%s offers the existing processing action and resumes polling",
  async (initialStatus) => {
    vi.useFakeTimers();
    try {
      let status = initialStatus;
      const original = control.env.request.getMockImplementation()!;
      control.env.request.mockImplementation(async (options) => {
        if (options.path.endsWith("/process")) {
          status = "queued";
          return options.schema.parse({ id: bundle.id, status });
        }
        if (options.path.includes("after_file_order"))
          return options.schema.parse({
            ...bundle,
            status,
            files: [
              {
                ...bundle.files[0],
                state:
                  status === "failed"
                    ? "failed"
                    : status === "queued"
                      ? "not_processed"
                      : "processed",
              },
            ],
          });
        return original(options);
      });
      await mount();
      fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
      await act(flush);
      const retry = screen.getByRole("button", { name: "Try again" });
      expect(retry.className).toContain("ui-button-quiet");
      expect(screen.getByRole("link", { name: "Enter it manually" }).getAttribute("href")).toBe(
        "/transactions/new",
      );
      fireEvent.click(retry);
      await act(flush);
      expect(
        control.env.request.mock.calls.filter(([options]) => options.path.endsWith("/process")),
      ).toHaveLength(1);
      expect(screen.getByText("Processing…")).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
      status = "uploaded";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
        await flush();
      });
      expect(screen.queryByText("Processing…")).toBeNull();
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  },
);

test.each([
  ["owner", "failed", "processed", true],
  ["owner", "uploaded", "failed", true],
  ["owner", "uploaded", "not_processed", true],
  ["owner", "queued", "not_processed", false],
  ["owner", "preprocessing", "not_processed", false],
  ["owner", "uploaded", "processed", false],
  ["owner", "interpreting", "processed", false],
  ["owner", "review_required", "processed", true],
  ["viewer", "review_required", "processed", false],
  ["viewer", "failed", "failed", false],
])("processing recovery actions: %s/%s/%s", async (role, status, fileState, visible) => {
  control.env = evidenceEnvironment(role as "owner" | "viewer");
  const original = control.env.request.getMockImplementation()!;
  control.env.request.mockImplementation(async (options) =>
    options.path.includes("after_file_order")
      ? options.schema.parse({
          ...bundle,
          status,
          files: [{ ...bundle.files[0], state: fileState }],
        })
      : original(options),
  );
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  expect(Boolean(screen.queryByRole("button", { name: "Try again" }))).toBe(visible);
  expect(Boolean(screen.queryByRole("link", { name: "Enter it manually" }))).toBe(visible);
});

test("retry pending disables duplicate submission and safely displays a failed response", async () => {
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  const delayed = deferred<never>();
  control.env.request.mockImplementationOnce(() => delayed.promise);
  const retry = screen.getByRole("button", { name: "Try again" }) as HTMLButtonElement;
  fireEvent.click(retry);
  fireEvent.click(retry);
  await act(flush);
  expect(retry.disabled).toBe(true);
  expect(retry.getAttribute("aria-busy")).toBe("true");
  expect((screen.getByLabelText("Upload files") as HTMLInputElement).disabled).toBe(true);
  await act(async () => {
    delayed.reject(
      Object.assign(new ApiFailure("unavailable", 503), { message: "private queue sentinel" }),
    );
    await flush();
  });
  expect(retry.disabled).toBe(false);
  expect(screen.getByRole("alert").textContent).toContain("Couldn’t start reading this receipt.");
  expect(document.body.textContent).not.toContain("private queue sentinel");
  expect(
    control.env.request.mock.calls.filter(([options]) => options.path.endsWith("/process")),
  ).toHaveLength(1);
});

test.each([
  ["queued", "not_processed"],
  ["queued", "processed"],
  ["extracting", "processed"],
  ["interpreting", "processed"],
])(
  "a stuck %s polling deadline with %s files offers retry and restarts polling",
  async (status, state) => {
    vi.useFakeTimers();
    try {
      const original = control.env.request.getMockImplementation()!;
      control.env.request.mockImplementation(async (options) =>
        options.path.endsWith("/process")
          ? options.schema.parse({ id: bundle.id, status })
          : options.path.includes("after_file_order")
            ? options.schema.parse({ ...bundle, status, files: [{ ...bundle.files[0], state }] })
            : original(options),
      );
      await mount();
      fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
      await act(flush);
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(120_000);
        await flush();
      });
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      await act(flush);
      const count = control.env.request.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
        await flush();
      });
      expect(control.env.request.mock.calls.length).toBeGreaterThan(count);
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  },
);

test.each([
  ["extracting", "uploaded"],
  ["interpreting", "review_required"],
  ["interpreting", "failed"],
  ["interpreting", "uploaded"],
])("%s keeps polling processed images and stops at %s", async (initialStatus, terminalStatus) => {
  vi.useFakeTimers();
  try {
    let status = initialStatus;
    const original = control.env.request.getMockImplementation()!;
    control.env.request.mockImplementation(async (options) =>
      options.path.includes("after_file_order")
        ? options.schema.parse({
            ...bundle,
            status,
            files: [{ ...bundle.files[0], state: "processed" }],
          })
        : original(options),
    );
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
    await act(flush);
    expect(screen.queryByRole("button", { name: /^Move file/ })).toBeNull();
    const before = control.env.request.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await flush();
    });
    expect(control.env.request.mock.calls.length).toBeGreaterThan(before);
    status = terminalStatus;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await flush();
    });
    const completed = control.env.request.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
      await flush();
    });
    expect(control.env.request.mock.calls.length).toBe(completed);
  } finally {
    cleanup();
    vi.useRealTimers();
  }
});

test("bundle grid shows count/date, ordered files, PDF/unprocessed fallbacks and a keyboard dialog restoring focus", async () => {
  await mount();
  expect(screen.getByRole("heading", { name: "Receipts" })).toBeTruthy();
  expect(screen.getByText(/4 files/)).toBeTruthy();
  expect(document.querySelector("time")?.dateTime).toBe(bundle.created_at);
  const input = screen.getByLabelText("Upload files") as HTMLInputElement;
  expect(input.multiple).toBe(true);
  expect(input.getAttribute("capture")).toBeNull();
  expect(screen.getByLabelText("Receipt photo").getAttribute("capture")).toBe("environment");
  expect(input.accept).toContain("application/pdf");
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  const files = screen.getByRole("list", { name: "Receipt files" });
  expect(
    within(files)
      .getAllByRole("button", { name: /^Open file/ })
      .map((button) => button.getAttribute("aria-label")),
  ).toEqual(["Open file 1", "Open file 2", "Open file 3", "Open file 4"]);
  expect(within(files).getByText("PDF document")).toBeTruthy();
  expect(within(files).getByText("Processing…")).toBeTruthy();
  const trigger = within(files).getByRole("button", { name: "Open file 1" });
  trigger.focus();
  fireEvent.click(trigger);
  await act(flush);
  const dialog = screen.getByRole("dialog", { name: "Receipt image" });
  const close = within(dialog).getByRole("button", { name: "Close dialog" });
  expect(document.activeElement).toBe(close);
  const previous = within(dialog).getByRole("button", {
    name: "Previous image",
  }) as HTMLButtonElement;
  expect(previous.getAttribute("aria-disabled")).toBe("true");
  expect(previous.disabled).toBe(false);
  expect(within(dialog).getByRole("img").getAttribute("src")?.startsWith("blob:")).toBe(true);
  fireEvent.keyDown(close, { key: "ArrowRight" });
  await act(flush);
  expect(within(dialog).getByText("File 2 of 4")).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Previous image" }));
  await act(flush);
  expect(within(dialog).getByText("File 1 of 4")).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Next image" }));
  await act(flush);
  fireEvent.keyDown(close, { key: "ArrowLeft" });
  await act(flush);
  expect(within(dialog).getByText("File 1 of 4")).toBeTruthy();
  fireEvent(dialog, new Event("cancel", { cancelable: true, bubbles: true }));
  await act(flush);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(URL.revokeObjectURL).toHaveBeenCalled();
});

test("moves disable ends and pending actions, preserve focus at a new end, announce position and retain order on failure", async () => {
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  const earlier = screen.getByRole("button", { name: "Move file 1 earlier" });
  expect(earlier.getAttribute("aria-disabled")).toBe("true");
  expect(
    screen.getByRole("button", { name: "Move file 4 later" }).getAttribute("aria-disabled"),
  ).toBe("true");
  const move = screen.getByRole("button", { name: "Move file 2 earlier" });
  move.focus();
  const delayed = deferred<unknown>();
  control.env.request.mockImplementationOnce(() => delayed.promise);
  fireEvent.click(move);
  await act(flush);
  for (const button of screen.getAllByRole("button", { name: /^Move file/ }))
    expect(button.getAttribute("aria-disabled")).toBe("true");
  const reordered = {
    ...bundle,
    files: [bundle.files[1], bundle.files[0], ...bundle.files.slice(2)].map((file, file_order) => ({
      ...file,
      file_order,
    })),
  };
  await act(async () => {
    delayed.resolve(reordered);
    await flush();
  });
  expect(screen.getByRole("button", { name: "Move file 1 earlier" })).toBe(move);
  expect(document.activeElement).toBe(move);
  expect(move.getAttribute("aria-disabled")).toBe("true");
  expect(screen.getByText("Moved to position 1 of 4").getAttribute("aria-live")).toBe("polite");
  const count = control.env.request.mock.calls.length;
  fireEvent.click(move);
  await act(flush);
  expect(control.env.request).toHaveBeenCalledTimes(count);
  control.env.request.mockRejectedValueOnce(new Error("private sentinel"));
  fireEvent.click(screen.getByRole("button", { name: "Move file 1 later" }));
  await act(flush);
  expect(screen.getByRole("alert").textContent).toContain("Couldn’t save the file order");
  expect(screen.getByRole("button", { name: "Move file 1 earlier" })).toBe(move);
  expect(document.body.textContent).not.toContain("private sentinel");
});

test.each(["viewer", "extracting", "interpreting", "review_required", "ready", "saved", "failed"])(
  "reorder controls are hidden for %s",
  async (reason) => {
    if (reason === "viewer") control.env = evidenceEnvironment("viewer");
    const original = control.env.request.getMockImplementation()!;
    control.env.request.mockImplementation(async (options) => {
      if (options.path.includes("after_file_order"))
        return options.schema.parse({
          ...bundle,
          status: reason === "viewer" ? "uploaded" : reason,
        });
      return original(options);
    });
    await mount();
    fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
    await act(flush);
    expect(screen.getByRole("list", { name: "Receipt files" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Move file/ })).toBeNull();
  },
);

test("failed thumbnail bytes and decoded image failures show the same private fallback", async () => {
  const original = control.env.request.getMockImplementation()!;
  let failed = false;
  control.env.request.mockImplementation(async (options) => {
    if (options.responseType === "image" && !failed) {
      failed = true;
      throw Object.assign(new ApiFailure("unavailable", 503, "evidence_unavailable"), {
        message: "private failure",
      });
    }
    return original(options);
  });
  control.env.request.mockImplementationOnce(async (options) =>
    options.schema.parse({
      items: [
        {
          id: bundle.id,
          title: null,
          created_at: bundle.created_at,
          status: "uploaded",
          pending_proposal_id: null,
          file_count: 1,
          first_file: bundle.files[0],
        },
      ],
      next_cursor: null,
    }),
  );
  await mount();
  expect(screen.getByText("Preview unavailable")).toBeTruthy();
  expect(document.body.textContent).not.toContain("private failure");
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(flush);
  fireEvent.error(document.querySelector(".evidence-image img")!);
  expect(screen.getByText("Preview unavailable")).toBeTruthy();
});

test("upload has pending, known rejection and unknown-outcome states without exposing file names", async () => {
  await mount();
  const file = new File(["synthetic"], "private-receipt-name.png", { type: "image/png" });
  const input = screen.getByLabelText("Upload files") as HTMLInputElement;
  const delayed = deferred<never>();
  control.env.request.mockImplementationOnce(() => delayed.promise);
  fireEvent.change(input, { target: { files: [file] } });
  await act(flush);
  expect(screen.getByRole("progressbar", { name: "Uploading files" })).toBeTruthy();
  expect(input.disabled).toBe(true);
  expect(document.body.textContent).not.toContain(file.name);
  expect(input.value).toBe("");
  await act(async () => {
    delayed.reject(new ApiFailure("unavailable"));
    await flush();
  });
  expect(screen.getByText(/couldn’t confirm the upload/)).toBeTruthy();
  expect(input.disabled).toBe(false);
  control.env.request.mockRejectedValueOnce(new ApiFailure("http", 422, "invalid_evidence_file"));
  fireEvent.change(input, { target: { files: [file] } });
  await act(flush);
  expect(screen.getByRole("alert").textContent).toContain("could not be read");
});

test("read-only has four tabs and no upload; writable navigation has the same four", async () => {
  control.env = evidenceEnvironment("viewer");
  const root = await mount();
  expect(screen.queryByLabelText("Upload files")).toBeNull();
  root.unmount();
  const shell = (readOnly: boolean) => (
    <AppShell readOnly={readOnly} activePath="/evidence" accountAction={null}>
      <h1>Evidence</h1>
    </AppShell>
  );
  const mounted = render(shell(false));
  expect(
    Array.from(document.querySelectorAll(".tab-bar > a")).map((link) => link.textContent),
  ).toEqual(["Add receipt", "History", "Reports", "Account"]);
  expect(
    Array.from(
      document.querySelectorAll(
        '.desktop-navigation a[href="/evidence"], .tab-bar a[href="/evidence"]',
      ),
    ).every((link) => link.getAttribute("aria-current") === "page"),
  ).toBe(true);
  mounted.rerender(shell(true));
  expect(document.querySelectorAll(".tab-bar > a")).toHaveLength(4);
  expect(screen.queryByRole("link", { name: "New transaction" })).toBeNull();
});

test("scope loss removes a visible image and modal and revokes its URLs before a stale download completes", async () => {
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  const delayed = deferred<Blob>();
  control.env.request.mockImplementationOnce(() => delayed.promise as never);
  fireEvent.click(screen.getByRole("button", { name: "Open file 1" }));
  await act(flush);
  act(() => control.env.change({ tag: "closed" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.querySelector("img")).toBeNull();
  expect(URL.revokeObjectURL).toHaveBeenCalled();
  await act(async () => {
    delayed.resolve(new Blob(["private"]));
    await flush();
  });
  expect(document.querySelector("img")).toBeNull();
  expect(screen.queryByText("Synthetic evidence")).toBeNull();
});

test("scrolling through multiple pages releases offscreen thumbnails and reloads them on return", async () => {
  const observers = new Map<Element, IntersectionObserverCallback>();
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private readonly callback: IntersectionObserverCallback) {}
      observe(element: Element) {
        observers.set(element, this.callback);
      }
      disconnect() {
        for (const [element, callback] of observers)
          if (callback === this.callback) observers.delete(element);
      }
    },
  );
  const first = {
    id: bundle.id,
    title: "First bundle",
    created_at: bundle.created_at,
    status: "uploaded",
    pending_proposal_id: null,
    file_count: 1,
    first_file: bundle.files[0],
  };
  control.env.request.mockImplementationOnce(async (options) =>
    options.schema.parse({ items: [first], next_cursor: first.id }),
  );
  await mount();
  const visible = async (element: Element, isIntersecting: boolean) => {
    await act(async () => {
      observers.get(element)!(
        [{ target: element, isIntersecting } as IntersectionObserverEntry],
        {} as IntersectionObserver,
      );
      await flush();
    });
  };
  const firstImage = document.querySelector(".evidence-image")!;
  const firstObserver = observers.get(firstImage)!;
  await visible(firstImage, true);
  expect(URL.createObjectURL).toHaveBeenCalledOnce();
  await visible(firstImage, false);
  expect(URL.revokeObjectURL).toHaveBeenCalledOnce();
  expect(document.querySelector("img")).toBeNull();
  control.env.request.mockImplementationOnce(async (options) =>
    options.schema.parse({
      items: [
        {
          ...first,
          id: "00000000-0000-4000-8000-000000000099",
          title: "Second bundle",
          first_file: bundle.files[1],
        },
      ],
      next_cursor: null,
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Load more receipts" }));
  await act(flush);
  const secondImage = screen
    .getByRole("button", { name: "Open Second bundle" })
    .querySelector(".evidence-image")!;
  await visible(secondImage, true);
  expect(URL.createObjectURL).toHaveBeenCalledTimes(2);
  expect(document.querySelectorAll("img")).toHaveLength(1);
  await visible(secondImage, false);
  await visible(firstImage, true);
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
  expect(URL.createObjectURL).toHaveBeenCalledTimes(3);
  expect(document.querySelectorAll("img")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Open First bundle" }));
  await act(flush);
  const calls = control.env.request.mock.calls.length;
  await act(async () => {
    firstObserver(
      [{ target: firstImage, isIntersecting: true } as IntersectionObserverEntry],
      {} as IntersectionObserver,
    );
    await flush();
  });
  expect(control.env.request).toHaveBeenCalledTimes(calls);
});

test("full-size viewer can load subsequent bounded file pages", async () => {
  const original = control.env.request.getMockImplementation()!;
  control.env.request.mockImplementation(async (options) => {
    if (options.path.includes("after_file_order=-1"))
      return options.schema.parse({ ...bundle, files: [bundle.files[0]], next_file_order: 0 });
    if (options.path.includes("after_file_order=0"))
      return options.schema.parse({ ...bundle, files: [bundle.files[1]], next_file_order: null });
    return original(options);
  });
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  fireEvent.click(screen.getByRole("button", { name: "Open file 1" }));
  await act(flush);
  const viewer = screen.getByRole("dialog", { name: "Receipt image" });
  fireEvent.click(within(viewer).getByRole("button", { name: "Load more files" }));
  await act(flush);
  expect(screen.getByRole("dialog", { name: "Receipt image" }).textContent).toContain(
    "File 1 of 2",
  );
  expect(
    within(screen.getByRole("dialog", { name: "Receipt image" })).queryByRole("button", {
      name: "Load more files",
    }),
  ).toBeNull();
});

test.each(["processed", "failed"])(
  "pending bundle polls after 2s, preserves viewer and stops when %s",
  async (result) => {
    vi.useFakeTimers();
    try {
      await mount();
      fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
      await act(flush);
      expect(screen.getByText("Processing…")).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Open file 1" }));
      await act(flush);
      const count = control.env.request.mock.calls.length;
      const original = control.env.request.getMockImplementation()!;
      control.env.request.mockImplementation(async (options) =>
        options.path.includes("after_file_order")
          ? options.schema.parse({
              ...bundle,
              files: bundle.files.map((file) =>
                file.state === "not_processed" ? { ...file, state: result } : file,
              ),
            })
          : original(options),
      );
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1999);
      });
      expect(control.env.request).toHaveBeenCalledTimes(count);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1);
        await flush();
      });
      expect(screen.queryByText("Processing…")).toBeNull();
      expect(screen.getByRole("dialog").textContent).toContain("File 1 of 4");
      const stopped = control.env.request.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10_000);
      });
      expect(control.env.request).toHaveBeenCalledTimes(stopped);
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  },
);

test.each(["close", "unmount", "scope", "route", "deadline"])(
  "pending polling cancels requests/timers on %s",
  async (reason) => {
    vi.useFakeTimers();
    try {
      const root = await mount();
      fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
      await act(flush);
      const delayed = deferred<never>();
      control.env.request.mockImplementationOnce(() => delayed.promise);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
      });
      const signal = control.env.request.mock.calls.at(-1)![0].signal;
      if (reason === "close")
        fireEvent.click(screen.getByRole("button", { name: "Back to receipts" }));
      if (reason === "unmount") root.unmount();
      if (reason === "scope") act(() => control.env.change({ tag: "closed" }));
      if (reason === "route") {
        control.pathname = "/transactions";
        root.rerender(
          <EvidenceProvider>
            <EvidenceView />
          </EvidenceProvider>,
        );
      }
      if (reason === "deadline")
        await act(async () => {
          await vi.advanceTimersByTimeAsync(118_000);
        });
      expect(signal?.aborted).toBe(true);
      const count = control.env.request.mock.calls.length;
      await act(async () => {
        delayed.reject(new ApiFailure("cancelled"));
        await flush();
        await vi.advanceTimersByTimeAsync(120_000);
      });
      expect(control.env.request).toHaveBeenCalledTimes(count);
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  },
);

test("separate capture and upload buttons activate correctly constrained inputs", async () => {
  await mount();
  const camera = screen.getByLabelText("Receipt photo") as HTMLInputElement;
  const upload = screen.getByLabelText("Upload files") as HTMLInputElement;
  expect(camera.multiple).toBe(false);
  expect(camera.accept).toBe("image/jpeg,image/png,image/webp");
  const cameraClick = vi.spyOn(camera, "click");
  const uploadClick = vi.spyOn(upload, "click");
  const captureButton = screen.getByRole("button", { name: "Take a photo" });
  expect(captureButton.className).toContain("ui-button-capture");
  fireEvent.click(captureButton);
  fireEvent.click(screen.getByRole("button", { name: "Upload files" }));
  expect(cameraClick).toHaveBeenCalledOnce();
  expect(uploadClick).toHaveBeenCalledOnce();
});

test.each([
  ["uploaded", null, "Uploaded"],
  ["queued", null, "In progress"],
  ["preprocessing", null, "In progress"],
  ["extracting", null, "In progress"],
  ["interpreting", null, "In progress"],
  ["failed", null, "Failed"],
  ["ready", null, "Ready"],
  ["saved", null, "Saved"],
  ["review_required", null, "Can’t be checked"],
  ["review_required", "00000000-0000-4000-8000-000000000021", "To check"],
])(
  "authoritative %s list and detail status, no fan-out",
  async (status, pending_proposal_id, label) => {
    const original = control.env.request.getMockImplementation()!;
    control.env.request.mockImplementation(async (options) => {
      if (options.path.includes("after_file_order"))
        return options.schema.parse({ ...bundle, status, pending_proposal_id });
      const value = await original(options);
      if (options.path.endsWith("limit=20"))
        return {
          ...(value as object),
          items: [
            {
              id: bundle.id,
              title: bundle.title,
              created_at: bundle.created_at,
              file_count: 0,
              first_file: null,
              status,
              pending_proposal_id,
            },
          ],
        };
      return value;
    });
    await mount();
    expect(screen.getAllByText(label, { exact: true }).length).toBeGreaterThan(0);
    expect(
      control.env.request.mock.calls.filter(
        ([o]) => !o.responseType && !o.path.endsWith("/counts"),
      ),
    ).toHaveLength(1);
    expect(Boolean(screen.queryByRole("button", { name: "Check Synthetic evidence" }))).toBe(
      !!pending_proposal_id,
    );
    fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
    await act(flush);
    expect(screen.getAllByText(label, { exact: true }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("dialog", { name: "Review receipt" })).toBeNull();
  },
);

test("pending proposal reprocessing requires explicit confirmation; cancel sends no POST", async () => {
  const original = control.env.request.getMockImplementation()!;
  control.env.request.mockImplementation(async (options) =>
    options.path.includes("after_file_order")
      ? options.schema.parse({
          ...bundle,
          status: "review_required",
          pending_proposal_id: bundle.id,
        })
      : original(options),
  );
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  const confirm = screen.getByRole("dialog", { name: "Read this receipt again?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));
  expect(control.env.request.mock.calls.filter(([o]) => o.method === "POST")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  control.env.request.mockResolvedValueOnce({ id: bundle.id, status: "queued" });
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Read this receipt again?" })).getByRole("button", {
      name: "Try again",
    }),
  );
  await act(flush);
  expect(control.env.request.mock.calls.filter(([o]) => o.path.endsWith("/process"))).toHaveLength(
    1,
  );
});

test.each(["extracting", "interpreting"])(
  "%s failure uses generic failed status and retains receipts",
  async (stage) => {
    vi.useFakeTimers();
    try {
      let status = stage;
      const original = control.env.request.getMockImplementation()!;
      control.env.request.mockImplementation(async (o) =>
        o.path.includes("after_file_order")
          ? o.schema.parse({ ...bundle, status, files: [bundle.files[0]] })
          : original(o),
      );
      await mount();
      fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
      await act(flush);
      status = "failed";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
        await flush();
      });
      expect(screen.getByText("Failed", { exact: true })).toBeTruthy();
      expect(
        screen.getByText(
          "We couldn’t read this receipt. Try again, or enter the transaction yourself.",
        ),
      ).toBeTruthy();
      expect(screen.getByRole("button", { name: "Open file 1" })).toBeTruthy();
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  },
);

test.each([
  [
    "saved",
    {
      source: "saved",
      transaction_id: "00000000-0000-4000-8000-0000000000aa",
      currency: "USD",
      items: [
        {
          description: "WT SYNTH APPLES",
          display_name: "Synthetic apples",
          quantity: "2.5000",
          unit_price: null,
          total_amount: "3.5000",
          category_name: "Groceries",
        },
        {
          description: "Synthetic unknown line",
          quantity: null,
          unit_price: null,
          total_amount: null,
          category_name: null,
        },
      ],
    },
  ],
  [
    "read",
    {
      source: "read",
      transaction_id: null,
      currency: null,
      items: [
        {
          description: "Synthetic discount",
          quantity: null,
          unit_price: null,
          total_amount: "-0.25",
          category_name: null,
        },
      ],
    },
  ],
] as const)("an opened receipt lists its %s items under the files", async (source, view) => {
  const original = control.env.request.getMockImplementation()!;
  control.env.request.mockImplementation(async (options) =>
    options.path.endsWith("/items") ? options.schema.parse(view) : original(options),
  );
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  expect(
    control.env.request.mock.calls.filter(([options]) => options.path.endsWith("/items")),
  ).toEqual([
    [
      expect.objectContaining({
        path: `/api/v1/ledgers/${ledger.id}/evidence/bundles/${bundle.id}/items`,
        cache: "no-store",
      }),
    ],
  ]);
  const items = within(screen.getByRole("list", { name: "Receipt items" })).getAllByRole(
    "listitem",
  );
  if (source === "saved") {
    expect(items.map((item) => item.textContent)).toEqual([
      // No quantity: a receipt doesn't say whether it is a count or a weight.
      "Synthetic apples$3.50Groceries",
      "Synthetic unknown lineAmount unknownNo category",
    ]);
    expect(screen.getByRole("link", { name: "View transaction" }).getAttribute("href")).toBe(
      `/transactions/${view.transaction_id}`,
    );
    expect(screen.queryByText("Read from the receipt. Not saved yet.")).toBeNull();
  } else {
    expect(items.map((item) => item.textContent)).toEqual(["Synthetic discount-0.25"]);
    expect(screen.getByText("Read from the receipt. Not saved yet.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "View transaction" })).toBeNull();
  }
});

test("a receipt with nothing read yet shows no items, and a failed read says so", async () => {
  const original = control.env.request.getMockImplementation()!;
  let fail = false;
  control.env.request.mockImplementation(async (options) => {
    if (!options.path.endsWith("/items")) return original(options);
    if (fail) throw new ApiFailure("unavailable", 503);
    return options.schema.parse({
      source: "none",
      transaction_id: null,
      currency: null,
      items: [],
    });
  });
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  expect(screen.queryByRole("heading", { name: "Items" })).toBeNull();
  expect(screen.queryByText("Loading items…")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Back to receipts" }));
  await act(flush);
  fail = true;
  fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
  await act(flush);
  expect(screen.getByText("Couldn’t load the items.")).toBeTruthy();
});
