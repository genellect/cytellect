"use client";
import {listChannel,listImage,throughTheSample,type ReviewField} from "@/lib/workspace/review-preview";
import {FieldImage} from "./FieldImage";
import styles from "./connected-workspace.module.css";

/** So many of the images that share the answer are shown; the line says how many there are. */
const SHOWN=8;

/** The images of one field side by side, when no recorded stain name says which one shows nuclei
 * (genellect/cytellect#337): what a researcher sees at a glance is chosen by looking, not by channel number. */
export function NuclearPicker({field,others,total,disabled,onChoose,onNone,onLeaveOut}:{field:ReviewField;/** The images that the answer is saved for as well. */others:readonly ReviewField[];total:number;disabled:boolean;onChoose:(channel:string)=>void;onNone:()=>void;/** This image alone is not analysed. */onLeaveOut:()=>void}){
  // Transmitted light shows no stain; where there is nothing else, it is shown all the same.
  const behind=throughTheSample(field),stained=field.channels.filter(({id})=>!behind.has(id)),offered=stained.length?stained:field.channels;
  return <section className={styles.nuclearPicker} aria-label="核の画像">
    <h2>核が写っている画像を選ぶ</h2>
    {total>1&&<p>{field.label}{others.length>0&&`、ほか ${others.length} 枚も同じ`}</p>}
    <div>{offered.map(channel=><button key={channel.id} type="button" disabled={disabled} onClick={()=>onChoose(channel.id)}>
      {field.previews[channel.id]?<img src={field.previews[channel.id]} alt=""/>:<span className={styles.pickerWaiting}>読み込み中…</span>}<strong>{channel.stain||channel.label||channel.id}</strong></button>)}</div>
    {others.length>0&&<ul className={styles.pickerOthers} aria-label="同じ答えになる画像">{others.slice(0,SHOWN).map(other=><li key={other.id}><FieldImage id={other.id} src={listImage(other,listChannel(other))}/><span>{other.label}</span></li>)}</ul>}
    <button type="button" className={styles.pickerNone} disabled={disabled} onClick={onNone}>核の画像はない</button>
    {total>1&&<button type="button" className={styles.pickerNone} disabled={disabled} onClick={onLeaveOut}>この視野を除外</button>}
  </section>;
}
