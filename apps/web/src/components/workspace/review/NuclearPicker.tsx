"use client";
import {throughTheSample,type ReviewField} from "@/lib/workspace/review-preview";
import type {Ref} from "react";
import styles from "./connected-workspace.module.css";

/** The colours of one image side by side above it, where neither a name nor the pixels say which one shows nuclei
 * (genellect/cytellect#337): what a researcher sees at a glance is chosen by looking, not by channel number. */
export function NuclearPicker({ref,field,others,disabled,onChoose}:{ref?:Ref<HTMLElement>;field:ReviewField;/** So many more images take the same answer. */others:number;disabled:boolean;/** "": none of them shows nuclei. */onChoose:(channel:string)=>void}){
  // Transmitted light shows no stain.
  const behind=throughTheSample(field),offered=field.channels.filter(({id})=>!behind.has(id));
  return <section className={styles.nuclearPicker} ref={ref} aria-label="核の色">
    <h2>核が写っている画像を選ぶ{others>0&&<small>ほか {others} 枚も同じ</small>}</h2>
    <div>{offered.map(channel=><button key={channel.id} type="button" disabled={disabled} onClick={()=>onChoose(channel.id)}>
      {field.previews[channel.id]?<img src={field.previews[channel.id]} alt=""/>:<span className={styles.pickerWaiting}/>}<strong>{channel.stain||channel.label||channel.id}</strong></button>)}
      <button type="button" className={styles.pickerNone} disabled={disabled} onClick={()=>onChoose("")}>核の画像はない</button></div>
  </section>;
}
