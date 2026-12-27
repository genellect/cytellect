"use client";
import {useEffect, useState} from "react";

/** The images near the part of the page that is seen, and the one that is open: told together a moment after the last of them came or left. */
export function createInView(show: (images: readonly string[]) => void, wait = 60) {
  const near = new Set<string>();
  let opened: string | null = null, timer: ReturnType<typeof setTimeout> | null = null;
  const tell = () => {timer ??= setTimeout(() => {timer = null;show([...new Set([...near, ...opened ? [opened] : []])]);}, wait);};
  return {
    note(image: string, on: boolean) {if (on) near.add(image);else near.delete(image);tell();},
    open(image: string | null) {if (image !== opened) {opened = image;tell();}},
    stop() {if (timer) clearTimeout(timer);timer = null;},
  };
}
/** Of the images in view alone the outlines are read. ``show`` stays the same function, and so does what is returned, which each image calls. */
export function useInView(show: (images: readonly string[]) => void, opened: string | null): (image: string, near: boolean) => void {
  const [view] = useState(() => createInView(show));
  useEffect(() => {view.open(opened);}, [view, opened]);
  useEffect(() => () => view.stop(), [view]);
  return view.note;
}
