import {EMPTY, type Experiment} from "./experiment";
import {merged, sameExperiment} from "./merge";

/**
 * The experiment on the screen, beside the one that is saved. The same analysis may be open in another window, or on the computer at home:
 * what was saved there is taken in, what the researcher did here is put on top of it, and nothing of either is lost without a word.
 */
export interface Kept {
  /** The analysis that it belongs to; none before one is open. */
  workspace: string | undefined;
  experiment: Experiment;
  /** How often something came from elsewhere. */
  moves: number;
  /** What became of the changes made here when something came last: ``over``, both had changed the same and this screen counts; ``lost``, the
   * image or the group of a change is gone. */
  note: "over" | "lost" | null;
}

/** What the service holds, as an experiment of this screen; an older design is none. */
const own = (saved: unknown): Experiment => (saved as Experiment | null)?.version === EMPTY.version ? saved as Experiment : EMPTY;

export function createKeeper() {
  let state: Kept = {workspace: undefined, experiment: EMPTY, moves: 0, note: null}, base = EMPTY, version = 0;
  const listeners = new Set<() => void>(), publish = (next: Partial<Kept>) => {state = {...state, ...next};for (const listener of listeners) listener();};
  const keeper = {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => state,
    /** Another analysis is open. */
    open(workspace: string | undefined, saved: unknown, at: number) {base = own(saved);version = at;publish({workspace, experiment: base, moves: 0, note: null});},
    /** The experiment as the researcher has it now. */
    keep(experiment: Experiment) {publish({experiment});},
    /** What was read from the service. A reading that is older than what was saved since says nothing. */
    receive(saved: unknown, at: number) {
      if (at < version) return;
      const theirs = own(saved);
      version = at;
      if (sameExperiment(theirs, base)) return;
      const {experiment, over, lost} = merged(base, state.experiment, theirs);
      base = theirs;
      publish({experiment: sameExperiment(experiment, state.experiment) ? state.experiment : experiment, moves: state.moves + 1, note: lost ? "lost" : over ? "over" : null});
    },
    /** What is to be saved, on top of what the service holds now. */
    take(saved: unknown, at: number): Experiment {keeper.receive(saved, at);return state.experiment;},
    /** It was saved like this. */
    kept(saved: unknown, at: number) {base = own(saved);version = at;},
  };
  return keeper;
}
