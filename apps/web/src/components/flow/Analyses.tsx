"use client";
import {useRouter} from "next/navigation";
import {useEffect, useState} from "react";
import {savedWorkspaces} from "@/lib/workspace/review-preview";
import {Menu} from "./Menu";

const MOST = 30, DAY = new Intl.DateTimeFormat("ja-JP", {month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit"});
/** The analyses before this one, to go back to. */
export function Analyses({current}: {current: string | undefined}) {
  const router = useRouter(), [saved, setSaved] = useState<Awaited<ReturnType<typeof savedWorkspaces>>>([]);
  useEffect(() => {let gone = false;savedWorkspaces().then(all => {if (!gone) setSaved(all);}, () => {});return () => {gone = true;};}, [current]);
  const others = saved.filter(({id}) => id !== current).slice(0, MOST);
  return others.length > 0 && <Menu label="前の解析" choices={others.map(({id, title, created}) => ({key: id, label: `${title}（${DAY.format(created * 1000)}）`,
    onChoose: () => router.push(`/workspace?view=flow&id=${encodeURIComponent(id)}`)}))}/>;
}
