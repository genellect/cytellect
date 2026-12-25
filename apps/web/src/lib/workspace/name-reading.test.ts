import {describe, expect, it} from "vitest";
import {stainOf, wordKind} from "./channel-words";
import {channelOf, joinDecision, readNames, type Decision} from "./name-reading";

/**
 * Which files are the colours of one field, by their names alone (no image is read).
 *
 * `{1|2}` stands for different fields and `<DAPI|GFP>` for the colours of one field; a name without `<…>` is a field of
 * its own. The names of the studies are those of files in public repositories (the Image Data Resource, `idr…`, and the
 * BioImage Archive, `S-BIAD…`). The fields they make were written down by hand from the names and the studies' public
 * descriptions before the reading ran on them.
 */
function fields(pattern: string): string[][] {
  const each = (text: string, mark: RegExp): string[] => {
    const found = mark.exec(text);
    return found ? found[1].split("|").flatMap(value => each(text.slice(0, found.index) + value + text.slice(found.index + found[0].length), mark)) : [text];
  };
  return each(pattern, /\{([^{}]*)\}/).map(field => each(field, /<([^<>]*)>/));
}
type Names = string | string[] | string[][];
const listed = (names: Names): string[][] => (typeof names === "string" ? [names] : names).flatMap(value => typeof value === "string" ? fields(value) : [value]);
const sorted = (value: Iterable<Iterable<string>>) => [...value].map(files => [...files].sort()).sort((a, b) => a.join() < b.join() ? -1 : 1);
/** The files of each field. */
function read(names: readonly string[], decisions?: readonly Decision[]): string[][] {
  const found = new Map<string, string[]>();
  for (const [path, {key}] of readNames(names, decisions)) found.set(key, [...(found.get(key) ?? []), path]);
  return [...found.values()];
}
/** The channels as the screen names them, in the order of the names. */
const called = (names: readonly string[], decisions?: readonly Decision[]) => {const places = readNames(names, decisions);return names.map(name => {const place = places.get(name)!;return place.stain ?? place.label ?? place.token;}).join(" · ");};

