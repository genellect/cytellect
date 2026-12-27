"use client";
import {useEffect, useRef, useState, type ReactNode} from "react";

/** A part that opens while it is needed. A result may arrive as somebody fills it in: it then stays open, and closes with the
 * next one (`arrived` names the last) once nobody is in it. */
export function NeededDetails({needed, arrived, summary, className, children}: {needed: boolean; arrived?: string; summary: string; className?: string; children?: ReactNode}) {
  const [first] = useState(needed), part = useRef<HTMLDetailsElement>(null), held = useRef(false);
  const inside = () => part.current!.contains(document.activeElement);
  useEffect(() => {
    held.current = !needed && part.current!.open && inside();
    if (!held.current) part.current!.open = needed;
  }, [needed]);
  useEffect(() => {if (held.current && !inside()) held.current = part.current!.open = false;}, [arrived]);
  return <details ref={part} open={first} className={className}><summary>{summary}</summary>{children}</details>;
}
