import { vi } from "vitest";
import type { ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import type { WorkspaceScope, WorkspaceScopeSource } from "../../features/transactions/workspace";
import type { EvidenceBundle, EvidenceList } from "../../features/evidence/contracts";

export const ledger = {
  id: "00000000-0000-4000-8000-000000000002",
  name: "Synthetic ledger",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "America/Chicago",
};
export const user = { id: "00000000-0000-4000-8000-000000000001", email: null, display_name: null };
export const bundle: EvidenceBundle = {
  id: "00000000-0000-4000-8000-000000000003",
  status: "uploaded",
  title: "Synthetic evidence",
  created_at: "2026-10-18T12:00:00Z",
  next_file_order: null,
  pending_proposal_id: null,
  files: [0, 1, 2, 3].map((order) => ({
    id: `00000000-0000-4000-8000-00000000001${order}`,
    file_order: order,
    media_type: order === 2 ? "application/pdf" : "image/png",
    state: order === 2 ? "document" : order === 3 ? "not_processed" : "processed",
  })),
};
export const list: EvidenceList = {
  items: [
    {
      id: bundle.id,
      status: bundle.status,
      pending_proposal_id: bundle.pending_proposal_id,
      title: bundle.title,
      created_at: bundle.created_at,
      file_count: bundle.files.length,
      first_file: bundle.files[0],
    },
  ],
  next_cursor: null,
};
export const uploaded = {
  id: bundle.id,
  status: "uploaded",
  files: bundle.files.slice(0, 2).map((file) => ({
    id: file.id,
    file_order: file.file_order,
    media_type: file.media_type,
    sha256: "a".repeat(64),
    byte_size_original: 12,
  })),
};
export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
export function evidenceEnvironment(role: "owner" | "viewer" = "owner") {
  let active: WorkspaceScope = {
    tag: "ready",
    epoch: 1,
    userId: user.id,
    ledgerId: ledger.id,
    ledger: { ...ledger, role },
  };
  let identity: AuthState = {
    tag: "authenticated",
    pending: false,
    me: { user, ledgers: [{ ...ledger, role }] },
  };
  const listeners = new Set<() => void>();
  const scope: WorkspaceScopeSource = {
    getSnapshot: () => active,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    reject: vi.fn(() => {
      active = { tag: "closed" };
      for (const listener of listeners) listener();
    }),
  };
  const request = vi.fn(async (options: ApiRequest<unknown>): Promise<unknown> => {
    const payload = options.path.endsWith("/bundles/counts")
      ? { all: 1, processing: 0, review: 0, failed: 0, saved: 0 }
      : options.responseType === "image"
        ? new Blob([new Uint8Array([1])], { type: "image/png" })
        : options.method === "POST"
          ? uploaded
          : options.path.includes("after_file_order")
            ? bundle
            : list;
    return options.schema.parse(payload);
  });
  return {
    scope,
    auth: {
      request: async <T>(options: ApiRequest<T>): Promise<T> =>
        options.schema.parse(await request(options)),
      getSnapshot: () => identity,
    },
    request,
    change: (next: WorkspaceScope, auth = identity) => {
      active = next;
      identity = auth;
      for (const listener of listeners) listener();
    },
  };
}
export const flush = async () => {
  for (let i = 0; i < 12; i += 1) await Promise.resolve();
};
