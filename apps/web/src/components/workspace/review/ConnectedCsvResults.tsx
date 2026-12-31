"use client";
import {useEffect,useEffectEvent,useLayoutEffect,useRef,useState,type ReactNode} from "react";
import {ApiError,download,errorCodeMessage,errorMessage,post,request} from "@/lib/api";
import {noteFigures} from "@/lib/seen-figures";
import {followJob} from "@/lib/workspace/api-adapter";
import {usePrivateFile} from "@/lib/usePrivateImage";
import {formatValue} from "@/lib/types";
import {checkedPlot,numericFigureFiles} from "./connected-results-model";
import {OnItsWay} from "./OnItsWay";
import {EditableFigure,FIGURE_FAILED,type FigurePart} from "./EditableFigure";
import styles from "./connected-results.module.css";
import {useSteps,type Step} from "./held-steps";
import {ErrorText,useShowcaseUi} from "./showcase-ui";
import {AxisControls,axisPlotOptions,emptyAxis,type AxisState} from "./AxisControls";
import {RunChoice,runsName} from "./RunChoice";
import {controlGroup} from "@/lib/workspace/channel-words";
import {runDatesText} from "@/lib/workspace/acquisition";
import type {RunPreparation} from "@/lib/workspace/experiment-design";
import {formatNumber,formatP} from "@/lib/result-summary";

interface NumericTable {table_id:string;row_count:number;metadata:{conditions:string[];unit:string;assay:string};
  /** What the table's own columns say: its groups, whether they are paired, and the dates (genellect/cytellect#337). */
  design:{comparable:boolean;paired:boolean;units:Record<string,string[]>;runs:string[];dates:string[];undated_rows:number}}
