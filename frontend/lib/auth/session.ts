import { ApiFailure, requestApi, type ApiRequest } from "../api";
import { MeResponseSchema, type MeResponse } from "../me";
import { readPublicAuthConfig } from "./config";
import { createProviderSession, ProviderFailure, type ProviderObservation } from "./provider";

type Presentation =
  | { tag: "initializing" | "authenticating" | "bootstrapping" }
  | {
      tag: "unauthenticated";
      reason?: "invalid_credentials" | "signed_out" | "cleanup_failed" | "storage_cleanup_failed";
    }
  | { tag: "authenticated"; me: MeResponse }
  | {
      tag: "temporarily_unavailable";
      reason: "provider" | "verification" | "provisioning" | "network";
      retryAt: number;
    }
  | { tag: "provisioning_conflict" }
  | {
      tag: "auth_error";
      reason:
        | "configuration"
        | "storage"
        | "invalid_request"
        | "authentication_required"
        | "invalid_token"
        | "contract";
    };
export type AuthState = Presentation & { pending: boolean };
export const INITIAL_AUTH_STATE: AuthState = Object.freeze({ tag: "initializing", pending: false });

type SessionOwner = Readonly<{ lifetime: symbol; generation: number }>;
type RequestOwner = SessionOwner & { credentialRevision?: number };
type BootstrapOwner = RequestOwner & { credentialRevision: number; attemptId: number };
type Credential = Awaited<ReturnType<ReturnType<typeof createProviderSession>["readCredential"]>>;
type Barrier = Readonly<{ revision: string; blocked: boolean }>;

// Explicit auth mutations share one tab gate across root lifetimes. Refresh and
// credential synchronization remain SDK-owned; this is not a refresh mutex.
let authTail: Promise<void> | undefined;
const mutationListeners = new Set<() => void>();
function trackMutation(work: Promise<void>) {
  authTail = work;
  for (const listener of mutationListeners) listener();
  void work.finally(() => {
    if (authTail === work) authTail = undefined;
    for (const listener of mutationListeners) listener();
  });
}

