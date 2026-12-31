"use client";
import {useEffect,useLayoutEffect,useRef,useState} from "react";

/** So long something may be on its way before it is offered to ask for it again. */
const LATE_MS=15_000;
/** What can have come in its place, the first that is there. */
const CAME=["[aria-label$='の画像操作']","[role=button][aria-label^='グラフ']","img[alt]:not([alt=''])","h2,h3"];
function focusWhatCame(place:Element){
  const came=CAME.map(kind=>place.querySelector<HTMLElement>(kind)).find(Boolean)??place as HTMLElement;
  if(!came.isConnected||document.activeElement!==document.body)return;
  if(came.tabIndex<0&&!came.hasAttribute("tabindex"))came.tabIndex=-1;
  came.focus({preventScroll:true});
}
/** In the place of what is read: it is on its way (`text`), or it did not come (`lost`), with the way to ask again; so it is for what is on
 * its way for very long (`late`). While it is asked for again (`asking`) the button stays, with the focus, which then goes to what has come. */
export function OnItsWay({text="",lost="",asking=false,className,onAgain}:{text?:string;lost?:string;asking?:boolean;className?:string;onAgain:(late:boolean)=>void}){
  const [late,setLate]=useState(false),[presses,setPresses]=useState(0),free=late||!!lost&&!asking,own=useRef<HTMLDivElement>(null);
  useEffect(()=>{if(lost&&!asking)return;const timer=setTimeout(()=>setLate(true),LATE_MS);return()=>{clearTimeout(timer);setLate(false);};},[lost,asking,presses]);
  useLayoutEffect(()=>{const element=own.current,place=element?.parentElement;return()=>{if(place&&element.contains(document.activeElement))requestAnimationFrame(()=>focusWhatCame(place));};},[]);
  return <div ref={own} className={className} role="status">{lost||text}{(free||!!lost||presses>0)&&<> <button type="button" aria-disabled={!free||undefined}
    onClick={()=>{if(!free)return;setLate(false);setPresses(value=>value+1);onAgain(late);}}>再読み込み</button></>}</div>;
}
