"use client";
import {useState} from "react";
import type {Stain} from "@/lib/flow/measures";
import {FigurePanel, type FigureProps} from "./FigurePanel";

interface Props extends FigureProps {
  /** The answer that is there is about what is asked for now. ``coming``: such an answer is on its way. */
  answered: boolean; coming: boolean;
  nuclear: Stain | null;
}

/** The figure that is there stays, with its own title, until there is one of what was chosen since: title and points change in the
 * same moment, and never belong to two things. Where the nuclei are found in another stain that takes a while, and a line says so. */
export function HeldFigure({answered, coming, nuclear, ...figure}: Props) {
  const [seen, setSeen] = useState<FigureProps | null>(null), [held, setHeld] = useState<{figure: FigureProps; nuclear: Stain | null} | null>(null);
  if (answered && seen?.answers !== figure.answers) {setSeen(figure);setHeld(figure.answers[0] ? {figure, nuclear} : null);}
  if (answered || !coming || !held) return <FigurePanel {...figure} answers={answered ? figure.answers : []}/>;
  const {measures, offered, answers, groups, runs, missing, note, shift, waiting, part, measured} = held.figure, other = held.nuclear?.id !== nuclear?.id;
  return <FigurePanel {...figure} {...{measures, offered, answers, groups, runs, missing, note, shift, measured, part}} waiting={other ? waiting : figure.waiting} pending
    before={other ? {text: `核の色を ${nuclear?.label ?? ""} に変えたので、測り直している。この図は、変える前のもの`, waiting: figure.waiting} : null}/>;
}
