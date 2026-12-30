/** What comes out, for someone who has no analysis yet: ten wells of a plate above the counts of their dose, on one axis. Real images and
 * real counts (public/samples/NOTICE-entry.json). */
import styles from "./entry.module.css";

/** Nuclei in one image of each of the six wells of a dose (rows B to G), and the dose in nM. */
const DOSES: [dose: string, counts: number[]][] = [
  ["DMSO", [28, 13, 22, 16, 30, 12]], ["0.012", [30, 15, 30, 13, 12, 12]], ["0.037", [19, 26, 6, 20, 26, 3]], ["0.11", [37, 11, 18, 23, 19, 24]],
  ["0.33", [4, 39, 30, 2, 13, 1]], ["1", [20, 11, 7, 8, 13, 8]], ["3", [17, 3, 1, 35, 17, 11]], ["9", [1, 3, 24, 3, 3, 1]],
  ["27", [3, 14, 3, 4, 6, 16]], ["81", [2, 7, 6, 5, 7, 3]]];
const HEIGHT = 280, TOP = 40;
const y = (count: number) => HEIGHT * (1 - count / TOP);
/** The middle of a well in the row of images: ten of 256 px with 12 px between them. */
const x = (index: number) => `${(index * 268 + 128) / 26.68}%`;
/** Equal counts stand side by side. */
const aside = (counts: number[], at: number) => {const before = counts.slice(0, at).filter(count => count === counts[at]).length; return (before % 2 ? 1 : -1) * Math.ceil(before / 2) * 8;};

export default function Example() {
  // On a phone the plate is wider than its sheet and moves inside it, also with the keyboard.
  return <section className={`${styles.sheet} ${styles.example}`} aria-labelledby="example">
    <h2 id="example">例：薬の濃度と、画像 1 枚あたりの核の数</h2>
    <div className={styles.scroll} tabIndex={0} role="group" aria-labelledby="example"><div className={styles.plate}>
      <img src="/samples/example-wells.webp" width={2668} height={256} alt="濃度ごとに 1 枚の、核の画像"/>
      <svg height={HEIGHT} role="img" aria-label="パクリタキセルの濃度ごとの核の数。平均は、DMSO で 20、0.11 nM で 22、9 nM で 6、81 nM で 5">
        {[0, 10, 20, 30, 40].map(count => <g key={count}><line x2="100%" y1={y(count)} y2={y(count)} data-zero={!count || undefined}/><text x={-10} y={y(count) + 4} textAnchor="end">{count}</text></g>)}
        {DOSES.map(([dose, counts], index) => {
          const mean = y(counts.reduce((sum, count) => sum + count) / counts.length);
          return <g key={dose}>
            {counts.map((count, at) => <circle key={at} cx={x(index)} cy={y(count)} r={3.4} transform={`translate(${aside(counts, at)})`}/>)}
            <svg x={x(index)} overflow="visible"><path d={`M-20 ${mean}h40`}/><text y={HEIGHT + 20} textAnchor="middle" data-dose>{dose}</text></svg>
          </g>;
        })}
        <line x1={x(1)} x2={x(9)} y1={HEIGHT + 32} y2={HEIGHT + 32}/><text x={x(5)} y={HEIGHT + 50} textAnchor="middle">パクリタキセル（nM）</text>
      </svg>
    </div></div>
    <p>上：核（DAPI）。それぞれの濃度の 6 枚から、平均に最も近い 1 枚。下：点は画像 1 枚、横線は平均。<br/>
      画像：<a href="https://doi.org/10.5281/zenodo.11237850" target="_blank" rel="noopener noreferrer">Calistri・Heiser、CC BY 4.0</a></p>
  </section>;
}
