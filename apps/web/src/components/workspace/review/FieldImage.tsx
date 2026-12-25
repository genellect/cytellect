"use client";
import {createContext,useContext,useEffect,useRef,useState,type ReactNode} from "react";

const BLANK="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
type Watch=(element:Element,id:string)=>()=>void;
const Watching=createContext<Watch|null>(null);

/** Tells which of the watched cards are in view, whenever that changes. Where the browser cannot tell, all of them are. */
export function watchCards(report:(ids:string[])=>void):Watch{
  const ids=new Map<Element,string>(),inView=new Set<Element>();let queued=false;
  const tell=()=>{if(queued)return;queued=true;queueMicrotask(()=>{queued=false;report([...new Set([...inView].map(element=>ids.get(element)!))]);});};
  const observer=typeof IntersectionObserver==="undefined"?null:new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries)if(isIntersecting&&ids.has(target))inView.add(target);else inView.delete(target);tell();});
  return (element,id)=>{ids.set(element,id);if(observer)observer.observe(element);else{inView.add(element);tell();}
    return()=>{observer?.unobserve(element);ids.delete(element);if(inView.delete(element))tell();};};
}
/** The lists inside ask for the images of the cards in view (`onChange`), not for those of every field. */
export function CardsInView({onChange,children}:{onChange:(ids:string[])=>void;children:ReactNode}){
  const [watch]=useState(()=>watchCards(onChange));
  return <Watching.Provider value={watch}>{children}</Watching.Provider>;
}
/** A field's image in a list. Its place is there before the image is read. */
export function FieldImage({id,src,alt=""}:{id:string;src?:string;alt?:string}){
  const image=useRef<HTMLImageElement>(null),watch=useContext(Watching);
  useEffect(()=>image.current&&watch?watch(image.current,id):undefined,[watch,id]);
  return <img ref={image} src={src||BLANK} alt={alt} decoding="async"/>;
}
