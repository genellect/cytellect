import {useEffect, useRef} from "react";

/** An element that scrolls sideways says with `data-more` whether something is hidden at its right edge: the style lets that
 * edge fade out. */
export function useMore<T extends HTMLElement>() {
  const element = useRef<T>(null);
  useEffect(() => {
    const own = element.current;
    if (!own) return;
    const look = () => own.toggleAttribute("data-more", own.scrollWidth - own.clientWidth - own.scrollLeft > 20), observer = new ResizeObserver(look);
    observer.observe(own);
    for (const child of own.children) observer.observe(child);
    own.addEventListener("scroll", look, {passive: true});
    return () => {observer.disconnect();own.removeEventListener("scroll", look);};
  });
  return element;
}
