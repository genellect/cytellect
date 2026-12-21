import {describe, expect, it} from "vitest";
import {imageFit, placeValueLabels, regionAnnotations, regionBoxes, scrollToRegion, valueLabelCap, valueLabelSize, visibleRegionAnnotations} from "./image-viewport";

const square = (id:string, x:number, y:number, side:number) => ({outline:{id,points:[[x,y],[x+side,y],[x+side,y+side],[x,y+side]] as [number,number][]},state:"included" as const});

describe("image viewport geometry", () => {
  it("fits both axes without rounding overflow for square and portrait images", () => {
    for (const image of [{width:4096,height:4096},{width:1000,height:2000}]) {
      const zoom = imageFit(image.width,image.height,911,517);
      expect(image.width * zoom).toBeLessThanOrEqual(909);
      expect(image.height * zoom).toBeLessThanOrEqual(515);
    }
  });
  it("labels each mask once inside its pixels, avoiding holes and deleted masks", () => {
    const labels = regionAnnotations([square("7",0,0,100),square("7",20,20,60),{...square("9",0,0,10),state:"deleted"}]);
    expect(labels).toHaveLength(1);
    const [{id,x,y}] = labels;
    expect(id).toBe(7);
    expect(x > 20 && x < 80 && y > 20 && y < 80).toBe(false);
    expect(x).toBeGreaterThan(0); expect(x).toBeLessThan(100);
  });
  it("keeps the selected region number when adjacent numbers would overlap", () => {
    const labels = visibleRegionAnnotations([{id:1,x:20,y:20},{id:2,x:21,y:21},{id:3,x:100,y:100}],1,2);
    expect(labels.map(label => label.id)).toEqual([2,3]);
  });
  it("pans an off-screen table selection into view, leaving visible selections stationary", () => {
    const viewport = {width:400,height:300,left:0,top:0};
    const image = {width:1000,height:1000};
    expect(scrollToRegion({id:1,x:800,y:700},1,viewport,image)).toEqual({left:600,top:550});
    expect(scrollToRegion({id:1,x:200,y:200},1,viewport,image)).toEqual({left:0,top:0});
  });
  it("accounts for centered fitted images when locating a selected region", () => {
    expect(scrollToRegion({id:1,x:50,y:50},1,{width:800,height:300,left:0,top:0},{width:100,height:100})).toEqual({left:0,top:0});
  });
});

