import { createWorkspaceModel, type WorkspaceAuth } from "./workspace-state";
import { createWorkspaceSession } from "./workspace-session";
import { createWorkspaceReferences } from "./workspace-references";
import { createWorkspaceHistory } from "./workspace-history";
import { createWorkspaceDetail } from "./workspace-detail";
import { createWorkspaceDraft } from "./workspace-draft";

export function createWorkspace(auth: WorkspaceAuth) {
  const model = createWorkspaceModel();
  const session = createWorkspaceSession(auth, model, () => {
    void references.refreshCategories();
    void references.refreshMethods();
  });
  const references = createWorkspaceReferences(model, session);
  const history = createWorkspaceHistory(model, session);
  const detail = createWorkspaceDetail(model, session);
  const draft = createWorkspaceDraft(model, session, detail.readDetail);
  return {
    getSnapshot: session.getSnapshot,
    subscribe: session.subscribe,
    scope: session.scope,
    connect: session.connect,
    actions: {
      ...references,
      ...history,
      loadDetail: detail.loadDetail,
      closeDetail: detail.closeDetail,
      voidDetail: detail.voidDetail,
      updateItem: detail.updateItem,
      removeItem: detail.removeItem,
      ...draft,
      selectLedger: session.selectLedger,
      signOut: session.signOut,
    },
  };
}