const STUDIES: Array<[study: string, names: Names, channels?: string]> = [
  ["idr0002, scanR", "A1--W00001--P00001--Z00000--T0000{0|1}--<Cy3|eGFP>.tif", "Cy3 · EGFP"],
  ["idr0003, scanR", "A1--W00001--P0000{1|2}--Z00000--T00000--<Cherry|GFP|Transmitted>.tif", "Cherry · GFP · Transmitted"],
  ["idr0009, scanR", "--W0000{1|2}--P00001--Z00000--T00000--<dapi|pm-647|vsvg-cfp>.tif", "DAPI · pm-647 · vsvg-cfp"],
  ["idr0016, ImageXpress, a folder for each stain", [
    ["20585-Hoechst/IXMtest_A01_s1_w164FBEEF7-F77C-4892-86F5-72D0160D4FB2.tif", "20585-ERSyto/IXMtest_A01_s1_w22CA7BDF3-1425-4AE6-8E57-9C004D6F7FF2.tif", "20585-ERSytoBleed/IXMtest_A01_s1_w3FD54227A-6BE4-460B-8E2C-54B8709F6E33.tif"],
    ["20585-Hoechst/IXMtest_A01_s2_w1AA6B1894-F561-42EE-9D1D-E21E5C741B75.tif", "20585-ERSyto/IXMtest_A01_s2_w246FFAEE1-BEB6-4C81-913B-B979EC0C4BC3.tif", "20585-ERSytoBleed/IXMtest_A01_s2_w3A597237B-C3D7-43AE-8399-83E76DA1532D.tif"]], "Hoechst · ERSyto · ERSytoBleed"],
  ["idr0017, IN Cell", "A - 1(fld {1|2} wv <Cy3 - Cy3|DAPI - DAPI>).tif", "Cy3 · DAPI"],
  ["idr0035, ImageXpress", [
    ["Week1_150607_B02_s1_w107447158-AC76-4844-8431-E6A954BD1174.tif", "Week1_150607_B02_s1_w23FDB0AC4-EA74-4D33-A7D4-8FFC4C9ED7C8.tif", "Week1_150607_B02_s1_w429636E34-C663-4E49-84B5-3EA429CAB4CE.tif"],
    ["Week1_150607_B02_s2_w14AB22A28-7EF5-461A-8956-A7F6A013F412.tif", "Week1_150607_B02_s2_w261187024-FDFF-4974-A9AC-B09821E1F0B0.tif", "Week1_150607_B02_s2_w424B5B29B-1CEE-4A43-88C3-0A7389B25DE9.tif"]], "w1 · w2 · w4"],
  ["idr0045, a plane number that is another one in every cell", ["MoNoc.Cell01.Position_0.stack_0.<EGFP|iRFP>.Cam_Right_00008.tif", "MoNoc.Cell02.Position_0.stack_0.<EGFP|iRFP>.Cam_Right_00006.tif"], "EGFP · iRFP"],
  ["idr0068, light sheet", "tp000{0|1}_c00<0|1|2>_a0000.tif", "c000 · c001 · c002"],
  ["idr0091, times of a mother machine", "20151204_switch6h_pos0_GL01_t000{1|2}_c000<1|2|3>.tif", "c0001 · c0002 · c0003"],
  ["idr0097, plain colours", "SBS1_<red|yellow>_tile0{0|1}.tif", "red · yellow"],
  ["idr0097, one colour for each time", "{0h_green|3h_green}_tile0{0|1}.tif"],
  ["idr0097, a tile and its channels", "tile0{0|1}_c<0|1|2|3|4|5>.tif"],
  ["idr0103, channels split by Fiji", "R1-C<1|2>-JRFL_100mM_2DG_{100|400}ug_Chol_t1.tif", "c1 · c2"],
  ["idr0112, numbers only", "002002-1-00100{1|2}00<1|2|3>.tif", "001 · 002 · 003"],
  ["idr0133, Opera Phenix", "r02c02f0{1|2}p01-ch<1|2|3|4|5>sk1fk1fl1.tiff", "ch1 · ch2 · ch3 · ch4 · ch5"],
  ["idr0139, CellVoyager: the action changes with the channel", "1093711491_B02_T0001F00{1|2}L01<A01Z01C01|A02Z01C02|A03Z01C04|A04Z01C03>.tif", "c01 · c02 · c04 · c03"],
  ["S-BIAD2515, wells that look like channels", "C-02_F0001_T000{1|2}_Z0001_C0<1|2|3|4>.tif", "c01 · c02 · c03 · c04"],
  ["S-BIAD3018, proteins of a figure", "figure 3g_Delta F508-CFTR{_ARF1-Q71L|}_<CFTR|HA|SNX27|Merged>.TIF", "CFTR · HA · SNX27 · Merged"],
  ["S-BIAD3275, the stain glued to the number of the field", "Cc{1|2}<DAPI|EdU|merge>.tif", "DAPI · EdU · merge"],
  ["S-BIAD3275, a marker with a number of its own", "Cneuron_ki{1|2}<DAPI|TUBB3>.tif", "DAPI · TUBB3"],
  // One colour, or none that the names tell: every file is a field of its own.
  ["S-BIAD1498, stains of the sample and one channel", "channelhoechst_gfp_seq0001c1xy01t0{1|2|3}.tif", "c1 · c1 · c1"],
  ["S-BIAD634, images and masks of the same names", "{groundtruth|rawimages}/Ganglioneuroblastoma_{0|1|2}.tif"],
  ["S-BIAD2202, genotypes", ["Raw_4006_WT.tif", "Raw_4100_3xFG.tif"]],
  ["idr0018, sections of organs", "Cpa2-14_22-a{87|88|89|90}.tif"],
  ["idr0063, times", "HET5WT1_t{0|1|2|3}.tif"],
  ["idr0066, a line that carries a fluorescent protein", "{Reslice_VIPcre-tdTomato-ASLM-off-slice1088|Reslice_VIPcre-tdTomato-ASLM-on-slice1088|VIPcre-tdTomato-ASLM-off}.tif"],
  ["idr0073, samples of tissue", "kidney_0{3|4|5}_{1|2}.ome.tiff"],
  ["idr0099, times, one channel", "TP{0|1|2}_Ch0_Ill0_Ang1,2,3,4,5.tif"],
  ["idr0099, times, one channel called after its colour", "TP{0|1|2}_Chgreen_Ill0_Ang0,1,2.tif"],
  ["idr0108, parts of a recording in two dyes", "01_638i100_UVi50_Boosti150mW_x20_2C-A647-CF680_1_MMStack_Pos0{|_1|_2|_3}.ome.tif"],
  ["idr0111, wells and positions", "2019-07-29_10Amutants_{Migration2019-07-29_10Amutants_3minFrames_XY0001|Migration2019-07-29_10Amutants_3minFrames_XY0002|PreTiling2019-07-29_WellA1|PreTiling2019-07-29_WellA2}.ome.tiff"],
  ["idr0114, sections stained for one protein each", ["1032,1,head,CS19,47_CALB1.ome.tiff", "1032,1,head,CS19,47_CALB2.ome.tiff", "992,1,whole,CS19,65_KI67.ome.tiff"]],
  ["idr0118, images and their segmentation", "byn_sample{1|2}_{Raw_Images|Segmented_Dots|Segmented_Nuclei}.tif"],
  ["idr0146, two views of the same times", "{front|side}/t0000{0|1|2}_s01.tif"],
  ["idr0147, heights", "kidney1_D1_projections_height{1|2|3|4}.ome.tiff"],
  ["idr0154, two channels in one file", "CS16 CRABP2 {1|2}_c1+2.tif", "c1 · c1"],
];
/** What the names leave open, with what is made of it: nothing is guessed, and the researcher joins or splits the fields. */
const OPEN: Array<[study: string, names: Names]> = [
  ["idr0069: rc1 to rc3 are the colours, which only the description says", "r01c01f0{1|2}p01rc{1|2|3}-ch1sk1fk1fl1.tiff"],
  ["idr0043: row and column of a tissue array", "155896_A_{1|2}_{1|2|3}.tif"],
  ["idr0010: h2 is a stain written like a position", ["Mdc1 spot <53BP1|Dapi|H2AX>.tif", "Mdc1 spot h2.tif"]],
  ["idr0062: C1 and C2 may be crops of the blastocyst", "B{1|4}_C<1|2>.tif"],
];
/**
 * Studies drawn at random and kept aside: their names were read once, when the reading was finished, and nothing was
 * changed for them afterwards. How idr0033, idr0093 and idr0160 write a colour was known from other studies above; how
 * idr0008, idr0123 and the three studies missed below do it was not.
 */
