"use client";
import {useEffect, useRef, useState, type ReactNode} from "react";

/** A part that opens while it is needed. It does not close while somebody is in it: results may arrive as it is filled in. */
export function NeededDetails({needed, summary, className, children}: {needed: boolean; summary: string; className?: string; children?: ReactNode}) {
  const [first] = useState(needed), part = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const own = part.current!;
    if (needed || !own.contains(document.activeElement)) own.open = needed;
  }, [needed]);
  return <details ref={part} open={first} className={className}><summary>{summary}</summary>{children}</details>;
}
