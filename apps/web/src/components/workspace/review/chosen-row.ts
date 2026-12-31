import {useEffect,type RefObject} from "react";

/** Brings the row of the chosen region into view in its table. Only the table moves (`container`), not the area it shares
 * with the image. A browser without `container` scrolls the area too, where the two stand one above the other. */
export function useChosenRowInView(body:RefObject<HTMLTableSectionElement|null>,selected:number|undefined){
  useEffect(()=>{if(selected===undefined)return;
    const nearest:ScrollIntoViewOptions&{container:"nearest"}={block:"nearest",container:"nearest"};
    body.current?.querySelector("tr[aria-selected=true]")?.scrollIntoView(nearest);
  },[body,selected]);
}