describe("values written on the image (#317 B6, M24)", () => {
  // A region of `side` source pixels at (x, y) and its value.
  const at = (id:number, x:number, y:number, text = "13.4%", side = 40) => ({id,text,box:{left:x,top:y,right:x+side,bottom:y+side}});
  const camera = (scale:number, x = 0, y = 0) => ({scale,x,y});
  const view = {width:400,height:400};
  const screenBox = (label:{x:number;y:number;text:string}, scale = 1, dx = 0, dy = 0) => {const size = valueLabelSize(label.text), cx = label.x*scale+dx, cy = label.y*scale+dy;
    return {left:cx-size.width/2,right:cx+size.width/2,top:cy-size.height/2,bottom:cy+size.height/2};};
  it("writes a value just above its region, so the region itself (its nucleoli) stays visible", () => {
    const {placed} = placeValueLabels([at(1,100,100)],camera(1),view,[],100);
    const box = screenBox(placed[0]);
    expect(box.bottom).toBeLessThanOrEqual(100);
    expect((box.left+box.right)/2).toBe(120);
  });
  it("writes it below the region when there is no room above, and never across the view's edge", () => {
    const {placed} = placeValueLabels([at(1,0,0,"13.45%"),at(2,380,180,"13.45%",20)],camera(1),view,[],100);
    const top = screenBox(placed.find(label => label.id === 1)!), right = screenBox(placed.find(label => label.id === 2)!);
    expect(top.top).toBeGreaterThanOrEqual(40);
    expect(top.left).toBeGreaterThanOrEqual(0);
    expect(right.right).toBeLessThanOrEqual(400);
  });
  it("never places a value under the view's controls (toolbars, legend)", () => {
    const toolbar = {left:200,top:0,right:400,bottom:46};
    const {placed, shown} = placeValueLabels([at(1,280,30),at(2,280,360)],camera(1),view,[toolbar],100);
    // The first region's value would sit under the toolbar above it, so it goes below the region.
    expect(placed.map(label => label.id).sort()).toEqual([1,2]);
    for (const label of placed) {const box = screenBox(label); expect(box.top >= toolbar.bottom || box.left >= toolbar.right || box.right <= toolbar.left).toBe(true);}
    expect(shown).toBe(2);
  });
  it("judges overlap by the size of the text written, and counts what it omits", () => {
    const short = placeValueLabels([at(1,100,100,"9%",10),at(2,124,100,"9%",10)],camera(1),view,[],100);
    expect(short.placed.map(label => label.id)).toEqual([1,2]);
    const long = placeValueLabels([at(1,100,100,"13.45%",10),at(2,112,100,"13.45%",10),at(3,106,100,"13.45%",10)],camera(1),view,[],100);
    expect(long.placed.length).toBeLessThan(3);
    expect(long.shown).toBe(3);
    expect(valueLabelSize("13.45%").width).toBeGreaterThan(valueLabelSize("9%").width);
  });
  it("counts only the regions in view, and shows more values as the image is magnified", () => {
    // A dense field: nuclei 20 source px apart, as in the PLK1 scene of the public demo (about 450 nuclei).
    const dense = Array.from({length:450},(_,index) => at(index+1,(index%25)*20,Math.floor(index/25)*20,"13.4%",16));
    const fitted = placeValueLabels(dense,camera(0.5),{width:250,height:180},[],valueLabelCap(250,180));
    expect(fitted.shown).toBe(450);
    expect(fitted.placed.length).toBeLessThanOrEqual(valueLabelCap(250,180));
    const magnified = placeValueLabels(dense,camera(4),{width:400,height:400},[],valueLabelCap(400,400));
    // Magnified 4 times, a 400 px view holds the regions of 100 × 100 source px (25 of them): most are written.
    expect(magnified.shown).toBe(25);
    expect(magnified.placed.length).toBeGreaterThan(fitted.placed.length/2);
    expect(magnified.placed.length/magnified.shown).toBeGreaterThan(fitted.placed.length/fitted.shown);
  });
  it("spreads the values the cap allows over the whole image in a dense field, not its top first", () => {
    const dense = Array.from({length:450},(_,index) => at(index+1,(index%25)*20,Math.floor(index/25)*20,"13.4%",16));
    const {placed} = placeValueLabels(dense,camera(1),{width:500,height:360},[],60);
    const lower = placed.filter(label => label.y > 180).length;
    expect(placed.length).toBeGreaterThan(30);
    expect(lower/placed.length).toBeGreaterThan(0.3);
  });
  it("writes every value of a sparse field (the ActD fields: up to 23 nuclei) on a 276 px image", () => {
    const scale = 276/640, sparse = Array.from({length:23},(_,index) => at(index+1,40+(index%6)*100,40+Math.floor(index/6)*140,"13.4%",50));
    const shownSize = {width:276,height:276};
    const {placed, shown} = placeValueLabels(sparse,camera(scale),shownSize,[],valueLabelCap(276,276));
    expect(shown).toBe(23);
    expect(valueLabelCap(276,276)).toBeGreaterThanOrEqual(23);
    expect(placed.length).toBe(23);
  });
  it("caps the number of values by the size of the image in view", () => {
    expect(valueLabelCap(276,276)).toBe(30);
    expect(valueLabelCap(350,350)).toBe(49);
    expect(valueLabelCap(10,10)).toBe(8);
  });
  it("takes each region's box from all its outlines", () => {
    const boxes = regionBoxes([{id:1,points:[[0,0],[10,0],[10,10]]},{id:1,points:[[20,5],[30,5],[30,40]]},{id:2,points:[[5,5],[6,6],[5,6]]}]);
    expect(boxes.get(1)).toEqual({left:0,top:0,right:30,bottom:40});
    expect(boxes.get(2)).toEqual({left:5,top:5,right:6,bottom:6});
  });
});
