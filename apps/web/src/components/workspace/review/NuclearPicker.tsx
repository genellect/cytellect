"use client";
import type {ReviewField} from "@/lib/workspace/review-preview";
import styles from "./connected-workspace.module.css";

/** The images of one field side by side, when no recorded stain name says which one shows nuclei
 * (genellect/cytellect#337): what a researcher sees at a glance is chosen by looking, not by channel number. */
export function NuclearPicker({field,count,total,disabled,onChoose,onNone}:{field:ReviewField;/** The fields with the same channels. */count:number;total:number;disabled:boolean;onChoose:(channel:string)=>void;onNone:()=>void}){
  // Transmitted light shows no stain; where there is nothing else, it is shown all the same.
  const behind=new Set(field.read?.how.colours.flatMap(colour=>colour.transmitted?[colour.channel_id]:[])),stained=field.channels.filter(({id})=>!behind.has(id)),offered=stained.length?stained:field.channels;
  return <section className={styles.nuclearPicker} aria-label="核の画像">
    <h2>核が写っている画像を選ぶ</h2>
    {count<total&&<p>{count===1?field.label:`${field.label} と同じ染色の ${count} 視野`}</p>}
    <div>{offered.map(channel=><button key={channel.id} type="button" disabled={disabled} onClick={()=>onChoose(channel.id)}>
      {field.previews[channel.id]?<img src={field.previews[channel.id]} alt=""/>:<span className={styles.pickerWaiting}>読み込み中…</span>}<strong>{channel.stain||channel.label||channel.id}</strong></button>)}</div>
    <button type="button" className={styles.pickerNone} disabled={disabled} onClick={onNone}>核の画像はない</button>
  </section>;
}
