import type {SampleSet} from "@/lib/sample-images";
import styles from "./sample-credit.module.css";

/** Whose images they are, beside the list of an analysis that began with 「見本の画像で試す」. */
export function SampleCredit({set}: {set: SampleSet}) {
  return <div className={styles.credit}>
    <p><span>見本の画像：{set.authors}</span> <span><a href={set.licencePage} target="_blank" rel="noreferrer">{set.licence}</a> <a href={set.page} target="_blank" rel="noreferrer">{set.source}</a></span></p>
    <details><summary>見本について</summary><p>公開画像の一部で、画素の値は元のままです。{set.replicates}</p></details>
  </div>;
}
