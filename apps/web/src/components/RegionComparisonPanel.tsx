"use client";
import {comparisonMethodLabel,commonResultPath,commonWarnings,type ComparisonMethod,type CommonPlotKind} from "@/lib/common-statistics";
import {useEffect,useRef,useState} from "react";
import FigureControls from "./FigureControls";
import {defaultFigureEdits,figureOrder,validFigureEdits} from "@/lib/figure-controls";
import {useQuery} from "@tanstack/react-query";
import {download,errorCodeMessage,errorMessage,post,request} from "@/lib/api";
import {formatValue,type Job} from "@/lib/types";
import {type RegionComparisonRequest,type RegionField,type RegionMetadata,type RegionRevision} from "@/lib/region-types";
import {comparisonLabel,comparisonWarnings,probabilityLabel,regionComparisonJobs,selectedRegionComparisonJob,type RegionComparisonResult} from "@/lib/region-comparison-view";
import {usePrivateImage} from "@/lib/usePrivateImage";
import type {DescriptiveOption} from "./DescriptivePanel";
import styles from "./workspace.module.css";
import {plannedSelection,selectionChangedFromPlan} from "@/lib/planned-selection";
import type {RunPreparation} from "@/lib/workspace/experiment-design";
import {comparisonRequest,type ComparisonMetric} from "@/lib/workspace/comparison-adapter";
import {LegacyAcquisition,LegacyRunChoice} from "./LegacyRunChoice";
import RegionAssociationPanel from "./RegionAssociationPanel";
import RegionComparisonHierarchy from "./RegionComparisonHierarchy";
import type {RegionFieldTraceTarget} from "@/lib/region-trace";
import type {ComparisonDraft} from "@/lib/draft-navigation";
import {isAreaOnly} from "@/lib/region-measurement";
import {comparisonReadiness,type ComparisonReadinessIssue} from "@/lib/region-comparison-readiness";

type Props={onDraftChange?:(draft:ComparisonDraft)=>void;runMetadata?:(work:()=>Promise<void>)=>void;revision?:RegionRevision;fields:RegionField[];options:DescriptiveOption[];jobs:Job[];blocked:boolean;dirty:boolean;traceBlocked?:boolean;fieldLabels?:Record<string,string>;run:(work:()=>Promise<void>)=>void;onReview:()=>void;onInspectField:(fieldId:string,revisionId:string)=>void;onInspectSourceField?:(target:RegionFieldTraceTarget)=>void;revisionLabels:Record<string,string>};
const fileLabels:Record<string,string>={"figure.svg":"SVG","figure.pdf":"PDF","figure.png":"PNG","plot-data.csv":"図の元データ","observations.csv":"観測・採否","source-fields.csv":"実験情報","field-summary.csv":"視野集計","sample-summary.csv":"試料集計","experimental-units.csv":"実験単位集計","unit-ledger.csv":"実験単位の採否","pair-ledger.csv":"対応ペア","comparisons.csv":"比較結果","missingness.csv":"欠測","excluded-failed-fields.csv":"失敗視野の除外","figure-caption.md":"図の説明","figure-data.json":"条件と出典","methods.md":"Methods","omnibus.csv":"全体検定","counts.csv":"対象数"};
const metadataLabels=[['condition','条件'],['sample','試料'],['experimental_unit','独立実験単位'],['acquisition_date','撮影日／バッチ'],['pair','対応ペア'],['repeat_length','リピート長']] as const;
const asText=(value:unknown)=>value===null||value===undefined?"—":String(value);
function Records({rows,columns}:{rows:Record<string,unknown>[];columns:[string,string][]}){return <div className={styles.tableWrap}><table><thead><tr>{columns.map(([key,label])=><th key={key}>{label}</th>)}</tr></thead><tbody>{rows.map((row,i)=><tr key={i}>{columns.map(([key])=><td key={key}>{formatValue(row[key])}</td>)}</tr>)}</tbody></table></div>;}

