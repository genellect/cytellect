"use client";
import { useEffect, useState } from "react";
import { fetchBlob } from "./api";
import { useAnswer } from "./use-answer";
/** A file of the service as an image. `prepare`: changes the file before it is shown. */
export function usePrivateFile(path:string|null,prepare?:(file:Blob)=>Promise<Blob>) {
 const {value,...answer}=useAnswer(path,async signal=>{const file=await fetchBlob(path!,signal);return prepare?prepare(file):file;});
 const [shown,setShown]=useState<{file:Blob;url:string}|null>(null);
 useEffect(()=>{if(!value)return;const url=URL.createObjectURL(value);setShown({file:value,url});return()=>URL.revokeObjectURL(url);},[value]);
 return {...answer,url:value&&shown?.file===value?shown.url:null};
}
export const usePrivateImage=(path:string|null)=>usePrivateFile(path).url;
