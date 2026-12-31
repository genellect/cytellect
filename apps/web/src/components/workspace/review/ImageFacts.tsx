"use client";
import {useEffect,useLayoutEffect,useRef,useState} from "react";
import {fieldsText,pixelSizeText,settingsLine,type AcquisitionOverview} from "@/lib/workspace/acquisition";
import type {LimitText} from "@/lib/workspace/saturation";
import {unusedText,type UnusedMarks} from "@/lib/workspace/assignment-suggestions";
import type {ReviewField} from "@/lib/workspace/review-preview";
import type {ReadingChoice} from "@/lib/flow/image-reading";
import {ImageReading} from "./ImageReading";
import styles from "./connected-workspace.module.css";

type Size={x:number;y:number};
const same=(a:Size,b:Size)=>pixelSizeText(a)===pixelSizeText(b);

/** The pixel size of the images in words, with where it came from: 「0.1625 µm（ファイルの記録）」, 「視野で違う」, 「記録なし」. */
export function pixelSizeSummary(fields:readonly ReviewField[]):{text:string;known:Size|null} {
  const own=fields.filter(field=>field.kind!=="reference"),sized=own.filter(field=>field.pixelSizeUm);
  if(!sized.length)return {text:"記録なし",known:null};
  const first=sized[0].pixelSizeUm!;
  if(sized.some(field=>!same(field.pixelSizeUm!,first)))return {text:"視野で違う",known:null};
  if(sized.length<own.length)return {text:`${own.length} 視野中 ${sized.length} 視野に記録`,known:first};
  return {text:`${pixelSizeText(first)}（${sized.every(field=>field.pixelSizeSource==="file")?"ファイルの記録":"入力"}）`,known:first};
}

/** What the images' files say, below the images (genellect/cytellect#337): how the selected one was read, the pixel size the
 * areas are read with, which can be changed at any time, and whether the acquisition settings are the same in the records.
 * Nothing is confirmed. */