export function createSessionCoordinator() {
  const lifetime = Symbol("session");
  let generation = 0;
  let credentialRevision = 0;
  let attemptId = 0;
  let alive = true;
  let started = false;
  let suspended = false;
  let hidden = false;
  let owned = false;
  let principal: string | null = null;
  let observations = 0;
  let queued = false;
  let storageBroken = false;
  let barrierKey = "";
  let usableUntil = 0;
  let usableHint = false;
  let expiryTimer: ReturnType<typeof setTimeout> | undefined;
  let state: AuthState = INITIAL_AUTH_STATE;
  let provider: ReturnType<typeof createProviderSession> | undefined;
  let unsubscribe: (() => void) | undefined;
  let active: BootstrapOwner | undefined;
  let budget = { used: false, recovering: false };
  let logoutPending = false;
  const listeners = new Set<() => void>();
  const requests = new Set<{ owner: RequestOwner; controller: AbortController }>();

  function set(next: Presentation) {
    if (!alive) return;
    state = Object.freeze({ ...next, pending: !!authTail || next.tag === "authenticating" });
    for (const listener of listeners) listener();
  }
  function pendingChanged() {
    if (alive && state.pending !== !!authTail && state.tag !== "authenticating") {
      state = Object.freeze({ ...state, pending: !!authTail });
      for (const listener of listeners) listener();
    }
  }
  function invalidate() {
    generation += 1;
    attemptId += 1;
    active = undefined;
    budget = { used: false, recovering: false };
    clearTimeout(expiryTimer);
    usableUntil = 0;
    usableHint = false;
    for (const request of requests) request.controller.abort();
  }
  function owner(): SessionOwner {
    return { lifetime, generation };
  }
  function same(value: SessionOwner) {
    return alive && !suspended && value.lifetime === lifetime && value.generation === generation;
  }
  function readBarrier(): Barrier {
    try {
      const raw = window.localStorage.getItem(barrierKey);
      const value: unknown =
        raw === null ? { revision: "initial", blocked: false } : JSON.parse(raw);
      if (
        value &&
        typeof value === "object" &&
        Object.keys(value).length === 2 &&
        "revision" in value &&
        typeof value.revision === "string" &&
        value.revision &&
        "blocked" in value &&
        typeof value.blocked === "boolean"
      ) {
        const reopened = window.localStorage.getItem(`${barrierKey}:reopen`);
        // An acknowledgement cannot apply to a denial that changed during
        // this observation. Separate reads are not a cross-tab transaction.
        if (window.localStorage.getItem(barrierKey) !== raw)
          return { revision: "changed", blocked: true };
        if (reopened === null) return value as Barrier;
        const acknowledgement: unknown = JSON.parse(reopened);
        if (
          acknowledgement &&
          typeof acknowledgement === "object" &&
          Object.keys(acknowledgement).length === 1 &&
          "revision" in acknowledgement &&
          typeof acknowledgement.revision === "string" &&
          acknowledgement.revision
        ) {
          return {
            revision: value.revision,
            blocked: value.blocked && acknowledgement.revision !== value.revision,
          };
        }
      }
    } catch {
      /* Malformed/unavailable storage never grants access. */
    }
    storageBroken = true;
    return { revision: "unavailable", blocked: true };
  }
  function writeBarrier(value: Barrier) {
    try {
      window.localStorage.setItem(barrierKey, JSON.stringify(value));
      return true;
    } catch {
      storageBroken = true;
      return false;
    }
  }
  function probeStorage() {
    const key = `${barrierKey}:probe:${crypto.randomUUID()}`;
    try {
      window.localStorage.setItem(key, "1");
      window.localStorage.removeItem(key);
      return true;
    } catch {
      storageBroken = true;
      return false;
    }
  }
  function acknowledge(revision: string) {
    // Login never writes the denial key. A competing logout's fresh revision
    // survives even if it happens between our precheck and this write.
    try {
      window.localStorage.setItem(`${barrierKey}:reopen`, JSON.stringify({ revision }));
      return true;
    } catch {
      storageBroken = true;
      return false;
    }
  }
  function deny(reason?: "storage_cleanup_failed") {
    if (state.tag !== "unauthenticated" || principal !== null) invalidate();
    owned = false;
    principal = null;
    if (state.tag !== "unauthenticated" || reason) set({ tag: "unauthenticated", reason });
  }
  function open() {
    if (storageBroken) {
      deny("storage_cleanup_failed");
      return false;
    }
    if (readBarrier().blocked) {
      deny();
      return false;
    }
    return true;
  }
  function current(value: RequestOwner) {
    return (
      same(value) &&
      open() &&
      (value.credentialRevision === undefined || value.credentialRevision === credentialRevision)
    );
  }
  function bootstrapCurrent(value: BootstrapOwner) {
    return current(value) && value.attemptId === attemptId;
  }
  function lost() {
    invalidate();
    owned = false;
    principal = null;
    set({ tag: "unauthenticated" });
  }
  function temporary(
    reason: "provider" | "verification" | "provisioning" | "network",
    seconds = 1,
  ) {
    set({ tag: "temporarily_unavailable", reason, retryAt: Date.now() + seconds * 1000 });
  }
  function providerProblem(error: unknown, captured: SessionOwner) {
    if (!same(captured) || !open()) return;
    if (error instanceof ProviderFailure && error.kind === "session_lost") {
      lost();
      return;
    }
    if (state.tag === "authenticated" && usableHint && usableUntil > Date.now()) return;
    temporary("provider");
  }
  function changedRevision(revision: number) {
    if (revision === credentialRevision) return;
    credentialRevision = revision;
    clearTimeout(expiryTimer);
    for (const request of requests)
      if (request.owner.credentialRevision !== undefined) request.controller.abort();
  }
  function reconcile(credential: Credential) {
    if (!credential) {
      lost();
      return;
    }
    if (principal !== null && principal !== credential.principal) {
      invalidate();
      owned = true;
      set({ tag: "bootstrapping" });
    } else if (!owned) {
      invalidate();
      owned = true;
      set({ tag: "bootstrapping" });
    }
    principal = credential.principal;
    changedRevision(credential.revision);
    usableUntil = credential.expiresAt;
    usableHint = usableUntil > Date.now();
    clearTimeout(expiryTimer);
    const captured = { ...owner(), credentialRevision };
    expiryTimer = setTimeout(
      () => {
        if (!current(captured)) return;
        if (Date.now() < usableUntil) {
          reconcile(credential);
          return;
        }
        usableHint = false;
        temporary("provider");
        queueReconcile();
      },
      Math.min(2_147_483_647, Math.max(0, usableUntil - Date.now())),
    );
  }
  async function call<T>(
    options: ApiRequest<T>,
    captured: RequestOwner,
    bootstrap?: BootstrapOwner,
  ): Promise<T> {
    const controller = new AbortController();
    const entry = { owner: captured, controller };
    requests.add(entry);
    let credentialFailure: unknown;
    try {
      return await requestApi(options, {
        signal: controller.signal,
        readCredential: async () => {
          try {
            return await provider!.readCredential();
          } catch (error) {
            credentialFailure = error;
            throw new ApiFailure(
              error instanceof ProviderFailure && error.kind === "session_lost"
                ? "unauthenticated"
                : "unavailable",
            );
          }
        },
        reconcile: (credential) => {
          if (!same(captured) || !open()) return;
          reconcile(credential);
          if (
            state.tag === "bootstrapping" &&
            (!active || active.credentialRevision !== credentialRevision)
          )
            queueReconcile();
        },
        isCurrent: (revision) => {
          if (revision !== undefined) captured.credentialRevision = revision;
          return current(captured) && (!bootstrap || bootstrapCurrent(bootstrap));
        },
      });
    } catch (error) {
      // SDK reads can outlive the UI deadline. Only the completed, still-owned
      // call may publish their failure; a late read itself never mutates state.
      if (credentialFailure && current(captured) && (!bootstrap || bootstrapCurrent(bootstrap)))
        providerProblem(credentialFailure, captured);
      throw error;
    } finally {
      requests.delete(entry);
    }
  }
  function failure(error: unknown) {
    if (!(error instanceof ApiFailure)) {
      set({ tag: "auth_error", reason: "contract" });
      return;
    }
    if (error.kind === "cancelled") return;
    if (error.kind === "unauthenticated") {
      lost();
      return;
    }
    if (error.kind === "unavailable" || error.status === 429) {
      temporary(
        error.code === "identity_provider_unavailable"
          ? "verification"
          : error.code === "provisioning_unavailable" || error.status === 429
            ? "provisioning"
            : "network",
        error.retryAfter,
      );
    } else if (error.status === 409 && error.code === "provisioning_state_conflict")
      set({ tag: "provisioning_conflict" });
    else
      set({
        tag: "auth_error",
        reason: ["invalid_request", "authentication_required", "invalid_token"].includes(
          error.code ?? "",
        )
          ? (error.code as "invalid_request" | "authentication_required" | "invalid_token")
          : "contract",
      });
  }
  async function recover(captured: BootstrapOwner, logical: typeof budget) {
    logical.used = true;
    logical.recovering = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let accepting = true;
    try {
      const refreshed = await Promise.race([
        (async () => {
          const latest = await provider!.readCredential();
          if (!same(captured) || !open()) throw new ApiFailure("cancelled");
          if (latest && latest.revision !== captured.credentialRevision) return latest;
          return await provider!.refresh();
        })(),
        new Promise<never>((_, reject) => {
          timer = setTimeout(() => {
            accepting = false;
            reject(new ApiFailure("unavailable"));
          }, 20_000);
        }),
      ]);
      if (!accepting || !same(captured) || !open()) return;
      if (!refreshed) {
        lost();
        return;
      }
      if (refreshed.revision === captured.credentialRevision) {
        set({ tag: "auth_error", reason: "invalid_token" });
        return;
      }
      reconcile(refreshed);
    } catch (error) {
      if (same(captured) && open()) {
        if (error instanceof ProviderFailure) providerProblem(error, captured);
        else failure(error);
      }
    } finally {
      clearTimeout(timer);
      logical.recovering = false;
      if (same(captured) && open() && state.tag === "bootstrapping") queueReconcile();
    }
  }
  function bootstrap() {
    if (!alive || suspended || !open() || !principal || budget.recovering || authTail) return;
    if (state.tag !== "initializing" && state.tag !== "bootstrapping") return;
    if (active && bootstrapCurrent(active)) return;
    const captured: BootstrapOwner = { ...owner(), credentialRevision, attemptId: ++attemptId };
    const logical = budget;
    active = captured;
    if (state.tag !== "bootstrapping") set({ tag: "bootstrapping" });
    void call({ path: "/api/v1/me", schema: MeResponseSchema }, { ...captured }, captured)
      .then((me) => {
        // The actual publication boundary rechecks ownership after queued work.
        queueMicrotask(() => {
          if (bootstrapCurrent(captured) && state.tag === "bootstrapping")
            set({ tag: "authenticated", me });
        });
      })
      .catch(async (error: unknown) => {
        if (!bootstrapCurrent(captured) || state.tag !== "bootstrapping") return;
        if (
          error instanceof ApiFailure &&
          error.status === 401 &&
          error.code === "invalid_token" &&
          !logical.used
        )
          await recover(captured, logical);
        else failure(error);
      })
      .finally(() => {
        if (active?.attemptId === captured.attemptId) active = undefined;
      });
  }
  function queueReconcile() {
    if (queued || !alive || suspended) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      if (!alive || suspended || !open() || authTail) return;
      const captured: RequestOwner = { ...owner(), credentialRevision };
      const stamp = observations;
      const readAttempt = attemptId;
      const controller = new AbortController();
      const entry = { owner: captured, controller };
      requests.add(entry);
      let rejectStop!: (error: ApiFailure | ProviderFailure) => void;
      const stop = new Promise<never>((_, reject) => {
        rejectStop = reject;
      });
      const timer = setTimeout(() => rejectStop(new ProviderFailure("unavailable")), 20_000);
      const cancel = () => {
        clearTimeout(timer);
        rejectStop(new ApiFailure("cancelled"));
      };
      controller.signal.addEventListener("abort", cancel, { once: true });
      void Promise.race([provider!.readCredential(), stop])
        .then((credential) => {
          if (!same(captured) || !open() || stamp !== observations || readAttempt !== attemptId)
            return;
          reconcile(credential);
          bootstrap();
        })
        .catch((error: unknown) => {
          if (
            !(error instanceof ApiFailure && error.kind === "cancelled") &&
            stamp === observations &&
            readAttempt === attemptId
          )
            providerProblem(error, captured);
        })
        .finally(() => {
          clearTimeout(timer);
          controller.signal.removeEventListener("abort", cancel);
          requests.delete(entry);
        });
    });
  }
  function observed(value: ProviderObservation) {
    if (!alive || suspended || (value.event === "INITIAL_SESSION" && observations !== 0)) return;
    observations += 1;
    if (value.event === "SIGNED_OUT") {
      if (logoutPending) {
        principal = null;
        owned = false;
        return;
      }
      lost();
      return;
    }
    if (authTail || state.tag === "authenticating") {
      changedRevision(value.revision);
      return;
    }
    if (!open()) return;
    if (value.principal !== null && principal !== null && principal !== value.principal) {
      invalidate();
      owned = true;
      principal = value.principal;
      set({ tag: "bootstrapping" });
    } else if (value.principal !== null && !owned) {
      invalidate();
      owned = true;
      principal = value.principal;
      set({ tag: "bootstrapping" });
    }
    changedRevision(value.revision);
    usableHint = value.usable;
    if (value.principal !== null && !value.usable && state.tag === "authenticated")
      temporary("provider");
    queueReconcile();
  }
  function suspend() {
    if (!alive) return;
    invalidate();
    suspended = true;
    owned = false;
    principal = null;
    set({ tag: "initializing" });
  }
  function restore() {
    if (!alive || !provider || storageBroken) return;
    suspended = false;
    invalidate();
    owned = true;
    principal = null;
    set({ tag: "initializing" });
    queueReconcile();
  }
  const pageshow = (event: PageTransitionEvent) => {
    if (event.persisted || suspended) restore();
  };
  const visibility = () => {
    if (document.visibilityState === "hidden") hidden = true;
    else if (hidden) {
      hidden = false;
      restore();
    }
  };
  const storage = (event: StorageEvent) => {
    if (event.key === barrierKey || event.key === `${barrierKey}:reopen` || event.key === null) {
      if (storageBroken || readBarrier().blocked)
        deny(storageBroken ? "storage_cleanup_failed" : undefined);
      else queueReconcile();
    }
  };
  mutationListeners.add(pendingChanged);

  return {
    start() {
      if (started || !alive) return;
      started = true;
      try {
        barrierKey = `pei:logout:${readPublicAuthConfig().url}`;
      } catch {
        set({ tag: "auth_error", reason: "configuration" });
        return;
      }
      const storageReady =
        typeof window !== "undefined" && typeof BroadcastChannel !== "undefined" && probeStorage();
      if (storageReady) readBarrier();
      if (!storageReady || storageBroken) {
        set({ tag: "auth_error", reason: "storage" });
        return;
      }
      try {
        provider = createProviderSession();
      } catch {
        set({ tag: "auth_error", reason: "contract" });
        return;
      }
      unsubscribe = provider.subscribe(observed);
      window.addEventListener("storage", storage);
      window.addEventListener("pagehide", suspend);
      window.addEventListener("pageshow", pageshow);
      document.addEventListener("visibilitychange", visibility);
      if (!open()) return;
      invalidate();
      owned = true;
      if (authTail) {
        temporary("provider");
        return;
      }
      queueReconcile();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    getSnapshot(): AuthState {
      return state;
    },
    async signIn(email: string, password: string) {
      if (!alive || !provider || authTail || suspended || storageBroken) return;
      const barrier = readBarrier();
      if (storageBroken) return;
      invalidate();
      owned = true;
      principal = null;
      set({ tag: "authenticating" });
      const captured = owner();
      let accepting = true;
      let timer: ReturnType<typeof setTimeout> | undefined;
      const work = Promise.resolve().then(async () => {
        try {
          const credential = await provider!.signIn(email, password);
          if (!accepting || !same(captured) || storageBroken) return;
          if (readBarrier().revision !== barrier.revision) {
            deny();
            return;
          }
          if (!credential) {
            lost();
            return;
          }
          if (!acknowledge(barrier.revision)) {
            deny("storage_cleanup_failed");
            return;
          }
          const reopened = readBarrier();
          if (storageBroken) {
            deny("storage_cleanup_failed");
            return;
          }
          if (reopened.blocked || reopened.revision !== barrier.revision) {
            deny();
            return;
          }
          reconcile(credential);
          set({ tag: "bootstrapping" });
        } catch (error) {
          if (
            !accepting ||
            !same(captured) ||
            storageBroken ||
            readBarrier().revision !== barrier.revision
          )
            return;
          if (error instanceof ProviderFailure && error.kind === "invalid_credentials")
            set({ tag: "unauthenticated", reason: "invalid_credentials" });
          else if (error instanceof ProviderFailure && error.kind === "session_lost") lost();
          // A prior logout still denies session restoration, not safe feedback
          // for this current explicit login. Only success can unblock it.
          else temporary("provider");
        } finally {
          clearTimeout(timer);
        }
      });
      trackMutation(work);
      void work.then(() => {
        if (same(captured) && state.tag === "bootstrapping" && open()) queueReconcile();
      });
      await Promise.race([
        work,
        new Promise<void>((resolve) => {
          timer = setTimeout(() => {
            accepting = false;
            if (same(captured)) temporary("provider");
            resolve();
          }, 20_000);
        }),
      ]);
    },
    retry() {
      if (!alive || !provider || suspended || authTail || !open()) return;
      if (state.tag === "temporarily_unavailable" && Date.now() < state.retryAt) return;
      if (!["temporarily_unavailable", "provisioning_conflict", "auth_error"].includes(state.tag))
        return;
      attemptId += 1;
      active = undefined;
      budget = { used: false, recovering: false };
      for (const request of requests) request.controller.abort();
      set({ tag: "bootstrapping" });
      queueReconcile();
    },
    async signOut() {
      if (!alive || !provider || logoutPending) return;
      logoutPending = true;
      const durable = writeBarrier({ revision: crypto.randomUUID(), blocked: true });
      invalidate();
      owned = false;
      principal = null;
      const captured = owner();
      set({ tag: "unauthenticated", reason: durable ? "signed_out" : "storage_cleanup_failed" });
      const previous = authTail;
      const work = Promise.resolve().then(async () => {
        if (previous) await previous;
        try {
          await provider!.signOut();
        } catch {
          if (same(captured) && durable) set({ tag: "unauthenticated", reason: "cleanup_failed" });
        } finally {
          logoutPending = false;
        }
      });
      trackMutation(work);
      let timer: ReturnType<typeof setTimeout> | undefined;
      void work.finally(() => clearTimeout(timer));
      await Promise.race([
        work,
        new Promise<void>((resolve) => {
          timer = setTimeout(() => {
            if (same(captured) && durable)
              set({ tag: "unauthenticated", reason: "cleanup_failed" });
            resolve();
          }, 20_000);
        }),
      ]);
    },
    dispose() {
      if (!alive) return;
      invalidate();
      alive = false;
      state = INITIAL_AUTH_STATE;
      unsubscribe?.();
      listeners.clear();
      mutationListeners.delete(pendingChanged);
      if (typeof window !== "undefined") {
        window.removeEventListener("storage", storage);
        window.removeEventListener("pagehide", suspend);
        window.removeEventListener("pageshow", pageshow);
        document.removeEventListener("visibilitychange", visibility);
      }
      void provider?.dispose();
    },
    async request<T>(options: ApiRequest<T>): Promise<T> {
      if (state.tag !== "authenticated" || !open()) throw new ApiFailure("unauthenticated");
      return await call(options, owner());
    },
  };
}
