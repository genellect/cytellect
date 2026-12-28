"use client";
/** Images dropped anywhere on a page of the Web service, whatever it shows at that moment: no browser opens them in its place. */
import {useEffect, useState} from "react";
import {droppedFiles, FOLDER_UNREADABLE, NO_IMAGES} from "@/lib/workspace/dropped-files";

/** `files`: all that were dropped or chosen on this page so far, in order; `unopened`: what the browser could not open of them. `over`: something is held over the page now. */
export interface Dropped {files: File[]; unopened: string[]; over: boolean; problem: string}
const NOTHING: Dropped = {files: [], unopened: [], over: false, problem: ""};
const holdsFiles = (event: DragEvent) => !!event.dataTransfer?.types.includes("Files");

/** Keeps what is dropped, also while the page still asks who is signed in or fetches the next screen, until there is a screen
 * that takes it. What a part of the page takes itself (`preventDefault`) is not kept here. */
export function useDropped(): [Dropped, (files: File[], unopened?: string[]) => void] {
  const [dropped, setDropped] = useState(NOTHING);
  const take = (files: File[], unopened: string[] = []) => setDropped(before => files.length ? {...before, files: [...before.files, ...files], unopened: [...before.unopened, ...unopened], problem: ""}
    : {...before, problem: unopened.length ? FOLDER_UNREADABLE : NO_IMAGES});
  useEffect(() => {
    const over = (value: boolean) => setDropped(before => before.over === value ? before : {...before, over: value});
    const onOver = (event: DragEvent) => {
      if (event.defaultPrevented || !holdsFiles(event)) return;
      event.preventDefault(); event.dataTransfer!.dropEffect = "copy"; over(true);
    };
    const onLeave = (event: DragEvent) => {if (!event.relatedTarget) over(false);};
    const onDrop = (event: DragEvent) => {
      over(false);
      if (event.defaultPrevented || !holdsFiles(event)) return;
      event.preventDefault();
      setDropped(before => ({...before, problem: ""}));
      void droppedFiles(event.dataTransfer!).then(({files, unopened}) => take(files, unopened));
    };
    // A page that 「戻る」 brings back may have another person in front of it.
    const back = (event: PageTransitionEvent) => {if (event.persisted) setDropped(NOTHING);};
    window.addEventListener("dragover", onOver); window.addEventListener("dragleave", onLeave); window.addEventListener("drop", onDrop); window.addEventListener("pageshow", back);
    return () => {window.removeEventListener("dragover", onOver); window.removeEventListener("dragleave", onLeave); window.removeEventListener("drop", onDrop); window.removeEventListener("pageshow", back);};
  }, []);
  return [dropped, take];
}

/** On a screen that has no use for images: nothing happens to them. */
export function useNoDrop() {
  useEffect(() => {
    const refuse = (event: DragEvent) => {if (holdsFiles(event)) {event.preventDefault(); event.dataTransfer!.dropEffect = "none";}};
    window.addEventListener("dragover", refuse); window.addEventListener("drop", refuse);
    return () => {window.removeEventListener("dragover", refuse); window.removeEventListener("drop", refuse);};
  }, []);
}
