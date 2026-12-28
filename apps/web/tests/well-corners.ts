/** Images for the browser tests with a real API, worker and Fiji: corners of the registered public wells BBBC013 A01, A06 and
 * A12 (CC BY 3.0; DRAQ nuclei and FKHR-EGFP), 320 px each. Two corners of a well are not two experiments: the tests compare
 * them to see what the screens do, never for biology. */
import {expect,type Page} from "@playwright/test";
import {execFileSync} from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const wells=path.resolve(__dirname,"../../../fixtures/public/bbbc013");
export type Corner=`${"A01"|"A06"|"A12"}${"left"|"right"}`;
export const CORNERS:Corner[]=["A01left","A01right","A06left","A06right","A12left","A12right"];
export const CORNER_PX=320;

/** Writes `<corner>-dapi.tif`, `-gfp.tif` and `-ncl.tif` of every corner. No registered image that may be kept here has the NCL
 * stain, so `-ncl.tif` is 合成の数値: bright squares at equal distances, of another brightness in each corner, and lower where
 * `drawBackground` draws. It is for what the screens do with regions inside nuclei. */
export function wellCorners(python:string,folder:string){
 fs.mkdirSync(folder,{recursive:true});
 execFileSync(python,["-B","-c",["import sys,numpy as np,tifffile","from pathlib import Path","source,out=map(Path,sys.argv[1:])",
  "rows,columns=np.indices((320,320));squares=(rows%12>=8)&(columns%12>=8);bright=iter((800,890,860,1010,830,950))",
  "for well in ('A01','A06','A12'):"," for corner,place in (('left',slice(0,320)),('right',slice(320,640))):","  for stain in ('dapi','gfp'):",
  "   image=tifffile.imread(source/f'{well}-{stain}.tif')[place,place];tifffile.imwrite(out/f'{well}{corner}-{stain}.tif',image,photometric='minisblack')",
  "  ncl=np.where(squares,next(bright),100).astype(np.uint16);ncl[257:264,109:116]=20;tifffile.imwrite(out/f'{well}{corner}-ncl.tif',ncl,photometric='minisblack')"].join("\n"),wells,folder],{env:process.env,stdio:"pipe"});
 return (corner:Corner,stain:"dapi"|"gfp"|"ncl")=>path.join(folder,`${corner}-${stain}.tif`);
}

/** Registers all corners with three stains in a workspace of the earlier screen and opens it again. Each well is a pair, its
 * corners the two groups. Then the background of every field is drawn, as a researcher does. */
export async function openCorners(page:Page,api:string,workspace:{id:string;title:string},file:ReturnType<typeof wellCorners>){
 const ids:string[]=[];
 for(const corner of CORNERS){
  const well=corner.slice(0,3),stains=(["dapi","ncl","gfp"] as const).map(stain=>[stain,{name:`${stain}.tif`,mimeType:"image/tiff",buffer:fs.readFileSync(file(corner,stain))}]);
  const response=await page.request.post(`${api}/v1/workspaces/${workspace.id}/fields`,{headers:{Origin:new URL(page.url()).origin,"X-Cytellect-Request":"1"},
   multipart:{metadata:JSON.stringify({condition:corner.slice(3),experimental_unit:well,sample:corner,acquisition_date:well,pair:well}),...Object.fromEntries(stains)}});
  expect(response.ok(),await response.text()).toBeTruthy();ids.push((await response.json()).id);
 }
 await page.reload();await page.getByRole("button",{name:new RegExp(`^${workspace.title} (有効期限|手動で削除するまで保持)`)}).click();
 for(const [index,corner] of CORNERS.entries()){
  await page.getByRole("button").filter({has:page.getByText(corner,{exact:true})}).click();
  await drawBackground(page);await expect(page.getByText(`${index+1} / ${CORNERS.length} 視野確認済み`)).toBeVisible();
 }
 await page.getByRole("button").filter({has:page.getByText(CORNERS[0],{exact:true})}).click();
 return ids;
}

/** Types the corners of a polygon. The field for them stays open once it was opened. */
export async function typePolygon(page:Page,points:string){
 const details=page.locator("details").filter({has:page.locator("summary",{hasText:"座標から多角形を指定"})});
 if(!await details.evaluate(element=>(element as HTMLDetailsElement).open))await details.locator("summary").click();
 await page.getByLabel("頂点（x,y を空白または改行で区切る）").fill(points);
 await page.getByRole("button",{name:"座標を反映",exact:true}).click();
}

/** The background of the shown field: a few pixels that no nucleus of any corner reaches (fixtures/public/baseline). */
export async function drawBackground(page:Page){
 await page.getByRole("button",{name:"背景ROI",exact:true}).click();
 await typePolygon(page,"109,257 115,257 115,263 109,263");
 await page.getByRole("button",{name:"背景を確定 · 4 点",exact:true}).click();
}
