"use client";
import {useEffect,useEffectEvent,useId,useRef} from "react";
import {fetchBlob} from "@/lib/api";
import {useAnswer} from "@/lib/use-answer";
import {drawMarks,markAt} from "./figure-marks";
import {sanitizeFigureSvg} from "./figure-svg";
import {OnItsWay} from "./OnItsWay";
import styles from "./connected-results.module.css";

export const FIGURE_FAILED="図を読み込めません。";
export type FigurePart="figure"|"x"|"y"|"series";
export type FigureSource={field_id?:string;region_id?:number;nucleus_id?:number;condition?:string;sample?:string;experimental_unit?:string};
/** Matplotlib's axis/collection IDs identify presentation elements, not invented data points. */
export function EditableFigure({path,onSelect,onSource,onSettled}:{/** The drawing is there, or does not come. */onSettled?:()=>void;path:string;onSelect:(part:FigurePart)=>void;onSource?:(source:FigureSource)=>void}){
  const host=useRef<HTMLDivElement>(null);
  const prefix=useId().replace(/[^a-zA-Z0-9]/g,"")+"-";
  // In a figure of very many nuclei their marks are one picture; a click still finds the nucleus under it.
  const {value,lost,asking,again}=useAnswer(path,async signal=>{const text=await (await fetchBlob(path,signal)).text(),drawn=drawMarks(text);return {drawn,svg:sanitizeFigureSvg(drawn?.svg??text,prefix)};}),svg=value?.svg;
  const stands=!!value||lost,settled=useEffectEvent(()=>onSettled?.());
  useEffect(()=>{if(stands)settled();},[stands,path]);
  // The sanitized nodes are inserted as nodes; the figure is never re-parsed from a string.
  useEffect(()=>{const element=host.current;if(!element||!svg)return;element.replaceChildren(document.importNode(svg,true));return()=>{element.replaceChildren();};},[svg]);
  function pictured(element:Element,event:{clientX:number;clientY:number}){
    const place=element.localName==="image"&&value?.drawn?(element as SVGGraphicsElement).getScreenCTM():null;if(!place)return undefined;
    const {x,y}=new DOMPoint(event.clientX,event.clientY).matrixTransform(place.inverse());return markAt(value!.drawn!,x,y);
  }
  function openSource(element:Element,event?:{clientX:number;clientY:number}){const source=element.closest('[data-cytellect-source]')?.getAttribute('data-cytellect-source')??(event&&pictured(element,event));if(source&&onSource){try{const value=JSON.parse(source) as FigureSource;if(typeof value.field_id==='string'||typeof value.experimental_unit==='string'){onSource(value);return true;}}catch{/* invalid source annotations never navigate */}}return false;}
  return svg?<div ref={host} className={styles.editableFigure} role="button" tabIndex={0} aria-label="グラフを選択。軸で表示設定を編集、点から元データを表示"
    onKeyDown={event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();if(!openSource(event.target as Element))onSelect("figure");}}}
    onClick={event=>{const element=event.target as Element;if(openSource(element,event))return;const axis=element.closest('[data-figure-id^="matplotlib.axis_"]')?.getAttribute("data-figure-id");onSelect(axis?.endsWith("_1")?"x":axis?.endsWith("_2")?"y":element.closest('[data-figure-id^="PathCollection"],[data-figure-id^="PolyCollection"],[data-figure-id^="cytellect-source-points-"]')?"series":"figure");}}/>:<OnItsWay text="図を読み込み中…" lost={lost?FIGURE_FAILED:""} asking={asking} onAgain={again}/>;
}