const UNSEEN: Array<[study: string, names: Names, channels?: string]> = [
  ["idr0008, MetaXpress", "Act1_Plate1-SP-P1_A01_s{1|2}_w<1|2|3|4>.TIF", "w1 · w2 · w3 · w4"],
  ["idr0033, ImageXpress in small letters", [
    ["1506fb051-c2ad-45db-8a52-674278937a31", "2e7e571af-8408-4d59-89ad-9141739170ac", "396a49edf-a2af-4b25-88bf-cc5e82097e69", "4aa25898c-cfcb-4930-9217-af6b79d8fd7d", "5e47a4e68-3442-42e2-b756-ef7e68abc332"].map(mark => `taoe005-u2os-72h-cp-a-au00044859_a01_s1_w${mark}.tif`),
    ["120ef055e-86ef-410f-9d7e-705f682cc370", "2feeb40bb-9b62-4b2e-a72b-ef2b4f3ee99d", "31db0aa69-6dd8-43e9-9160-a4997f7c7d59", "4a48b50ba-f7e8-4ef9-bffe-aea0d9f7d5f0", "58f4610c8-61a5-4717-b02d-e5d6a18a4e6f"].map(mark => `taoe005-u2os-72h-cp-a-au00044859_a01_s2_w${mark}.tif`)], "w1 · w2 · w3 · w4 · w5"],
  ["idr0093, CellVoyager", "001_B02_T0001F00{1|2}L01<A01Z01C01|A01Z01C03|A01Z01C05|A02Z01C02|A02Z01C04>.tif", "c01 · c03 · c05 · c02 · c04"],
  ["idr0123, the dye before the field", "<Cy5|a488|a594|a700|dapi|ir800|tmr>_00{1|2}.tif"],
  ["idr0160, Opera Phenix", "r02c02f01p0{1|2}-ch<1|2|3|4|5>sk1fk1fl1.tiff", "ch1 · ch2 · ch3 · ch4 · ch5"],
  // One colour, or all of them in one file.
  ["idr0019, wells and fields", ["002002-{1|2|3}.tif", "002004-{7|8}.tif"]],
  ["idr0051, times of one channel", "embryo_dmso_2_new_17-00-44_p00_c00_t000{0|1|2}_reg_preview.tiff"],
  ["idr0075, animals at two magnifications", "{MBLipOverviewBee|MicroglomeruliBee}{1|2}.tif"],
  ["idr0079, an image and its segmentation", "056F63395C_8bit_lynEGFP{|_seg}.tif"],
  ["idr0085, the dyes of a file in its name", "Brain_two_channel_CMDiI_{HCSCellMask_pxl_xy_4.47|Lectin_pxl_xy_2.75}_pxl_z_2.58.tif"],
  ["idr0089, the dyes of a file in its name", "AC16_Rep1_8d24h_HNRNPC488_NUP594_0{1|2|3}_SIR_THR_ALN.tif"],
  ["idr0092, times", "Plate1_A01_{0h|24h|48h}.tiff"],
  ["idr0101, embryos and what was done with them", "embryo0{1|2}{|_hyb|_stain}.ome.tiff"],
  ["idr0106, L[1] to L[3] are the colours, which only the description says", "Mosaic Image_Z[0000{1|2}]_L[{1|2|3}].ome.tiff"],
  ["idr0107, traces of a composite", "{Composite|Path1|Path2}.tif"],
  ["idr0113, places of an animal", "Image5D_bf3092_SPOT{1|2|5}.tif"],
  ["idr0115, cells", "160701-Nup107-cell-{1|2|3}-t6.tif"],
  ["idr0127, hours of treatment", "CI1374_patient_EP_{24h|48h}.ome.tiff"],
  ["idr0148, sections", "{1810-1-1_15317_week12|15317_week12_PAS|15335_week12_PAS}.tiff"],
  ["idr0156, an image and the regions drawn in it", "20180329_RI510_ESC_12_11_SIR_2C_ALN_THR_1{|_domains-ROIs|_overlap-ROIs|_subdomains-ROIs}.ome.tiff"],
];
/** The colours it does not find in those studies: each file is a field of its own until the researcher shows one field. */
const MISSED: Array<[study: string, names: Names]> = [
  ["idr0050, structures instead of dyes", "<Actin|Microtubules>_{1h_05|control_04}.tif"],
  ["idr0100, cells instead of dyes", ["Sample{1|2}_<Axon|Nucleus|Oligodendrocyte>.tif", "Sample{1|2}_Ground_Truth.tif"]],
  ["idr0106, a folder for each labelled tissue", [1, 2].map(z => ["A549-mCherry/Mosaic Image_Z[0000*]_L[3].tiff", "VEGFR3-Alexa546/Mosaic Image_Z[0000*]_L[2].tiff", "alpha-SMA-FITC/Mosaic Image_Z[0000*]_L[1].tiff"].map(name => name.replace("*", `${z}`)))],
];
/** Names that makers of microscopes and tools document. */
const DOCUMENTED: Array<[source: string, names: Names, channels?: string]> = [
  // github.com/ome/bio-formats-documentation, sphinx/formats/pattern-file.rst
  ["Bio-Formats pattern files", "test_Z{0|1}_C<0|1|2>.tif", "c0 · c1 · c2"],
  ["Bio-Formats pattern files, one file for each colour", "<red|green|blue>.tif", "red · green · blue"],
  // micro-manager.org/Micro-Manager_File_Formats
  ["Micro-Manager 1.4", "img_00000000{0|1}_<DAPI|FITC>_000.tif", "DAPI · FITC"],
  ["Micro-Manager 2", "img_channel00<0|1>_position00{0|1|2}_time000000000_z000.tif", "channel000 · channel001"],
  // imagej.net/ij/source/ij/plugin/ChannelSplitter.java: "C" + channel + "-" + title
  ["Fiji, Split Channels", "C<1|2>-WT_DAPI_GFP_0{1|2}.tif", "c1 · c2"],
  // github.com/CellProfiler/CellProfiler, modules/metadata.py and namesandtypes.py
  ["CellProfiler, MetaXpress", [["PLATE_A01_s1_w11C78E18A-356E-48EC-B204-3F4379DC43AB.tif", "PLATE_A01_s1_w2AB78E18A-356E-48EC-B204-3F4379DC43AB.tif"]], "w1 · w2"],
  ["CellProfiler, wells, sites and wavelengths", "P-12345_A01_s{1|2}_w<1|2>.tif", "w1 · w2"],
  // github.com/ome/bioformats, components/formats-gpl: CellVoyagerReader, CellomicsReader, InCellReader, BDReader
  ["CellVoyager", "W{1|2}F001T0001Z01C<1|2>.tif", "c1 · c2"],
  ["Cellomics", "MFGTMP_140602120001_A01f0{0|1}d<0|1|2>.tif", "d0 · d1 · d2"],
  ["IN Cell", "B - 02(fld 0{3|4} wv <UV - DAPI|Blue - FITC|Red - Cy5>).tif", "DAPI · FITC · Cy5"],
  ["BD Pathway", "<DAPI|GFP> - n00000{0|1}.tif", "DAPI · GFP"],
  // svi.nl/LeicaTiff and /RenamingTiffSeries
  ["Leica, as Huygens reads it", "sTCh_t0{0|1}_z00{0|1}_ch0<0|1>.tif", "ch00 · ch01"],
  // github.com/hmbotelho/htmrenamer, README
  ["htmrenamer", "plate--compound--10uM--W0001--P00{1|2}--T0000--Z000--C0<0|1>.ome.tif", "c00 · c01"],
];
/** Ordinary names of a laboratory. */
const ORDINARY: Array<[label: string, names: Names, channels?: string]> = [
  ["stain first", "<DAPI|Alexa488|Alexa 594>_{WT_1|WT_2|KO_1}.tif", "DAPI · Alexa488 · Alexa 594"],
  ["stain in the middle", "{WT|KO}_<DAPI|GFP>_1.tif", "DAPI · GFP"],
  ["stains at different places", [["GFP_A01.tif", "A01_DAPI.tif"], ["A02_GFP.tif", "A02_DAPI.tif"]]],
  ["a word beside a dye is a colour", "slide{1|2}_<DAPI|CD3|FoxP3>_20x.tif", "DAPI · CD3 · FoxP3"],
  ["a protein that is written like a position", "A0{1|2}_<DAPI|p53>.tif", "DAPI · p53"],
  ["Greek letters", "WT_{1|2}_<DAPI|γH2AX>.tif", "DAPI · γH2AX"],
  ["Japanese", "{対照|処理}_1_<DAPI|アクチン>.tif", "DAPI · アクチン"],
  ["Japanese, repeats and images", "{対照|処理}_{1回目|2回目}_{01|02}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["circled digits, and the stains of the right and the left", "{①|②}{右|左}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["laser lines", "cell{1|2}_<405|488|561>.tif", "405 · 488 · 561"],
  ["laser lines with their unit", "cell{1|2}_<405nm|488nm|550nm>.tif", "405 · 488 · 550"],
  ["laser lines numbered in their order", "cell{1|2}_<1_405|2_488|3_561>.tif", "405 · 488 · 561"],
  ["laser lines written on to their count", "exp1_<w1405|w2488|w3561>_s{1|2}.TIF", "w1405 · w2488 · w3561"],
  ["light and fluorescence", "ecoli_{1|2}_<phase|fluo>.tif", "phase · fluo"],
  ["the exposure goes with the stain", "A0{1|2}_<DAPI_50ms|GFP_200ms>.tif", "DAPI · GFP"],
  ["excitation and emission", "cell{1|2}_<ex405em450|ex488em525>.tif", "ex405 · ex488"],
  ["the stains of the sample and a count of channels", "WT_DAPI_GFP_{01|02}_c<1|2>.tif", "c1 · c2"],
  ["conditions in folders", "{WT|KO}/01_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["numbered folders of stains", "<1_DAPI|2_GFP>/s{1|2}.tif", "DAPI · GFP"],
  ["a merged picture beside its colours", "{ctrl|dox}_1_<c1|c2|c1-2>.tif"],
  ["a file without a colour beside a field", [["A01_DAPI.tif", "A01_GFP.tif"], ["A01.tif"], ["A02_DAPI.tif", "A02_GFP.tif"]]],
  ["a mask beside a field", [["A01_DAPI.tif", "A01_GFP.tif"], ["A01_mask.tif"], ["A02_DAPI.tif", "A02_GFP.tif"], ["A02_mask.tif"]]],
  // Different fields, conditions, positions, planes and times are never joined.
  ["numbers", ["WT_{1|2|3}.tif", "KO_1.tif"]],
  ["conditions", ["control.tif", "treated.tif"]],
  ["conditions of one stain", "{control|treated}_GFP.tif"],
  ["a construct and its control", "{GFP|KRAS}_{1|2}.tif"],
  ["wells", "exp_{B|C}0{2|3}.tif"],
  ["rows and columns", "r0{1|2}c0{1|2}.tif"],
  ["times", "cell_t{1|2|3}.tif"],
  ["planes of one channel", "cell_z{1|2|3}_c1.tif"],
  ["cells of one stain", "WT_c{1|2|3}_DAPI.tif"],
  ["more counts than stains", "WT_DAPI_GFP_c{1|2|3|4|5}.tif"],
  ["cells called after a structure", "WT_NCL_c{1|2}.tif"],
  ["another stain for each condition", ["WT_DAPI.tif", "KO_GFP.tif"]],
  ["samples with one stain only", "{DAPI|GFP} only_1.tif"],
  ["one file of each of two fields named by an identifier", ["00071df0-bbc3-11e8-b2bc-ac1f6b6435d0_blue.tif", "00072df0-bbc3-11e8-b2bc-ac1f6b6435d0_yellow.tif"]],
  ["another stain for each site", "{A01_s1_DAPI|A01_s2_GFP}.tif"],
  ["another stain for each time", "{exp1_24h_DAPI|exp1_48h_GFP|exp2_24h_DAPI|exp2_48h_GFP}.tif"],
  ["cell lines in folders", "{Histone-eGFP|nGFP|LifeAct-mCherry}/t1.tif"],
  ["doses", "dox_{0|1|10}uM.tif"],
  ["days and mice beside a stain", "day1_{DAPI|mouse2|slide3}.tif"],
  ["frames whose numbers include a laser line", "img_{487|488|489}.tif"],
  ["animals whose numbers include laser lines", "{WT|KO}/m{12|13}_{350|351|470|471}.tif"],
  ["letters", "img1_{a|b|c}.tif"],
  ["right and left, after a circled digit", "{①|②}{右|左}.tif"],
  ["right and left beside a stain", ["①_DAPI.tif", "①_右.tif", "①_左.tif"]],
  ["wells, patients and numbers", ["{P3_w2|P4_w1}_0{1|2}.tif", "cell #{1|2|3}.tif"]],
  ["controls whose images are not as many", ["C1_0{1|2|3}.tif", "C2_0{1|2}.tif"]],
  ["controls in folders whose images are not as many", ["C1/0{1|2|3}.tif", "C2/0{1|2}.tif"]],
  ["two letters that could each count channels", "C{1|2}_w{1|2}_02.tif"],
  ["some cells counted by a letter", "cell_c{11|13|15}.tif"],
  ["cells counted by a letter", `cell_c{${Array.from({length: 24}, (_, index) => index + 1).join("|")}}.tif`],
];

describe("which files are the colours of one field", () => {
  for (const [title, table] of [["public studies", STUDIES], ["studies kept aside", UNSEEN], ["what the names leave open", OPEN], ["documented names", DOCUMENTED], ["ordinary names", ORDINARY]] as const) {
    it.each(table.map(([source, names, channels]) => ({source, names, channels})))(`${title}: $source`, ({names, channels}) => {
      const expected = listed(names), all = expected.flat();
      expect(sorted(read(all))).toEqual(sorted(expected));
      if (channels) expect(called(all).split(" · ").slice(0, channels.split(" · ").length).join(" · ")).toBe(channels);
      // The order in which files are chosen says nothing.
      expect(sorted(read([...all].reverse()))).toEqual(sorted(expected));
    });
  }
});

describe("what is not found in the studies kept aside", () => {
  it.each(MISSED.map(([study, names]) => ({study, names})))("nothing is joined wrongly, and one field shown by the researcher gives all others: $study", ({names}) => {
    const expected = listed(names), all = expected.flat();
    expect(read(all)).toHaveLength(all.length);
    expect(sorted(read(all, [joinDecision(all, expected.find(files => files.length > 1)!)]))).toEqual(sorted(expected));
  });
  // Two patients whose images have the numbers 350 and 470, which are also laser lines, in two folders that repeat them.
  // This one was read wrongly at first and corrected with the names known, so it says nothing about unseen names.
  const patients = "{cell_masks/MB0107_1_350_cellmask|cell_masks/MB0121_1_470_cellmask|full_stacks/MB0107_1_350_fullstack|full_stacks/MB0121_1_470_fullstack}.tiff";
  it("idr0076: patients whose image numbers are also laser lines are fields of their own", () => {
    expect(sorted(read(fields(patients).flat()))).toEqual(sorted(fields(patients)));
    // Also among the images of other patients.
    const more = [...fields(patients).flat(), ...["cell_masks/MB0121_1_471_cellmask.tiff", "full_stacks/MB0121_1_471_fullstack.tiff"]];
    expect(read(more)).toHaveLength(more.length);
  });
  it("images whose numbers are all laser lines read as those; one of them taken apart takes the others apart with it", () => {
    const all = fields("{WT|KO}/cell_{350|470}.tif").flat();
    expect(read(all)).toHaveLength(2);
    expect(sorted(read(all, [{kind: "split", names: all.slice(0, 2)}]))).toEqual(all.map(name => [name]).sort());
  });
});

describe("what the files themselves speak against", () => {
  const facts = (names: readonly string[], colours: number | null | undefined, size: readonly [number, number] = [1024, 1024]) => names.map(name => [name, {colours, size}] as const);
  const apart = (names: readonly string[]) => sorted(names.map(name => [name]));
  it("only files that hold one colour each are put together: one with several is a field of its own, whatever its name says", () => {
    // Patients' and controls' files with two colours each: C1 is control 1 and w1 is well 1.
    const files = ["P3_w2_04.nd2", "C1_w1_02.nd2", "C1_w2_02.nd2"], places = readNames(files, [], new Map(facts(files, 2)));
    expect(files.map(name => places.get(name))).toEqual([["P3_w2_04", "c1"], ["C1_w1_02", "c1"], ["C1_w2_02", "c1"]].map(([key, token]) => ({key, token, stain: null, role: null, evidence: "user"})));
    // Also when its name says a stain: the others of the field stay together.
    const stained = ["A01_DAPI.tif", "A01_GFP.tif", "A01_Cy5.tif"], held = new Map([...facts(stained.slice(0, 2), 1), ...facts(stained.slice(2), 3)]);
    const fieldOf = (places: ReturnType<typeof readNames>) => stained.map(name => places.get(name)!.key);
    expect(fieldOf(readNames(stained, [], held))).toEqual(["A01", "A01", "A01_Cy5"]);
    expect(fieldOf(readNames(stained, [], new Map(facts(stained, 1))))).toEqual(["A01", "A01", "A01"]);
  });
  it("by a letter files are joined only with one colour in each file and one size in each field", () => {
    const names = fields("day_{1|2}_c<1|2>.tif").flat(), keys = (known: ReturnType<typeof facts>) => {const places = readNames(names, [], new Map(known));return sorted(Object.values(Object.groupBy(names, name => places.get(name)!.key)).map(files => files!));};
    expect(keys(facts(names, 1))).toEqual(sorted(fields("day_{1|2}_c<1|2>.tif")));
    // Not read yet: the names alone are shown until then.
    expect(keys(facts(names.slice(0, 1), 1))).toEqual(sorted(fields("day_{1|2}_c<1|2>.tif")));
    // One file that holds two colours, or may do so, or has another size takes the whole set apart.
    expect(keys([...facts(names.slice(1), 1), ...facts(names.slice(0, 1), 2)])).toEqual(apart(names));
    expect(keys([...facts(names.slice(1), 1), ...facts(names.slice(0, 1), null)])).toEqual(apart(names));
    expect(keys([...facts(names.slice(1), 1), ...facts(names.slice(0, 1), 1, [512, 512])])).toEqual(apart(names));
    // Of two files for one colour the one of another size is a stranger: it stays a conflict for the researcher.
    const twice = ["day_1_c1.tif", "day-1_c1.tif", "day_1_c2.tif"], places = readNames(twice, [], new Map([...facts(twice.slice(1), 1), ...facts(twice.slice(0, 1), 1, [512, 512])]));
    expect(twice.map(name => `${places.get(name)!.key} ${places.get(name)!.token}`)).toEqual(["day-1 c1", "day-1 c1", "day-1 c2"]);
    // Fields may differ from each other in size.
    expect(keys([...facts(names.slice(0, 2), 1), ...facts(names.slice(2), 1, [512, 512])])).toEqual(sorted(fields("day_{1|2}_c<1|2>.tif")));
    // What names a channel by itself needs none of this.
    const plain = fields("day_{1|2}_ch<1|2>.tif").flat(), named = readNames(plain, [], new Map([...facts(plain.slice(1), null), ...facts(plain.slice(0, 1), 1, [512, 512])]));
    expect(new Set(plain.map(name => named.get(name)!.key)).size).toBe(2);
  });
  it("a file that cannot be added still says by its name how the others are named", () => {
    const names = fields("day_{1|2}_c<1|2>.tif").flat(), left = names.slice(1), count = (places: ReturnType<typeof readNames>) => new Set([...places.values()].map(place => place.key)).size;
    expect(count(readNames(left))).toBe(3);
    expect(count(readNames(left, [], new Map(), names.slice(0, 1)))).toBe(2);
    // A surplus file that was taken out leaves a complete set, which its name does not take apart again.
    expect(count(readNames([...names, "day_1_c3.tif"]))).toBe(5);
    expect(count(readNames(names, [], new Map(), ["day_1_c3.tif"]))).toBe(2);
    // A file of a field that is not there at all changes nothing.
    expect(count(readNames(names, [], new Map(), ["day_3_c1.tif"]))).toBe(2);
  });
  it("the researcher joins what the names leave apart, and a file with several colours only when they showed it", () => {
    const names = fields("day_{1|2|3}_c<1|2>.tif").flat(), held = new Map([...facts(names, 1), ...facts(names.slice(0, 1), 3)]), shown = joinDecision(names, names.slice(2, 4), held);
    const places = readNames(names, [shown], held);
    expect(names.map(name => places.get(name)!.key)).toEqual(["day_1_c1", "day-1", "day-2", "day-2", "day-3", "day-3"]);
    expect(readNames(names, [joinDecision(names, names.slice(0, 2), held)], held).get(names[0])!.key).toBe("day-1");
  });
});

describe("what the researcher shows with a few files holds for the others", () => {
  const shown = (names: Names, first: Names) => {const all = listed(names).flat(), own = listed(first).flat();return {all, decision: joinDecision(all, own)};};
  it("three rows marked as one field give the colours of all others, also of files chosen later", () => {
    // idr0069: rc1 to rc3 are the colours, while ch1 stands in every name.
    const {all, decision} = shown("r01c01f0{1|2}p01rc{1|2|3}-ch1sk1fk1fl1.tiff", "r01c01f01p01rc<1|2|3>-ch1sk1fk1fl1.tiff");
    const joined = fields("r01c01f0{1|2}p01rc<1|2|3>-ch1sk1fk1fl1.tiff"), later = fields("r01c02f0{1|2}p01rc<1|2|3>-ch1sk1fk1fl1.tiff");
    expect(sorted(read(all, [decision]))).toEqual(sorted(joined));
    expect(called(all.slice(0, 3), [decision])).toBe("rc1 · rc2 · rc3");
    expect(sorted(read([...all, ...later.flat()], [decision]))).toEqual(sorted([...joined, ...later]));
    // The files that were marked may have been added and left the list.
    expect(sorted(read(later.flat(), [decision]))).toEqual(sorted(later));
  });
  it.each<[string, Names, Names, Names, string]>([
    ["words nobody knows", "A0{1|2}_{actin|KRAS|H3K9me3}.tif", "A01_<actin|KRAS|H3K9me3>.tif", "A0{1|2}_<actin|KRAS|H3K9me3>.tif", "actin · KRAS · H3K9me3"],
    ["numbers", "{WT|KO}_1_{1|2|3}.tif", "WT_1_<1|2|3>.tif", "{WT|KO}_1_<1|2|3>.tif", "1 · 2 · 3"],
    ["folders", "{near|far}/{1|2}.tif", "<near|far>/1.tif", "<near|far>/{1|2}.tif", "near · far"],
    ["folders with a number only", "{1|2}/img{1|2}.tif", "<1|2>/img1.tif", "<1|2>/img{1|2}.tif", "c1 · c2"],
    ["the same names chosen twice", "#{0|1}/img{1|2}.tif", "#<0|1>/img1.tif", "#<0|1>/img{1|2}.tif", "c1 · c2"],
    ["a time that is another one in every file", ["A01_Cy5_101500.tif", "A01_GFP_101503.tif", "A02_Cy5_101610.tif", "A02_GFP_101614.tif"], [["A01_Cy5_101500.tif", "A01_GFP_101503.tif"]],
      [["A01_Cy5_101500.tif", "A01_GFP_101503.tif"], ["A02_Cy5_101610.tif", "A02_GFP_101614.tif"]], "Cy5 · GFP"],
  ])("%s", (_, names, first, expected, channels) => {
    const {all, decision} = shown(names, first);
    expect(sorted(read(all, [decision]))).toEqual(sorted(listed(expected)));
    expect(called(listed(first)[0], [decision])).toBe(channels);
  });
  it("a file of the same field that was left out is no colour in the others either", () => {
    const {all, decision} = shown("A0{1|2}_{GFP|KRAS|mask}.tif", "A01_<GFP|KRAS>.tif");
    expect(sorted(read(all, [decision]))).toEqual(sorted([...fields("A0{1|2}_<GFP|KRAS>.tif"), ...fields("A0{1|2}_mask.tif")]));
  });
  it("where the names give no rule only the marked files are joined, with the same channels in every field", () => {
    const all = fields("IMG_00{12|13|14|15}.tif").flat(), first = joinDecision(all, all.slice(0, 2)), second = joinDecision(all, all.slice(2));
    expect(first.only).toBe(true);
    expect(sorted(read(all, [first]))).toEqual(sorted([all.slice(0, 2), [all[2]], [all[3]]]));
    expect(sorted(read(all, [first, second]))).toEqual(sorted([all.slice(0, 2), all.slice(2)]));
    expect(called(all, [first, second])).toBe("c1 · c2 · c1 · c2");
    // Names that have nothing in common.
    const other = ["nuclei of the first.tif", "ER-0007.tif", "x.tif"];
    expect(sorted(read(other, [joinDecision(other, other.slice(0, 2))]))).toEqual(sorted([other.slice(0, 2), [other[2]]]));
  });
  it("a field taken apart takes the fields made in the same way with it, and no others", () => {
    const crops = fields("B{1|4}_C<1|2>.tif"), all = crops.flat(), split: Decision = {kind: "split", names: crops[0]};
    expect(sorted(read(all, [split]))).toEqual(sorted(all.map(name => [name])));
    expect(sorted(read([...all, "B4_C3.tif", "B5_C1.tif", "B5_C2.tif"], [split])).length).toBe(7);
    // The last thing shown holds: joined again they are fields again.
    expect(sorted(read(all, [split, joinDecision(all, crops[0])]))).toEqual(sorted(crops));
    const stained = fields("wt_{1|2}_<DAPI|GFP>_10x.tif");
    expect(sorted(read([...all, ...stained.flat()], [split]))).toEqual(sorted([...all.map(name => [name]), ...stained]));
  });
  it("a file whose colour was taken out never takes the name of another file's field", () => {
    const names = ["A01.tif", "A01_x.tif", "A01_y.tif"], places = readNames(names, [joinDecision(names, names.slice(1))]);
    expect(sorted(read(names, [joinDecision(names, names.slice(1))]))).toEqual(sorted([["A01.tif"], names.slice(1)]));
    expect(new Set([...places.values()].map(place => place.key)).size).toBe(2);
  });
});

describe("what a name says about a channel", () => {
  it("filters, dyes and proteins name a channel and never what was stained", () => {
    for (const word of ["FITC", "TRITC", "Cy3", "Cy5", "Cy7", "Texas Red", "Alexa Fluor 488", "CFP", "YFP", "BFP", "tdTomato", "iRFP", "mNeonGreen", "SYTOX Green", "BF", "DIC", "phase contrast"]) {
      expect(wordKind(word), word).not.toBeNull();
      expect(stainOf(word), word).toBeNull();
      expect(channelOf(word, "filename")).toMatchObject({stain: null, role: null});
    }
    // The nuclear channel is chosen by these alone (automatic-setup.ts).
    expect(["DAPI", "Hoechst33342", "DRAQ5"].map(word => stainOf(word)?.role)).toEqual(["nuclear", "nuclear", "nuclear"]);
    // Conditions, genes and ordinary words are no colours.
    for (const word of ["WT", "KO", "ctrl", "KRAS", "day", "cell", "sample", "Merger", "Redd1"]) expect(wordKind(word), word).toBeNull();
  });
  it("the identifier is one the API takes, and the text of the name is what is shown", () => {
    const names = ["Cy3", "Alexa Fluor 488", "vsvg-cfp", "γH2AX", "βH2AX", "核膜", "細胞膜", "x".repeat(200), "(!)"], channels = names.map(name => channelOf(name, "filename"));
    for (const {token} of channels) expect(token).toMatch(/^[A-Za-z0-9_-]{1,80}$/);
    expect(new Set(channels.map(({token}) => token)).size).toBe(names.length);
    expect(channels.slice(0, 6).map(({label, token}) => label ?? token)).toEqual(names.slice(0, 6));
    expect(channels[7].label!.length).toBeLessThanOrEqual(120);
    // One channel, however it is written.
    expect(["CY3", "cy3", "Cy3"].map(name => channelOf(name, "filename").token)).toEqual(["cy3", "cy3", "cy3"]);
    expect(channelOf("ch 1", "filename").token).toBe("ch1");
  });
});
