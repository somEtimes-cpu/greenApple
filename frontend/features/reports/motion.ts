import { withViewTransition } from "../../lib/navigation-transition";
import type { createMonthlyReportController } from "./controller";
import type { WorkspaceScopeSource } from "../transactions/workspace";

// Only presentation notifications wait for snapshots; requests and scope revocation stay synchronous.
export function createReportPresentation(
  controller: Pick<ReturnType<typeof createMonthlyReportController>, "getSnapshot" | "subscribe">,
  scope: WorkspaceScopeSource,
) {
  let displayed = controller.getSnapshot();
  const subscribe = (notify: () => void) => {
    displayed = controller.getSnapshot();
    const publish = () => {
      displayed = controller.getSnapshot();
      notify();
    };
    let owner = scope.getSnapshot();
    let loaded = false;
    let active = true;
    let presenting = false;
    let revision = 0;
    let transition: ViewTransition | undefined;
    let clearNames = () => {};
    function cancel() {
      ++revision;
      presenting = false;
      transition?.skipTransition();
      transition = undefined;
      clearNames();
    }
    const preference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const changed = () => {
      if (preference?.matches) {
        cancel();
        publish();
      }
    };
    preference?.addEventListener?.("change", changed);
    const unsubscribeScope = scope.subscribe(() => {
      loaded = false;
      cancel();
      publish();
    });
    function present() {
      const next = controller.getSnapshot();
      const nextOwner = scope.getSnapshot();
      const animate =
        loaded &&
        owner === nextOwner &&
        next.tag === "ready" &&
        (next.resource.tag === "loading" || next.resource.tag === "ready") &&
        !preference?.matches &&
        typeof document.startViewTransition === "function" &&
        !document.documentElement.dataset.navigationTransition;
      loaded ||= next.resource.tag === "ready";
      owner = nextOwner;
      if (!animate) {
        cancel();
        publish();
        return;
      }
      // Coalesce reads before capture; later publications wait for that snapshot to finish.
      if (presenting) return;
      if (displayed.resource === next.resource) {
        publish();
        return;
      }
      presenting = true;
      const currentRevision = ++revision;
      const named = new Set<HTMLElement>();
      const clear = () => {
        for (const row of named) row.style.removeProperty("view-transition-name");
        named.clear();
      };
      let live = true;
      let committed = false;
      const abort = () => {
        live = false;
        clear();
      };
      const cleanup = () => {
        if (live && active && !committed) publish();
        abort();
      };
      clearNames = abort;
      const rows = () => {
        clear();
        if (!live || !active) return true;
        for (const row of document.querySelectorAll<HTMLElement>("[data-report-row]")) {
          row.style.viewTransitionName = `report-${row.dataset.reportRow!.toLowerCase()}`;
          named.add(row);
        }
        return true;
      };
      transition = withViewTransition(
        () => {
          if (active && live) {
            committed = true;
            publish();
          }
        },
        {
          before: rows,
          after: rows,
          cleanup,
        },
      );
      const settled = () => {
        if (!active || currentRevision !== revision) return;
        presenting = false;
        transition = undefined;
        if (displayed !== controller.getSnapshot()) present();
      };
      if (transition) void transition.finished.then(settled, settled);
      else settled();
    }
    const unsubscribe = controller.subscribe(present);
    return () => {
      active = false;
      unsubscribe();
      unsubscribeScope();
      preference?.removeEventListener?.("change", changed);
      cancel();
    };
  };
  return { subscribe, getSnapshot: () => displayed };
}
