"use client";
import {useId,useRef,useState} from "react";
import {planeChoice,readingBelow,readingOptions,timeChoice,type ReadingChoice} from "@/lib/flow/image-reading";
import type {ReviewField} from "@/lib/workspace/review-preview";
import styles from "./connected-workspace.module.css";

/** How the image on screen was read from its files (docs/drafts/open-any-image/plan.md, section 2.3), below the image, and how it is
 * read instead: all images of its form follow. */
export function ImageReading({read,disabled,onRead}:{read:NonNullable<ReviewField["read"]>;disabled:boolean;onRead:(choice:ReadingChoice)=>void}){
  const [open,setOpen]=useState(false),opener=useRef<HTMLButtonElement>(null);
  const {options,plane,time}=readingOptions(read.how),changeable=options.length>0||plane!==null||time!==null,{first,more}=readingBelow(read);
  if(!read.lines.length)return null;
  function close(){setOpen(false);opener.current?.focus();}
  const change=(choice:ReadingChoice)=>{setOpen(false);onRead(choice);};
  return <span className={styles.imageReading} onKeyDown={event=>{if(open&&event.key==="Escape"){event.stopPropagation();close();}}}>
    <span>読み方{first&&`：${first}`}{more>0&&` ほか ${more}`} {(changeable||more>0||!first)&&<button ref={opener} type="button" aria-expanded={open} aria-label={changeable?"読み方を変える":"読み方を見る"} onClick={()=>setOpen(!open)}>{changeable?"変える":"見る"}</button>}</span>
    {open&&<div className={styles.pixelSize} role="dialog" aria-label="画像の読み方">
      {(more>0||!first)&&<ul>{read.lines.map(line=><li key={line}>{line}</li>)}</ul>}
      {options.length>0&&<div className={styles.readingOptions}>{options.map(({key,label,chosen,choice})=><button key={key} type="button" aria-pressed={chosen} disabled={disabled||chosen} onClick={()=>change(choice)}>{label}</button>)}</div>}
      {plane!==null&&<OneOf label="Z の 1 枚だけを使う" of={plane} now={read.how.heights!.mode==="projection"?null:read.how.heights!.first+1} disabled={disabled} onChoose={number=>change(planeChoice(read.how,number))}/>}
      {time!==null&&<OneOf label="使う時刻" of={time} now={read.how.times!.used+1} disabled={disabled} onChoose={number=>change(timeChoice(read.how,number))}/>}
      {changeable&&<p>同じ形のファイルは、すべて同じ読み方になります。輪郭と測定値は取り直します。</p>}
      <div><button type="button" onClick={close}>閉じる</button></div>
    </div>}
  </span>;
}

/** One plane or moment by its number, counted from 1. */
function OneOf({label,of,now,disabled,onChoose}:{label:string;of:number;now:number|null;disabled:boolean;onChoose:(number:number)=>void}){
  const id=useId(),[value,setValue]=useState(now===null?"":String(now)),number=Number(value),usable=Number.isInteger(number)&&number>=1&&number<=of&&number!==now;
  return <form onSubmit={event=>{event.preventDefault();if(usable&&!disabled)onChoose(number);}}>
    <label htmlFor={id}>{label} <input id={id} type="number" min={1} max={of} value={value} onChange={event=>setValue(event.target.value)}/> / {of}</label>
    <button type="submit" disabled={disabled||!usable}>使う</button></form>;
}