interface Difference {group_a:string;group_b:string;mean_a:number;mean_b:number;difference:number;runs:Array<{pair:string;value_a:number;value_b:number;difference:number}>}
interface NumericResult {table_id:string;spec:{mode:string;paired?:boolean;runs?:string};differences?:Difference[];figure:{source_files:string[];formats?:string[]};comparisons?:Array<Record<string,unknown>>;field_summary?:Array<{field_id:string;selected_rows:number;median:number|null;q1:number|null;q3:number|null}>}
/** One calculation of a table. */
interface CsvResult {job:string;figureJob:string;result:NumericResult}
/** Descriptive observations and declared experimental-unit comparisons share saved table identity. */
export function ConnectedCsvResults({workspace,mode,onImages,aiOpen=false,sideSwitch=null,hidden=false}:{hidden?:boolean;workspace:string;mode:"statistics"|"figure";onImages:()=>void;aiOpen?:boolean;sideSwitch?:ReactNode}){
  const [table,setTable]=useState<NumericTable|null>(null),[results,setResults]=useState<Readonly<Record<string,CsvResult>>>({});
  const [baseline,setBaseline]=useState(""),[comparisons,setComparisons]=useState<string[]>([]),[paired,setPaired]=useState(false),[runs,setRuns]=useState<RunPreparation|null>(null);
  const [operation,setOperation]=useState<"distribution"|"comparison">("distribution");
  const {lock,busy,beside,begin}=useSteps(),[failed,setFailed]=useState({of:"",text:""});
  // What is calculated from: the table and the choices. A finished result is kept under them and shown for them alone, with its p
  // value, its figure and its files, whatever ended last. What stopped one is said beside it, too.
  const wanted=table&&(operation==="distribution"||comparisons.length)?JSON.stringify([table.table_id,operation,baseline,comparisons,paired,runs]):"";
  const saved=results[wanted]??null,waitingHere=beside[wanted]??"",error=failed.of===wanted?failed.text:"",stopped=(of:string,cause:unknown)=>setFailed({of,text:failure(cause)});
  const [width,setWidth]=useState(183),[height,setHeight]=useState(100),[font,setFont]=useState(7),[x,setX]=useState(""),[y,setY]=useState(""),[min,setMin]=useState(""),[max,setMax]=useState("");
  const [part,setPart]=useState<FigurePart>("figure"),[colors,setColors]=useState<Record<string,string>>({}),[legend,setLegend]=useState(true),[pointSize,setPointSize]=useState(18);
  const [groupOrder,setGroupOrder]=useState<string[]>([]),[seriesKey,setSeriesKey]=useState("");
  const groups=operation==="distribution"?(saved?.result.field_summary?.map(row=>row.field_id)||[]):table?.metadata.conditions||[];const ordered=[...groupOrder.filter(key=>groups.includes(key)),...groups.filter(key=>!groupOrder.includes(key))];const activeSeries=groups.includes(seriesKey)?seriesKey:groups[0]||"";
  const [yAxis,setYAxis]=useState<AxisState>(emptyAxis);
  const outputRef=useRef<HTMLDivElement>(null),scrollPositions=useRef<Record<string,number>>({});
  useLayoutEffect(()=>{const element=outputRef.current,positions=scrollPositions.current;if(!element)return;element.scrollTop=positions[mode]??0;return()=>{positions[mode]=element.scrollTop;};},[mode]);
  const displayPlot=()=>({...checkedPlot(width,height,font,x,y,min,max),...axisPlotOptions(emptyAxis(),{...yAxis,min,max},false),point_size:pointSize,group_order:ordered,style:{version:"1.0.0" as const,series_colors:colors,show_legend:legend}});
  const showcase=useShowcaseUi();
  const failure=(cause:unknown)=>cause instanceof ApiError?errorMessage(cause):cause instanceof Error?errorCodeMessage(cause.message):"処理を完了できませんでした。";
  // The runs a test counts: the pairs, or the units of the smallest compared group.
  const compared=[baseline,...comparisons].filter(Boolean),units=table?.design.units??{};
  const runNames=table?(table.design.paired?table.design.runs:[...new Set(compared.flatMap(group=>units[group]??[]))]):[];
  const runCount=paired?table?.design.runs.length??0:Math.min(...(compared.length?compared.map(group=>units[group]?.length??0):[0]));
  const comparable=!!table?.design.comparable;
  async function wait(id:string,step:Step,doing:string){
    const job=await followJob({request,wait:(ms=1000)=>new Promise(resolve=>setTimeout(resolve,ms))},workspace,id,step.telling(doing));
    if(!job)throw new Error("保存された処理が見つかりません。");if(job.state!=="succeeded")throw new Error(job.error||"処理が中止されました。");
    noteFigures(workspace,[job]);
  }
  async function upload(file:File){if(lock.current)return;const step=begin("table","CSV を読み込み中…");setFailed({of:"",text:""});try{const body=new FormData();body.append("file",file);body.append("mode","descriptive");const result=await request<NumericTable>(`/v1/workspaces/${workspace}/tables`,{method:"POST",body});setTable(result);
    // Groups the table names are compared at once, against the one named as a control, else in the order given.
    const groups=result.metadata.conditions,control=controlGroup(groups)??groups[0]??"";
    setOperation(result.design.comparable?"comparison":"distribution");setBaseline(control);setComparisons(groups.filter(group=>group!==control));setGroupOrder([control,...groups.filter(group=>group!==control)]);setPaired(result.design.paired);setRuns(null);setY(result.metadata.unit);}catch(cause){stopped(wanted,cause);}finally{step.end();}}
  async function calculate(){if(lock.current||waitingHere||!table||(operation==="comparison"&&!comparisons.length))return;const given=wanted,step=begin(given,"解析中…");setFailed({of:"",text:""});try{const distribution=operation==="distribution";const payload=distribution?{mode:"descriptive",selection:{source:"numerical",metric:"value"},group_by:"field",figure_policy:{version:"2.0.0",layout:"field-pages"},plot:{...displayPlot(),kind:"distribution"}}:{metric:"value",mode:"experimental-unit",baseline,comparisons:comparisons.map(group=>[group,baseline]),paired,runs:runs??"not_stated",comparison_family:"baseline",plot:{...displayPlot(),kind:paired?"paired":"distribution"}};const accepted=await post<{job_id:string}>(`/v1/tables/${table.table_id}/${distribution?"descriptive":"statistics"}`,payload);await wait(accepted.job_id,step,"解析中…");const result=await request<NumericResult>(`/v1/jobs/${accepted.job_id}/result`);if(result.table_id!==table.table_id)throw new Error("入力表と結果が一致しません。");setResults(all=>({...all,[given]:{job:accepted.job_id,figureJob:accepted.job_id,result}}));}catch(cause){stopped(given,cause);}finally{step.end();}}
  async function render(savePackage=false){if(lock.current||!saved||beside.figure)return;const given=wanted,step=begin("figure","図を更新中…",savePackage?"保存ファイル · ":"");setFailed({of:"",text:""});try{const display=displayPlot();const accepted=await post<{job_id:string}>(`/v1/jobs/${saved.job}/figure-render`,{request_id:crypto.randomUUID(),plot:{...display,y_min:display.y_min??null,y_max:display.y_max??null,kind:saved.result.spec.mode==="descriptive"?"distribution":paired?"paired":"distribution"}});await wait(accepted.job_id,step,"図を更新中…");const result=await request<NumericResult>(`/v1/jobs/${accepted.job_id}/figure-render`);setResults(all=>({...all,[given]:{...saved,figureJob:accepted.job_id,result}}));if(savePackage){step.next("figure","保存ファイルを作成中…");const packaged=await post<{job_id:string}>(`/v1/jobs/${accepted.job_id}/publication-package`,{analysis_job_id:saved.job,request_id:crypto.randomUUID()});await wait(packaged.job_id,step,"保存ファイルを作成中…");await download(`/v1/jobs/${packaged.job_id}/files/publication.zip`,"Cytellect-publication.zip");}}catch(cause){stopped(given,cause);}finally{step.end();}}
  // The table's own groups need no further step: the result follows the settings, once per choice.
  const done=useRef("");
  const recalculate=useEffectEvent(()=>{done.current=wanted;void calculate();});
  useEffect(()=>{if(!wanted||busy||waitingHere||saved||mode!=="statistics"||done.current===wanted)return;const timer=setTimeout(recalculate,300);return()=>clearTimeout(timer);},[wanted,busy,waitingHere,saved,mode]);
  const p=saved?.result.comparisons?.length===1?saved.result.comparisons[0]:null,shown=saved?.result.differences?.length===1?saved.result.differences[0]:null,unit=table?.metadata.unit?` ${table.metadata.unit}`:"";
  const signed=(value:number)=>`${value>0?"+":value<0?"−":""}${formatNumber(Math.abs(value))}`;
  return <section className={styles.root} hidden={hidden} data-ai={aiOpen||undefined} aria-label="数値表の統計解析"><div className={styles.settings}>
    {sideSwitch}
    <header><h2>{mode==="figure"?"グラフ":"数値表"}</h2><button onClick={onImages}>画像の測定値</button></header>
    {showcase.enabled?<button type="button" onClick={()=>showcase.requestUpload("csv")}>CSV を追加</button>:<label>CSV を追加<input type="file" accept=".csv,text/csv" disabled={!!busy} onChange={event=>{const file=event.target.files?.[0];if(file)void upload(file);event.target.value="";}}/></label>}
    {table&&<p>{table.row_count} 行 · {table.metadata.assay||"測定値"}{table.metadata.unit?` / ${table.metadata.unit}`:""}</p>}
    {mode==="statistics"?<><label>解析<select value={operation} onChange={event=>{setOperation(event.target.value as "distribution"|"comparison");}}><option value="distribution">分布</option><option value="comparison" disabled={!comparable}>群間比較</option></select></label>
      {table&&!comparable&&<p className={styles.figureHint}>群間比較には、condition、experimental_unit、sample の列が必要です。</p>}
      {operation==="comparison"&&<><label>対照群<select value={baseline} onChange={event=>{const next=event.target.value;setBaseline(next);setGroupOrder([next,...(table?.metadata.conditions??[]).filter(group=>group!==next)]);setComparisons((table?.metadata.conditions??[]).filter(group=>group!==next));}}>{table?.metadata.conditions.map(group=><option key={group}>{group}</option>)}</select></label>
      <fieldset><legend>比較する群</legend>{table?.metadata.conditions.filter(group=>group!==baseline).map(group=><label key={group} className={styles.check}><input type="checkbox" checked={comparisons.includes(group)} onChange={event=>{setComparisons(previous=>event.target.checked?[...previous,group]:previous.filter(value=>value!==group));}}/>{group}</label>)}</fieldset>
      <label>対応<select value={paired?"paired":"independent"} onChange={event=>{setPaired(event.target.value==="paired");}}><option value="independent">対応なし</option><option value="paired" disabled={!table?.design.paired}>対応あり</option></select></label>
      {table&&comparable&&runCount<2&&!!comparisons.length&&<p role="status" className={styles.figureHint}>実験回が {runCount} 回のため、p 値なし</p>}
      {table&&comparable&&(runCount>=2||!comparisons.length)&&<RunChoice name={runsName(runNames)} value={runs} disabled={!!busy} onChange={setRuns}
        dates={table.design.undated_rows===table.row_count?"記録なし":`${runDatesText([{label:"",dates:table.design.dates}]).trim()}${table.design.undated_rows?"（日付のない行あり）":""}`}
        outcome={runs!=="separate"?"「別々に用意した」で p 値を計算":`p 値：あり（n = ${runCount} 回）`}/>}</>}
      <button className={styles.primary} disabled={!table||(operation==="comparison"&&!comparisons.length)} aria-disabled={!!busy||!!waitingHere||undefined} onClick={()=>void calculate()}>{busy||"計算"}</button>
    </>:<><nav className={styles.figureParts} aria-label="図の設定対象">{([["figure","図"],["x","横軸"],["y","縦軸"],["series","系列"]] as const).map(([key,label])=><button key={key} aria-pressed={part===key} onClick={()=>setPart(key)}>{label}</button>)}</nav>
      {part==="x"&&<label>横軸ラベル<input value={x} onChange={event=>setX(event.target.value)}/></label>}
      {part==="y"&&<><label>縦軸ラベル<input value={y} onChange={event=>setY(event.target.value)}/></label><AxisControls axis="y" value={{...yAxis,min,max}} onChange={value=>{setYAxis(value);setMin(value.min);setMax(value.max);}}/></>}
      {part==="figure"&&<><label>幅<select value={String(width)} onChange={event=>setWidth(Number(event.target.value))}><option value="89">1段 · 89 mm</option><option value="183">2段 · 183 mm</option></select></label><label>高さ / mm<input type="number" min={25.4} max={170} value={height} onChange={event=>setHeight(Number(event.target.value))}/></label><label>文字 / pt<input type="number" value={font} onChange={event=>setFont(Number(event.target.value))}/></label><label className={styles.check}><input type="checkbox" checked={legend} onChange={event=>setLegend(event.target.checked)}/>凡例を表示</label></>}
      {part==="series"&&<><label>系列<select value={activeSeries} onChange={event=>setSeriesKey(event.target.value)}>{ordered.map(group=><option key={group}>{group}</option>)}</select></label><label>色<input type="color" value={colors[activeSeries]||"#0072b2"} onChange={event=>setColors(previous=>({...previous,[activeSeries]:event.target.value}))}/></label><label>点の大きさ<input type="number" min={1} max={400} value={pointSize} onChange={event=>setPointSize(Number(event.target.value))}/></label><div className={styles.row}>{[-1,1].map(direction=><button key={direction} onClick={()=>{const next=[...ordered],index=next.indexOf(activeSeries);if(index<0||index+direction<0||index+direction>=next.length)return;[next[index],next[index+direction]]=[next[index+direction],next[index]];setGroupOrder(next);}}>{direction<0?"前へ":"後へ"}</button>)}</div></>}
      <button disabled={!!busy||!!beside.figure||!saved} onClick={()=>void render()}>{busy||"図を更新"}</button></>}
    {!aiOpen&&error&&<ErrorText text={error}/>}{saved&&<div className={styles.downloads}><button aria-disabled={!!busy||!!beside.figure||undefined} onClick={()=>void render(true)}>保存</button></div>}
  </div><div className={styles.output} ref={outputRef}>{aiOpen&&error&&<ErrorText text={error}/>}{mode==="statistics"&&operation==="comparison"&&shown&&<section className={styles.summary} aria-label="結果のまとめ">
      <h3 className={styles.headline}>{shown.group_b} {formatNumber(shown.mean_b)} → {shown.group_a} {formatNumber(shown.mean_a)}{unit}</h3>
      <ul className={styles.points}><li>平均の差（{shown.group_a} − {shown.group_b}）：{signed(shown.difference)}{unit}</li></ul>
      {p&&<p className={styles.basis}>{saved?.result.spec.paired?"対応のある t 検定":"Welch の t 検定"} · {formatP(p.p_value as number)} · 95% 信頼区間 {signed(p.ci_low as number)}〜{signed(p.ci_high as number)}</p>}
      {shown.runs.length>0&&<table><thead><tr><th>実験回</th><th>{shown.group_b}</th><th>{shown.group_a}</th><th>差</th></tr></thead><tbody>{shown.runs.map(run=><tr key={run.pair}><th>{run.pair}</th><td>{formatNumber(run.value_b)}</td><td>{formatNumber(run.value_a)}</td><td>{signed(run.difference)}</td></tr>)}</tbody></table>}
    </section>}{mode==="statistics"&&operation==="distribution"&&saved?.result.field_summary&&<div className={styles.tableScroll}><table><thead><tr><th>視野</th><th>観測数</th><th>中央値</th><th>第1四分位</th><th>第3四分位</th></tr></thead><tbody>{saved.result.field_summary.map(row=><tr key={row.field_id}><th>{row.field_id}</th><td>{row.selected_rows}</td><td>{formatValue(row.median)}</td><td>{formatValue(row.q1)}</td><td>{formatValue(row.q3)}</td></tr>)}</tbody></table></div>}{mode==="statistics"&&!!saved?.result.differences&&saved.result.differences.length>1&&<div className={styles.tableScroll}><table><thead><tr><th>群</th><th>平均の差</th></tr></thead><tbody>{saved.result.differences.map(row=><tr key={`${row.group_a}:${row.group_b}`}><th>{row.group_a} − {row.group_b}</th><td>{signed(row.difference)}{unit}</td></tr>)}</tbody></table></div>}{mode==="statistics"&&(saved?.result.comparisons?.length??0)>1&&<div className={styles.tableScroll}><table><thead><tr><th>比較</th><th>推定値</th><th>p 値</th><th>補正 p 値</th></tr></thead><tbody>{saved!.result.comparisons!.map((row,index)=><tr key={index}><th>{String(row.group_a)} / {String(row.group_b)}</th><td>{formatValue(row.estimate??row.effect)}</td><td>{formatValue(row.p_value)}</td><td>{formatValue(row.p_holm??row.p_adjusted)}</td></tr>)}</tbody></table></div>}{saved?numericFigureFiles(saved.result.figure).filter(name=>name.endsWith(".svg")).map(name=>mode==="figure"?<EditableFigure key={`${saved.figureJob}:${name}`} path={`/v1/jobs/${saved.figureJob}/files/${encodeURIComponent(name)}`} onSelect={setPart}/>:<CsvFigure key={`${saved.figureJob}:${name}`} path={`/v1/jobs/${saved.figureJob}/files/${encodeURIComponent(name)}`}/>):table?<p className={styles.current} role="status">{busy||waitingHere||(mode==="figure"&&!error?"図の編集には、統計での計算結果が必要です。":"")}</p>:<div className={styles.empty}><h3>数値表の読み込み</h3><p>UTF-8 の CSV：field_id、value</p><p>群間比較：condition、experimental_unit、sample も。対応のある比較には pair。</p></div>}{beside.figure&&<p className={styles.current} role="status">{beside.figure}</p>}</div></section>;
}
function CsvFigure({path}:{path:string}){const {url,lost,asking,again}=usePrivateFile(path);return url?<img className={styles.figure} src={url} alt="数値表から作成したグラフ"/>:<OnItsWay text="図を読み込み中…" lost={lost?FIGURE_FAILED:""} asking={asking} onAgain={again}/>;}
