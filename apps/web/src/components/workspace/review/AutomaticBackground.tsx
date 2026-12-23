"use client";

import type {AutomaticBackgrounds} from "./automatic-background";
import styles from "./connected-results.module.css";

/** A saved background is a pixel median: a whole number or a half, shown as saved. */
const shown=(value:number)=>value.toLocaleString("ja-JP",{maximumFractionDigits:1});

/** The estimated background behind corrected values, by group, with the raw comparison and each field's image one step away. The estimate is not
 * confirmed by a person, and in a field with few gaps between cells it can take in the cells themselves (methods.md). */
export function AutomaticBackground({value,stain,fieldLabels,onField,onRaw}:{value:AutomaticBackgrounds;stain:string;fieldLabels:Record<string,string>;onField:(field:string)=>void;onRaw?:()=>void}){
  const several=value.groups.length>1,integrated=value.metric.startsWith("integrated");
  return <section className={`${styles.summary} ${styles.background}`} aria-label="背景の推定値">
    <h4>引いた背景（{stain}、自動推定・未確認）</h4>
    <table className={styles.runTable}><thead><tr><th scope="col">{several?"群":"視野"}</th><th scope="col">背景の値（最小〜最大）</th><th scope="col">視野の数</th></tr></thead>
      <tbody>{value.groups.map(group=><tr key={group.group??""}><th scope="row">{group.group??"全視野"}</th>
        <td>{group.low===null?"—":group.low===group.high?shown(group.low):`${shown(group.low)}〜${shown(group.high!)}`}</td>
        <td>{group.fields}{group.missing>0?`（推定できない ${group.missing}）`:""}</td></tr>)}</tbody></table>
    <p>{several?integrated?"背景の値が群で違うと、「その差 × 領域の画素数」の分だけ、補正後の群の差が変わります。":"背景の値が群で違うと、その分だけ補正後の群の差が変わります。":""}細胞が密で、細胞のない部分が少ない視野では、背景を高く見積もることがあります。</p>
    {onRaw&&<button type="button" onClick={onRaw}>原値で比べる</button>}
    <details><summary>視野ごとの背景の値（高い順）</summary>{value.groups.map(group=><div key={group.group??""}>{group.group&&<p>{group.group}</p>}
      <ul>{group.values.map(item=><li key={item.field}><button type="button" title="この視野の画像を開く" onClick={()=>onField(item.field)}>{fieldLabels[item.field]??"視野"}</button> {item.value===null?"推定できない":shown(item.value)}</li>)}</ul></div>)}</details>
  </section>;
}
