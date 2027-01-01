"use client";
import type {RunPreparation} from "@/lib/workspace/experiment-design";
import styles from "./connected-results.module.css";

const OPTIONS:Array<[RunPreparation,string]>=[["separate","別々に用意した"],["shared","同じ細胞を分けた"],["unknown","分からない"]];

/** 「Rep1〜3」 for runs numbered in a row under one name, 「Rep1・Rep2」 for a few, or how many there are. */
export function runsName(labels:readonly string[]):string {
  const parts=labels.map(label=>/^(.*?)(\d+)$/.exec(label));
  if(labels.length>1&&parts.every(part=>part&&part[1]===parts[0]![1])&&parts.every((part,index)=>Number(part![2])===Number(parts[0]![2])+index))
    return `${labels[0]}${labels.length>2?"〜":"・"}${parts.at(-1)![2]}`;
  const text=labels.join("・");
  return labels.length<=3&&text.length<=18&&text?text:`実験回 ${labels.length} 回`;
}

/** How the cells of the runs were prepared: the one fact the p value needs and only the researcher knows (E-05,
 * genellect/cytellect#337). It is a choice among the settings, not a confirmation: nothing is chosen at first, every
 * other result shows without it, and the recorded dates stand beside it without ever answering it. */
export function RunChoice({name,note,value,dates,outcome,disabled,onChange}:{name:string;/** What the source of 「見本の画像で試す」 says of them. */note?:string;value:RunPreparation|null;dates:string;outcome:string;disabled:boolean;onChange:(value:RunPreparation)=>void}){
  return <div className={styles.runChoice} role="group" aria-label={`${name} の細胞`}><span>{name} の細胞</span>{note&&<small>{note}</small>}
    {/* Kept focusable while the answer is saved and calculated: a disabled button would lose the keyboard's place. */}
    {OPTIONS.map(([key,label])=><button key={key} type="button" aria-pressed={value===key} aria-disabled={disabled||undefined} onClick={()=>{if(!disabled)onChange(key);}}>{label}</button>)}
    <small>撮影日：{dates}</small><small role="status">{outcome}</small></div>;
}
