export type PanelView = "settings" | "ai" | "imports" | "closed";
export type PanelState = {view: PanelView; returnView: "settings" | "closed"};
export type PanelAction = "settings" | "open-ai" | "toggle-ai" | "open-imports" | "toggle-imports" | "close" | "work";

export const initialPanelState: PanelState = {view: "closed", returnView: "closed"};

/** Navigation changes only the visible panel, never analysis settings or requests. The AI and the list of files (取込) lie over
 * the settings, which come back when they are closed. */
export function panelReducer(state: PanelState, action: PanelAction): PanelState {
  const over = state.view === "ai" || state.view === "imports", below: PanelState = {view: state.returnView, returnView: state.returnView};
  if (action === "work") return over ? below : state;
  if (action === "close") return over ? below : {view: "closed", returnView: "closed"};
  if (action === "settings") {
    const view = state.view === "settings" ? "closed" : "settings";
    return {view, returnView: view};
  }
  const view = action === "open-ai" || action === "toggle-ai" ? "ai" : "imports";
  if (state.view === view) return action === "open-ai" || action === "open-imports" ? state : below;
  return {view, returnView: state.view === "ai" || state.view === "imports" ? state.returnView : state.view};
}

/** The experiment form is shown in one place for a new workspace (image view without fields) and
 * for the experiment view, so moving to the experiment view after the first save keeps what the
 * researcher is typing (requirements E-01–E-03). */
/** The experiment view shows only when chosen: an empty workspace opens on adding images (#284 W5, decision 1). */
export function experimentSetupShown(mode: string): boolean {
  return mode === "experiment";
}
