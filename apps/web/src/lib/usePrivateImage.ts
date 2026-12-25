"use client";
import { useEffect, useState } from "react";
import { fetchBlob } from "./api";
/** `prepare`: changes the file before it is shown (the same function at every render). */
export function usePrivateImage(path:string|null,prepare?:(file:Blob)=>Promise<Blob>) {
 const [url,setUrl]=useState<string|null>(null);
 useEffect(() => {
  setUrl(null); if(!path) return;
  const controller=new AbortController(); let objectUrl:string|undefined;
  fetchBlob(path,controller.signal).then(blob=>prepare?prepare(blob):blob).then(blob=>{ if(!controller.signal.aborted){objectUrl=URL.createObjectURL(blob);setUrl(objectUrl);} }).catch(()=>{});
  return ()=>{controller.abort();if(objectUrl) URL.revokeObjectURL(objectUrl);};
 },[path,prepare]);
 return url;
}