export function ImageFacts({fields,selected,limit=null,overview,groupOf,disabled,onPixelSize,onRead,placed,unused=[],onPlaced}:{fields:readonly ReviewField[];selected?:string;
  /** The largest brightness that the image can hold in the stain shown, with where it was found (lib/workspace/saturation.ts). */limit?:LimitText|null;overview:AcquisitionOverview|null;groupOf:(fieldId:string)=>string|null|undefined;disabled:boolean;onPixelSize:(fieldIds:string[],x:number,y:number)=>Promise<unknown>;onRead:(fieldId:string,choice:ReadingChoice)=>void;
  /** Where the runs and groups were read; absent once they are the researcher's own. `onPlaced` opens 実験, where they are changed. */placed?:"folder"|"name"|null;
  /** Marks in the names that tell images of one group apart and were not used. */unused?:readonly UnusedMarks[];onPlaced?:()=>void}){
  const {text,known}=pixelSizeSummary(fields);
  const [open,setOpen]=useState(false),[value,setValue]=useState(""),[valueY,setValueY]=useState<string|null>(null),[scope,setScope]=useState<"all"|"selected">("all");
  const input=useRef<HTMLInputElement>(null),opener=useRef<HTMLButtonElement>(null),own=fields.find(field=>field.id===selected);
  useEffect(()=>{if(open)input.current?.select();},[open]);
  const settings=overview&&settingsLine(overview.settings,ids=>fieldsText(ids,groupOf));
  // Pixels that are not square keep two sizes; the others need one.
  const size=Number(value),sizeY=valueY===null?size:Number(valueY),usable=(text:string)=>!!text.trim()&&Number(text)>0&&Number(text)<1e6,valid=usable(value)&&(valueY===null||usable(valueY));
  function close(){setOpen(false);opener.current?.focus();}
  function change(){if(!valid)return;const ids=scope==="selected"&&selected?[selected]:fields.filter(field=>field.kind!=="reference").map(field=>field.id);setOpen(false);void onPixelSize(ids,size,sizeY);}
  return <div className={styles.imageFacts}>
    {own?.read&&<ImageReading key={own.id} read={own.read} disabled={disabled} onRead={choice=>onRead(own.id,choice)}/>}
    <span>画素：{text} <button ref={opener} type="button" disabled={disabled} aria-expanded={open} onClick={()=>{setValue(known?String(Number(known.x.toPrecision(4))):"");setValueY(known&&known.x!==known.y?String(Number(known.y.toPrecision(4))):null);setScope("all");setOpen(!open);}}>{text==="記録なし"?"入力":"変える"}</button></span>
    {overview&&(limit?<LimitItem settings={overview.settings} line={settings!} limit={limit}/>:<span>{settings}</span>)}
    {(placed||unused.length>0)&&<span>{placed?<>群と実験回：{placed==="folder"?"フォルダー名":"ファイル名"}{unused.length>0&&`（${unusedText(unused)}）`}</>:unusedText(unused)} <button type="button" disabled={disabled} aria-label="群と実験回を変える" onClick={onPlaced}>{placed?"変える":"群と実験回を変える"}</button></span>}
    {open&&<form className={styles.pixelSize} role="dialog" aria-label="画素の大きさ" onSubmit={event=>{event.preventDefault();change();}} onKeyDown={event=>{if(event.key==="Escape"){event.stopPropagation();close();}}}>
      <label>画素の大きさ{valueY===null?"":"（横）"} <input ref={input} inputMode="decimal" value={value} onChange={event=>setValue(event.target.value)}/> µm</label>
      {valueY!==null&&<label>画素の大きさ（縦） <input inputMode="decimal" value={valueY} onChange={event=>setValueY(event.target.value)}/> µm</label>}
      <label>対象 <select value={scope} onChange={event=>setScope(event.target.value as typeof scope)}><option value="all">全視野</option>{selected&&<option value="selected">選択した視野</option>}</select></label>
      <p>µm² の値だけが変わります。輪郭と画素値はそのままです。</p>
      <div><button type="submit" className={styles.primary} disabled={!valid||disabled}>変える</button><button type="button" onClick={close}>閉じる</button></div>
    </form>}
  </div>;
}

const ITEM="撮影設定：";
/** What the files say of the acquisition, with the limit of the brightness, which takes no line from the image: the row below it is
 * measured, and as much of 「明るさの上限 4,095（画素の値から）」 is shown as makes it no higher: all, 「上限 4,095」, or nothing. The whole
 * stands in the title and is read out. It takes the place of 「記録なし」. */
function LimitItem({settings,line,limit}:{settings:AcquisitionOverview["settings"];line:string;limit:LimitText}){
  const item=useRef<HTMLSpanElement>(null),blank=settings.state==="absent"||settings.state==="partial"&&!settings.recorded_field_ids.length;
  const words=`明るさの上限 ${limit.limit}${limit.from?`（${limit.from}）`:""}`;
  // Measured when its own words change, and when what stands beside it or the width of the row does.
  useLayoutEffect(()=>{
    const own=item.current,row=own?.parentElement?.parentElement;if(!own||!row)return;
    const fit=()=>{const height=(room:string)=>{own.dataset.room=room;return row.offsetHeight;},least=height("0");if(height("2")>least&&height("1")>least)height("0");};
    fit();const observer=new ResizeObserver(fit);observer.observe(row);observer.observe(own.parentElement!);return()=>observer.disconnect();
  },[line,words]);
  return <span ref={item} className={styles.limitItem} title={blank?words:`${line}、${words}`}>{ITEM}<span data-blank={blank||undefined}>{line.slice(ITEM.length)}<span data-part="1">、</span></span>
    <span data-part="2">明るさの</span><span data-part="1">上限 {limit.limit}</span>{limit.from&&<span data-part="2">（{limit.from}）</span>}</span>;
}
