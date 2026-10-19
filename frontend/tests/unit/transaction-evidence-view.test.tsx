import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionEvidenceSection } from "../../features/evidence/transaction-evidence";
import { ApiFailure } from "../../lib/api";
import { bundle, evidenceEnvironment, flush, list, user } from "./evidence-support";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
  linked: false,
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/transactions" }));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
beforeEach(() => {
  control.env = evidenceEnvironment();
  control.linked = false;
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
      static createObjectURL = vi.fn(() => "blob:synthetic");
      static revokeObjectURL = vi.fn();
    },
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
async function mount(editable = true) {
  control.env.request.mockImplementation(async (options) => {
    if (options.method === "PUT" || options.method === "DELETE") {
      control.linked = options.method === "PUT";
      return options.schema.parse({
        transaction_id: user.id,
        evidence_bundle_id: bundle.id,
        relation_type: "supports",
        created_at: bundle.created_at,
      });
    }
    const response =
      options.responseType === "image"
        ? new Blob(["synthetic"], { type: "image/png" })
        : options.path.includes("after_file_order")
          ? bundle
          : options.path.includes("/transactions/")
            ? { ...list, items: control.linked ? list.items : [] }
            : list;
    return options.schema.parse(response);
  });
  const root = render(<TransactionEvidenceSection transactionId={user.id} editable={editable} />);
  await act(flush);
  return root;
}

test("empty section is quiet; sheet attaches and closes, thumbnail opens reused viewer, confirm detaches", async () => {
  await mount();
  const section = screen.getByRole("region", { name: "Transaction evidence" });
  expect(within(section).getByRole("heading", { name: "Evidence" })).toBeTruthy();
  expect(screen.queryByText(/No evidence/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Attach evidence" }));
  await act(flush);
  const sheet = screen.getByRole("dialog", { name: "Attach evidence" });
  fireEvent.click(within(sheet).getByRole("button", { name: /Synthetic evidence/ }));
  await act(flush);
  expect(screen.queryByRole("dialog", { name: "Attach evidence" })).toBeNull();
  const row = screen.getByRole("button", { name: "View Synthetic evidence" });
  expect(row.querySelector("img")?.getAttribute("src")).toBe("blob:synthetic");
  row.focus();
  fireEvent.click(row);
  await act(flush);
  const viewer = screen.getByRole("dialog", { name: "Evidence image" });
  expect(within(viewer).getByRole("img").getAttribute("alt")).toBe("Evidence file 1");
  fireEvent.click(within(viewer).getByRole("button", { name: "Close dialog" }));
  await act(flush);
  expect(document.activeElement).toBe(row);
  expect(row.querySelector("img")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Detach Synthetic evidence" }));
  const confirm = screen.getByRole("dialog", { name: "Detach evidence?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Detach" }));
  await act(flush);
  expect(screen.queryByRole("button", { name: "View Synthetic evidence" })).toBeNull();
  expect(screen.getByRole("button", { name: "Attach evidence" })).toBeTruthy();
});

test("existing attachments are marked and cannot be selected", async () => {
  control.linked = true;
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Attach evidence" }));
  await act(flush);
  const sheet = screen.getByRole("dialog", { name: "Attach evidence" });
  expect(
    (
      within(sheet).getByRole("button", {
        name: /Synthetic evidence.*Attached/,
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});

test.each([false, true])(
  "read-only section displays evidence without link actions (attached=%s)",
  async (attached) => {
    control.linked = attached;
    await mount(false);
    expect(screen.getByRole("heading", { name: "Evidence" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Attach evidence" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Detach/ })).toBeNull();
    expect(!!screen.queryByRole("button", { name: "View Synthetic evidence" })).toBe(attached);
  },
);

test("safe read and mutation errors use notices, preserve attachments and never show payload", async () => {
  control.linked = true;
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Detach Synthetic evidence" }));
  control.env.request.mockRejectedValueOnce(
    Object.assign(new ApiFailure("unavailable"), { message: "private-payload" }),
  );
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Detach evidence?" })).getByRole("button", {
      name: "Detach",
    }),
  );
  await act(flush);
  expect(screen.getByRole("alert").textContent).toContain("could not be saved");
  expect(screen.getByRole("button", { name: "View Synthetic evidence" })).toBeTruthy();
  control.env.request.mockRejectedValueOnce(new ApiFailure("http", 503));
  fireEvent.click(screen.getByRole("button", { name: "Refresh attached evidence" }));
  await act(flush);
  expect(screen.getByRole("alert").textContent).toContain("could not be loaded");
  expect(document.body.textContent).not.toContain("private-payload");
});