export default function RegionComparisonPanel({revision,fields,options,jobs,blocked,dirty,traceBlocked=false,fieldLabels={},run,onReview,onInspectField,onInspectSourceField,revisionLabels,onDraftChange,runMetadata=run}:Props){
 const panel=useRef<HTMLElement>(null);
 const [view,setView]=useState<"comparison"|"association">("comparison");const [associationMounted,setAssociationMounted]=useState(false);const [associationDirty,setAssociationDirty]=useState(false);
 const [metadata,setMetadata]=useState<Record<string,RegionMetadata>>(()=>Object.fromEntries(fields.map(field=>[field.id,{...field.metadata}])));
 const [metadataDirty,setMetadataDirty]=useState(false);
 const [choice,setChoice]=useState("");const option=plannedSelection(options,choice,revision?.config.plan_resolution);
 const [design,setDesign]=useState<""|"independent"|"paired">("");const [unitDefinition,setUnitDefinition]=useState("");const [pairingBasis,setPairingBasis]=useState("");const [runs,setRuns]=useState<RunPreparation|null>(null);
 const [conditions,setConditions]=useState<string[]>([]);const [familyKind,setFamilyKind]=useState<"control"|"planned">("control");const [control,setControl]=useState("");const [planned,setPlanned]=useState<string[]>([]);
 const [language,setLanguage]=useState<"en"|"ja">("en");const [preset,setPreset]=useState<"nature-single"|"nature-double"|"custom">("nature-double");
 const [figure,setFigure]=useState(defaultFigureEdits);
 const [method,setMethod]=useState<Exclude<ComparisonMethod,"legacy">>("parametric");const [plotKind,setPlotKind]=useState<CommonPlotKind|"">("");const [bins,setBins]=useState(10);
 const [selectedJob,setSelectedJob]=useState("");const [submitting,setSubmitting]=useState(false);
 const formFingerprint=JSON.stringify([choice,design,unitDefinition,pairingBasis,runs,conditions,familyKind,control,planned,language,preset,figure,method,plotKind,bins]);
 const [savedForm,setSavedForm]=useState(formFingerprint);const formDirty=formFingerprint!==savedForm;
 useEffect(()=>{onDraftChange?.({metadata:metadataDirty,form:formDirty||associationDirty});},[metadataDirty,formDirty,associationDirty,onDraftChange]);
 const available=regionComparisonJobs(jobs);const job=selectedRegionComparisonJob(jobs,selectedJob,revision?.id);
 const result=useQuery({queryKey:["region-comparison",job?.id],queryFn:()=>request<RegionComparisonResult>(commonResultPath(job!)),enabled:job?.state==="succeeded"});
 const data=!submitting&&job?.state==="succeeded"&&result.data?.revision_id===job.revision_id?result.data:undefined;
 const image=usePrivateImage(data&&job?`/v1/jobs/${job.id}/files/figure.png`:null);
 const knownConditions=[...new Set(fields.map(field=>field.metadata.condition).filter((value):value is string=>!!value))];
 const pairChoices=conditions.flatMap((a,i)=>conditions.slice(i+1).map(b=>[a,b] as [string,string]));
 const contrasts=familyKind==="control"?conditions.filter(value=>value!==control).map(value=>[control,value]):pairChoices.filter(pair=>planned.includes(JSON.stringify(pair)));
 const scopeMatches=conditions.length>=2&&contrasts.length>0&&new Set(contrasts.flat()).size===conditions.length&&contrasts.flat().every(value=>conditions.includes(value));
 const missingMetadata=fields.some(field=>!field.metadata.condition||(conditions.includes(field.metadata.condition)&&(!field.metadata.sample||!field.metadata.experimental_unit||(design==="paired"&&!field.metadata.pair))));
 const disabled=(plotKind==="histogram"&&(!Number.isInteger(bins)||bins<3||bins>50))||!validFigureEdits(figure,preset)||blocked||dirty||metadataDirty||submitting||!revision?.reviewed||!option||!design||!scopeMatches||missingMetadata;
 const readiness=comparisonReadiness({blocked,submitting,dirty,metadataDirty,hasRevision:!!revision,reviewed:!!revision?.reviewed,hasMetric:!!option,design,conditions,familyKind,control,contrasts,fields,fieldLabels});
 function visitIssue(issue:ComparisonReadinessIssue){
  if(issue.target==="review"){onReview();return;}
  const element=issue.fieldId?[...panel.current!.querySelectorAll<HTMLInputElement>("[data-comparison-field]")].find(input=>input.dataset.comparisonField===issue.fieldId&&input.dataset.metadataKey===issue.metadataKey):panel.current?.querySelector<HTMLElement>(`[data-comparison-control="${issue.target}"]`);
  if(!element)return;
  for(let parent=element.parentElement;parent;parent=parent.parentElement)if(parent instanceof HTMLDetailsElement)parent.open=true;
  const focus=element.matches("input,select,button")?element:element.querySelector<HTMLElement>("input,select,button,summary")||element;
  focus.focus({preventScroll:true});focus.scrollIntoView({block:"center",inline:"nearest"});
 }
 const readinessItem=(issue:ComparisonReadinessIssue)=><li key={issue.id} style={{overflowWrap:"anywhere"}}>{issue.message}{issue.action&&<button type="button" className={styles.linkButton} onClick={()=>visitIssue(issue)}>{issue.action}</button>}</li>;
 const metadataUpdate=(fid:string,key:keyof RegionMetadata,value:string)=>{setMetadata(current=>({...current,[fid]:{...current[fid],[key]:key==="repeat_length"?(value===""?null:Number(value)):value||null}}));setMetadataDirty(true);};
 async function submit(){
  if(disabled||!revision||!option||option.selection.source!=="region"||!design)return;
  const selection={...option.selection,metric:option.selection.metric as RegionComparisonRequest["selection"]["metric"]};
  // Without a test the difference is described instead, as treatment − control: only a named control gives it a direction.
  const described=runs!=="separate"&&familyKind==="control"&&contrasts.length===1;
  const family=described?contrasts.map(([first,second])=>[second,first]):contrasts;
  const spec=comparisonRequest({metric:selection.metric as ComparisonMetric,channel:selection.channel_id,regionSet:selection.region_set_id,design,method,unitDefinition:unitDefinition.trim()||"実験単位",pairingBasis:pairingBasis.trim()||"実験情報の対応ペア",
   contrasts:family,independence:runs==="separate",acquisition:true,sampling:true,missingness:true,runs:runs??"not_stated",kind:plotKind||(design==="paired"?"paired":"distribution"),width:183,height:76,yLabel:"",estimates:described});
  const payload={...spec,conditions,comparison_family:{family_id:"primary",kind:familyKind,control:familyKind==="control"?control:null,contrasts:family},plot:{...figure,kind:plotKind||(design==="paired"?"paired":"distribution"),preset,language,histogram_bins:bins,group_order:figureOrder(figure.group_order,conditions)}};
  setSubmitting(true);try{const created=await post<{job_id:string}>(`/v1/revisions/${revision.id}/common-statistics`,payload);setSelectedJob(created.job_id);setSavedForm(formFingerprint);}finally{setSubmitting(false);}
 }
 return <section ref={panel} className={styles.regionComparison} aria-label="統計解析">
  <div className={styles.card}><h2>実験情報</h2><p>処置を独立に割り付けた単位を記録します。同じ単位から得た視野には同じIDを使います。領域数・視野数は独立反復数として扱いません。</p>
   <details open={missingMetadata||metadataDirty}><summary>視野と実験単位の対応</summary><p className={styles.small}>比較する視野の条件・試料・独立実験単位を入力します。対応する試料には同じペア名を使います。不明な項目は空欄にします。</p><p className={styles.small}>同じ試料の視野には同じ試料名を使います。試料ごとの視野平均を、独立実験単位内で等しい重みで平均します。<a href="https://github.com/genellect/cytellect/blob/main/docs/usability-practice.ja.md" target="_blank" rel="noreferrer">集計の練習例 ↗</a></p>
    <div className={`${styles.tableWrap} ${styles.metadataTable}`}><table><thead><tr><th>視野</th>{metadataLabels.map(([key,label])=><th key={key}>{label}</th>)}</tr></thead><tbody>{fields.map(field=><tr key={field.id}><th>{fieldLabels[field.id]||"保存済みの視野"}</th>{metadataLabels.map(([key,label])=><td key={key}><input data-comparison-field={field.id} data-metadata-key={key} aria-label={`${fieldLabels[field.id]||"保存済みの視野"} の${label}`} value={metadata[field.id]?.[key]??""} type={key==="repeat_length"?"number":"text"} min={key==="repeat_length"?0:undefined} step={key==="repeat_length"?"any":undefined} maxLength={80} disabled={blocked} onChange={event=>metadataUpdate(field.id,key,event.target.value)}/></td>)}</tr>)}</tbody></table></div>
    <button data-comparison-control="metadata-save" className={styles.secondary} disabled={blocked||dirty||!metadataDirty||revision?.state!=="succeeded"} onClick={()=>runMetadata(async()=>{await post(`/v1/revisions/${revision!.id}/region-metadata`,{version:"1.0.0",fields:Object.fromEntries(Object.entries(metadata).map(([fid,values])=>[fid,Object.fromEntries(Object.entries(values).map(([key,value])=>[key,typeof value==="string"?value.trim()||null:value]))]))});})}>実験情報を新しい解析版に保存</button><p className={styles.small}>画像と修正領域を保持し、新しい解析版で再測定します。元の情報も旧版に残ります。</p>
   </details>
    {!revision?.reviewed&&<div className={styles.notice}>{isAreaOnly(revision?.config.measurement)?"保存後は領域・面積と採否を確認してください。":"保存後は領域・背景と採否を確認してください。"}<button className={styles.secondary} onClick={onReview}>画像と品質確認へ</button></div>}
  </div>
  <div className={styles.actionRow} role="group" aria-label="統計解析の種類"><button className={styles.secondary} aria-pressed={view==="comparison"} onClick={()=>setView("comparison")}>群間比較</button><button className={styles.secondary} aria-pressed={view==="association"} onClick={()=>{setAssociationMounted(true);setView("association");}}>相関解析</button></div>
  <div hidden={view!=="comparison"}><div className={styles.statistics}><div className={`${styles.statsControls} ${styles.comparisonControls}`}><h2>統計解析</h2>
   <label>比較する測定値<select data-comparison-control="metric" aria-label="比較する測定値" value={option?.id||""} onChange={event=>setChoice(event.target.value)}><option value="" disabled>選択してください</option>{options.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
   {revision?.config.plan_resolution&&!option&&<p className={styles.notice}>採用計画の指標・チャンネルは、この解析版では利用できません。</p>}{selectionChangedFromPlan(option,revision?.config.plan_resolution)&&<p className={styles.notice}>採用計画から指標またはチャンネルを変更しています。この選択を比較条件として保存します。</p>}
   <label>実験デザイン<select data-comparison-control="design" aria-label="実験デザイン" value={design} onChange={event=>{setDesign(event.target.value as typeof design);setPlotKind("");}}><option value="">選択してください</option><option value="independent">独立した実験単位の比較</option><option value="paired">同じ実験単位・対応する試料の比較</option></select></label>
   <label>独立実験単位の定義（任意）<input aria-label="独立実験単位の定義" value={unitDefinition} maxLength={200} placeholder="例：別々に培養した培養皿" onChange={event=>setUnitDefinition(event.target.value)}/></label>
   {design==="paired"&&<label>対応の根拠（任意）<input aria-label="対応の根拠" value={pairingBasis} maxLength={200} placeholder="どの試料同士が対応するか" onChange={event=>setPairingBasis(event.target.value)}/></label>}
   <LegacyRunChoice units={fields.filter(field=>conditions.includes(field.metadata.condition??"")).map(field=>({name:field.metadata.experimental_unit,date:field.metadata.acquisition_date}))} value={runs} onChange={setRuns} outcome="「別々に用意した」で p 値を計算"/>
   <fieldset data-comparison-control="conditions" tabIndex={-1} className={styles.comparisonGroup}><legend>比較に含める条件</legend>{knownConditions.map(condition=><label className={styles.checkbox} key={condition}><input type="checkbox" checked={conditions.includes(condition)} onChange={event=>{setConditions(current=>event.target.checked?[...current,condition]:current.filter(value=>value!==condition));setPlanned([]);}}/>{condition}</label>)}{knownConditions.length<2&&<p className={styles.small}>比較には2条件以上が必要です。条件は実験情報で入力します。</p>}</fieldset>
   <label>比較する組み合わせ<select aria-label="比較する組み合わせ" value={familyKind} onChange={event=>{setFamilyKind(event.target.value as typeof familyKind);}}><option value="control">対照群と各条件</option><option value="planned">事前に決めた組み合わせ</option></select></label>
   {familyKind==="control"?<label>対照群<select data-comparison-control="control" aria-label="対照群" value={control} onChange={event=>{setControl(event.target.value);}}><option value="">選択してください</option>{control&&!conditions.includes(control)&&<option value={control} disabled>{control}（対象外）</option>}{conditions.map(condition=><option key={condition}>{condition}</option>)}</select></label>:<fieldset data-comparison-control="contrasts" tabIndex={-1} className={styles.comparisonGroup}><legend>実施する比較</legend>{pairChoices.map(pair=>{const key=JSON.stringify(pair);return <label className={styles.checkbox} key={key}><input type="checkbox" checked={planned.includes(key)} onChange={event=>{setPlanned(current=>event.target.checked?[...current,key]:current.filter(value=>value!==key));}}/>{pair[0]} と {pair[1]}</label>;})}</fieldset>}
   <p className={styles.small}>指定した全比較を1つの集合としてHolm補正します。差は比較A − 比較Bです。</p>
   <p className={styles.small}>値のない未除外の実験単位や不完全な対応ペアがあると、比較を停止します。</p>
   <p className={styles.small}>検定には独立実験単位の要約値を使います。視野の中央値を試料内で平均し、さらに独立実験単位内で平均します。図は独立実験単位の集計値を表示します。</p><details className={styles.metadataHelp}><summary>検定方法と図の設定</summary><label>検定方式<select aria-label="検定方式" value={method} onChange={event=>{setMethod(event.target.value as typeof method);setPlotKind("");}}><option value="parametric">平均の比較：t検定・Welch ANOVA</option><option value="rank">順位の比較：Mann–Whitney・Wilcoxon・Kruskal–Wallis</option></select></label>
    <p>{comparisonMethodLabel(method,design,conditions.length)}。{method==="rank"?(design==="paired"?"対応差の対称性を仮定します。ゼロ差は順位検定から除き、その数を結果に記録します。":"順位に基づいて分布を比較します。分布の形が異なる場合、中央値の差の検定にはなりません。"):"t検定は両側検定です。95%信頼区間は多重比較補正前の区間です。"}</p>
    {conditions.length>=3&&design==="independent"&&<p className={styles.small}>全体検定と、指定した群間比較の両方を実行します。群間比較の実施は全体検定のp値によりません。</p>}
    {<><label>図の種類<select aria-label="比較図の種類" value={plotKind||(design==="paired"?"paired":"distribution")} onChange={event=>setPlotKind(event.target.value as CommonPlotKind)}><option value="distribution">実験単位の点</option>{design==="paired"&&<option value="paired">対応ペア</option>}<option value="histogram">ヒストグラム</option><option value="box">箱ひげ図</option><option value="violin">バイオリン図</option></select></label>{plotKind==="histogram"&&<label>ビン数<input aria-label="比較図のビン数" type="number" min={3} max={50} step={1} value={bins} onChange={event=>setBins(Number(event.target.value))}/></label>}<p className={styles.small}>図は独立実験単位の集計値を表示します。分布の形は反復数に依存します。</p></>}
    <div className={styles.formGrid}><label>図の言語<select aria-label="比較図の言語" value={language} onChange={event=>setLanguage(event.target.value as typeof language)}><option value="en">English</option><option value="ja">日本語</option></select></label><label>図の幅<select aria-label="比較図の幅" value={preset} onChange={event=>setPreset(event.target.value as typeof preset)}><option value="nature-single">89 mm</option><option value="nature-double">183 mm</option><option value="custom">カスタム</option></select></label></div>
    <FigureControls prefix="比較図" preset={preset} value={figure} onChange={setFigure} groups={conditions.map(id=>({id,label:id}))}/>
    {design==="paired"&&(!plotKind||plotKind==="paired")&&<p>対応ありでは、同じペア名を線で結びます。</p>}
   </details>
   <section aria-label="比較の前に必要な入力" className={styles.small} hidden={!readiness.length}><h3>比較の前に必要な入力</h3><ul>{readiness.slice(0,3).map(readinessItem)}</ul>{readiness.length>3&&<details><summary>ほか {readiness.length-3} 件</summary><ul>{readiness.slice(3).map(readinessItem)}</ul></details>}</section>
   <button className={styles.primary} disabled={disabled} onClick={()=>run(submit)}>比較と図を作成</button>
  </div><div className={styles.statsResults}>
   {submitting?<div className={styles.card} role="status">比較を受付中…</div>:job&&job.state!=="succeeded"?<div className={styles.card} role={job.state==="failed"?"alert":"status"}><h3>{job.state==="failed"?"比較できませんでした":job.state==="cancelled"?"比較を中止しました":"比較と図を作成中…"}</h3>{job.error&&<p>{errorCodeMessage(job.error)}</p>}<p>以前の結果は履歴に残ります。</p></div>:selectedJob&&!job?<p role="status">処理状態を確認中…</p>:result.error?<div role="alert" className={styles.error}>{errorMessage(result.error)}</div>:job?.state==="succeeded"&&result.isPending?<p role="status">読み込み中…</p>:!data?<div className={styles.card}><h3>統計結果：未作成</h3><p>比較には実験デザインの確定が必要です。測定値は「図の出力」で確認できます。</p></div>:<>
    <div className={styles.card} aria-label="保存済みの群間比較"><div className={styles.sectionHeader}><h3>群間比較</h3><span>{data.revision_id===revision?.id?"採用中の解析版":"旧版の結果"}</span></div><p aria-label="保存済みの比較指標"><b>{comparisonLabel(data)}</b></p><p>{revisionLabels[data.revision_id]||"保存済みの解析版"} · 単位 {data.unit} · {data.spec.design.kind==="paired"?"対応あり":"独立群"}</p><p className={styles.small}>保存済みの解析条件による結果です。設定の変更は「比較と図を作成」で反映します。</p>{image&&<img src={image} alt="実験単位の集計値と群間比較の図" style={{maxWidth:"100%",height:"auto"}}/>}
     <div className={styles.actionRow}>{(Array.isArray(data.figure.source_files)?data.figure.source_files:[]).filter((name):name is string=>typeof name==="string"&&!!fileLabels[name]).map(name=><button className={styles.secondary} key={name} onClick={()=>run(()=>download(`/v1/jobs/${job!.id}/files/${name}`,name))}>{fileLabels[name]} ↓</button>)}</div>
    </div>
    {!data.comparisons.length&&<div className={styles.card} aria-label="群の値"><h3>群の平均</h3><LegacyAcquisition parts={[data.acquisition]} spec={data.spec} fields={fields}/><Records rows={data.means} columns={[["condition","条件"],["mean","平均"]]}/>
     {"estimates" in data&&!!data.estimates?.runs.length&&<Records rows={data.estimates.runs.map(run=>({...run}))} columns={[["pair","ペア"],["control",data.estimates.control],["treatment",data.estimates.treatment],["difference",`差（${data.estimates.treatment} − ${data.estimates.control}）`]]}/>}</div>}
    {!!data.comparisons.length&&<LegacyAcquisition parts={[data.acquisition]} spec={data.spec} fields={fields}/>}
    <div className={styles.card}>{!!data.comparisons.length&&<><h3>{"method_settings" in data&&data.spec.test!=="welch-t"&&data.spec.test!=="paired-t"?"順位検定・効果量":"群間差・95%信頼区間"}</h3>{"omnibus" in data&&data.omnibus&&<div aria-label="全体検定の結果"><p>{String(data.omnibus.method)} · 統計量 {formatValue(data.omnibus.statistic)} · p {probabilityLabel(data.omnibus.p_value)}</p></div>}<div className={styles.tableWrap}><table><thead><tr><th>比較A</th><th>比較B</th><th>平均差（A − B）</th><th>順位効果量</th><th>95%信頼区間</th><th>p（未補正）</th><th>p（Holm）</th></tr></thead><tbody>{data.comparisons.map((row,i)=><tr key={i}><td>{asText(row.group_a)}</td><td>{asText(row.group_b)}</td><td>{formatValue(row.estimate)}</td><td>{formatValue(row.effect)}{typeof row.effect_name==="string"&&<small> · {row.effect_name==="probability of superiority A over B (ties half)"?"AがBを上回る確率（同値は1/2）":row.effect_name==="matched rank-biserial correlation A minus B"?"対応順位双列相関（A − B）":row.effect_name}</small>}</td><td>{formatValue(row.ci_low)} ～ {formatValue(row.ci_high)}</td><td>{probabilityLabel(row.p_value)}</td><td>{probabilityLabel(row.p_holm)}</td></tr>)}</tbody></table></div><p className={styles.small}>Holm補正は指定した {data.spec.comparison_family.contrasts.length} 比較に適用。平均差の信頼区間は個別の95%区間です。順位検定では平均差とその信頼区間を算出しません。</p></>}
     <Records rows={data.counts} columns={[["condition","条件"],["observations","領域"],["selected_fields","視野"],["samples","試料"],["experimental_units","独立実験単位"],["complete_pairs","完全なペア"]]}/>
     {!!data.warnings.length&&<ul className={styles.comparisonWarnings}>{data.warnings.map(warning=><li key={warning}>{comparisonWarnings[warning]||commonWarnings[warning]||warning}</li>)}</ul>}
    </div>
    <RegionComparisonHierarchy key={JSON.stringify([job!.id,data.revision_id,data.source_fingerprint])} result={data} fieldLabels={fieldLabels} revisionLabel={revisionLabels[data.revision_id]||"保存済みの解析版"} disabled={blocked||dirty||metadataDirty||submitting||traceBlocked} onInspectSourceField={onInspectSourceField}/>
    <div className={styles.card}><h3>採用・除外と元画像</h3><p>入力 {formatValue(data.selection.input_rows)} · 採用 {formatValue(data.selection.selected)} · 明示除外 {formatValue(data.selection.excluded??0)} · 欠測 {formatValue(data.selection.missing??0)} · 比較対象外 {formatValue(data.selection.out_of_scope??0)}</p><p className={styles.small}>失敗を確認して除外した視野 {data.excluded_failed_fields.length} 件の観測数は不明です。</p>
     <div className={styles.tableWrap}><table><thead><tr><th>視野</th><th>条件</th><th>試料</th><th>実験単位</th><th>状態</th><th>元画像</th></tr></thead><tbody>{data.source_field_ledger.map((row,i)=><tr key={i}><td>{fieldLabels[String(row.field_id)]||"保存済みの視野"}</td><td>{asText(row.condition)}</td><td>{asText(row.sample)}</td><td>{asText(row.experimental_unit)}</td><td>{row.explicitly_excluded?`除外：${asText(row.exclusion_reason)}`:row.in_scope?"比較対象":"対象外"}</td><td><button className={styles.linkButton} disabled={blocked||dirty||metadataDirty||traceBlocked} onClick={()=>onInspectField(String(row.field_id),data.revision_id)}>この解析版の画像を確認</button></td></tr>)}</tbody></table></div>
     <details className={styles.measurementDetails}><summary>保存済みの設計と出典</summary><p>実験単位：{data.spec.design.unit_definition}{data.spec.design.pairing_basis&&<> / 対応：{data.spec.design.pairing_basis}</>}</p><p>解析版: <code>{data.revision_id}</code></p><p>出典ハッシュ: <code>{data.source_fingerprint}</code></p><p>比較集合: <code>{data.spec.comparison_family.family_id}</code></p></details>
    </div>
   </>}
   {!!available.length&&<details className={styles.card}><summary>比較の履歴</summary>{available.map(item=><button className={styles.linkButton} key={item.id} onClick={()=>setSelectedJob(item.id)}>{new Date(item.created*1000).toLocaleString("ja-JP")} · {revisionLabels[item.revision_id]||"解析版"} · {item.state==="succeeded"?"作成済み":item.state==="failed"?"失敗":item.state==="cancelled"?"中止":item.state==="running"?"実行中":"待機中"}</button>)}</details>}
  </div></div></div>
  {associationMounted&&<div hidden={view!=="association"}><RegionAssociationPanel revision={revision} fields={fields} options={options} jobs={jobs} blocked={blocked} dirty={dirty} metadataDirty={metadataDirty} run={run} onDraftChange={setAssociationDirty}/></div>}
 </section>;
}
