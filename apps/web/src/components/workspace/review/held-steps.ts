"use client";
import {useRef,useState} from "react";
import {heldBack} from "@/lib/workspace/api-adapter";
import {waitingInFull} from "@/lib/cloud-messages";
import type {Job} from "@/lib/types";

/** The requests of a view that follow one another: one chain at a time closes its buttons (`lock`, `busy`). While the Web
 * service holds a job back, which can be for days, its chain goes on beside the others (`beside`, by its key) and the view is free. */
export function useSteps(){
  const lock=useRef(false),[busy,setBusy]=useState(""),[beside,setBeside]=useState<Readonly<Record<string,string>>>({});
  /** Whether `busy` is a chain of `begin`, most of which the page begins by itself. */
  const [working,setWorking]=useState(false);
  const without=(key:string)=>(all:Readonly<Record<string,string>>)=>Object.fromEntries(Object.entries(all).filter(([other])=>other!==key));
  /** `about`: what waits, said before the reason. */
  function begin(first:string,doing:string,about=""){
    let key=first,aside=false;lock.current=true;setWorking(true);setBusy(doing);
    const say=(text:string)=>{const own=key;if(aside)setBeside(all=>all[own]===text?all:{...all,[own]:text});else setBusy(text);};
    return {
      /** The next part of the chain. */
      next(name:string,text:string){if(aside)setBeside(without(key));key=name;say(text);},
      /** What a followed job of the chain says: what is being done, or why it waits. */
      telling:(text:string)=>(job:Job)=>{const why=heldBack(job);if(why&&!aside){aside=true;lock.current=false;setWorking(false);setBusy("");}say(why?`${about}${waitingInFull(why,"screen")}`:text);},
      /** Before the chain changes what is shown: until no other one is at it. */
      async settled(){while(aside&&lock.current)await new Promise(resolve=>setTimeout(resolve,100));},
      end(){if(aside)setBeside(without(key));else{lock.current=false;setWorking(false);setBusy("");}},
    };
  }
  return {lock,busy,setBusy,working,beside,begin};
}
export type Step=ReturnType<ReturnType<typeof useSteps>["begin"]>;
