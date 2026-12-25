import {useId, type ReactNode} from "react";
import {refusedGroups, type RefusedFile} from "@/lib/workspace/intake-reasons";
import styles from "./intake.module.css";

interface Props<File extends RefusedFile> {
  title: string;
  files: readonly File[];
  /** The buttons of one file. `save`: saved in another way it can be used. */
  actions: (file: File, save: boolean) => ReactNode;
  /** Opens 「画像の保存のしかた」. */
  onGuide: () => void;
}
/** Names shown at once: more of one reason, or of several reasons, are folded so that the images to add stay in view. */
const SHOWN = 3, REASONS = 2;

/** The files that cannot be used as they are, by reason: how many, the limit with its value, and what to do next (WS-08). */
export function RefusedImages<File extends RefusedFile>({title, files, actions, onGuide}: Props<File>) {
  const groups = refusedGroups(files), heading = useId();
  return <section className={styles.refused} aria-labelledby={heading}>
    <header><h2 id={heading}>{title}：{files.length} 件</h2>
      {groups.some(group => group.save) && <button type="button" onClick={onGuide}>画像の保存のしかた</button>}</header>
    <ul>{groups.map(group => <li key={group.reason}>
      <details open={group.files.length <= SHOWN && groups.length <= REASONS}>
        <summary><strong>{group.reason}：{group.files.length} 件</strong>{group.limit && <small>{group.limit}</small>}<span>{group.next}</span></summary>
        <ul>{group.files.map(({file, value}) => <li key={file.id}>
          <span>{file.name}{value && <small>{value}</small>}{file.place && <small>{file.place}</small>}</span><span className={styles.rowActions}>{actions(file, group.save)}</span></li>)}</ul>
      </details>
    </li>)}</ul>
  </section>;
}
