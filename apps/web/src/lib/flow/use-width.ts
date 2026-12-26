import {useEffect, useRef, useState} from "react";

/** The width of an element, followed when it changes; `first` until it is known. */
export function useWidth(first = 0) {
  const element = useRef<HTMLDivElement>(null), [width, setWidth] = useState(first);
  useEffect(() => {
    if (!element.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(element.current);
    return () => observer.disconnect();
  }, []);
  return [element, width] as const;
}
