"use client";
import {useEffect,useState} from "react";

/** So long something may be on its way before it is offered to ask for it again. */
const LATE_MS=15_000;
/** In the place of what is read: it is on its way (`text`), or it did not come (`lost`), with the way to ask again; so it is for what is on
 * its way for very long (`late`). While it is asked for again (`asking`) the button stays, with the focus. */
export function OnItsWay({text="",lost="",asking=false,className,onAgain}:{text?:string;lost?:string;asking?:boolean;className?:string;onAgain:(late:boolean)=>void}){
  const [late,setLate]=useState(false),[presses,setPresses]=useState(0),free=late||!!lost&&!asking;
  useEffect(()=>{if(lost&&!asking)return;const timer=setTimeout(()=>setLate(true),LATE_MS);return()=>{clearTimeout(timer);setLate(false);};},[lost,asking,presses]);
  return <div className={className} role="status">{lost||text}{(free||!!lost||presses>0)&&<> <button type="button" aria-disabled={!free||undefined}
    onClick={()=>{if(!free)return;setLate(false);setPresses(value=>value+1);onAgain(late);}}>再読み込み</button></>}</div>;
}
