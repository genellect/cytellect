import {describe, expect, it} from "vitest";
import {planOf} from "./import-plan";
import {listed, paths, type ExpectedField, type Names} from "./name-patterns.fixture";

/**
 * Which files are one field, by the names of one selection alone (no image is read).
 *
 * `{1|2}` stands for different fields, `<DAPI|GFP>` for the colours of one field, `~001|002~` for its heights, `^1|2^` for
 * its times, and `<DAPI|+merge>` for a picture that lays the others over each other. The names of the studies are those of
 * files in public repositories (the Image Data Resource, `idr…`, and the BioImage Archive, `S-BIAD…`). The fields they make
 * were written down by hand from the names and the studies' public descriptions before the reading ran on them.
 */
type Row = [source: string, names: Names, colours?: string];
const STUDIES: Row[] = [
  ["S-BIAD1169, five channels as ZEN exports them", ["S6_DMSO/Snap-180-Bild-Export-02_<c1|c2|c3|c4|c5|+c1-5>.tif", "S6_V1/Snap-186-Bild-Export-08_<c1|c2|c3|c4|c5|+c1-5>.tif"], "c1 · c2 · c3 · c4 · c5"],
  ["idr0002, scanR", "A1--W00001--P00001--Z~00000~--T^00000|00001^--<Cy3|eGFP>.tif", "Cy3 · eGFP"],
  ["idr0003, scanR", "A1--W00001--P0000{1|2}--Z~00000~--T^00000^--<Cherry|GFP|Transmitted>.tif", "Cherry · GFP · Transmitted"],
  ["idr0009, scanR", "--W0000{1|2}--P00001--Z~00000~--T^00000^--<dapi|pm-647|vsvg-cfp>.tif", "dapi · pm-647 · vsvg-cfp"],
  ["idr0016, ImageXpress, a folder for each stain", [
    ["20585-Hoechst/IXMtest_A01_s1_w164FBEEF7-F77C-4892-86F5-72D0160D4FB2.tif", "20585-ERSyto/IXMtest_A01_s1_w22CA7BDF3-1425-4AE6-8E57-9C004D6F7FF2.tif", "20585-ERSytoBleed/IXMtest_A01_s1_w3FD54227A-6BE4-460B-8E2C-54B8709F6E33.tif"],
    ["20585-Hoechst/IXMtest_A01_s2_w1AA6B1894-F561-42EE-9D1D-E21E5C741B75.tif", "20585-ERSyto/IXMtest_A01_s2_w246FFAEE1-BEB6-4C81-913B-B979EC0C4BC3.tif", "20585-ERSytoBleed/IXMtest_A01_s2_w3A597237B-C3D7-43AE-8399-83E76DA1532D.tif"]], "Hoechst · ERSyto · ERSytoBleed"],
  ["idr0017, IN Cell", "A - 1(fld {1|2} wv <Cy3 - Cy3|DAPI - DAPI>).tif", "Cy3 · DAPI"],
  ["idr0035, ImageXpress", [
    ["Week1_150607_B02_s1_w107447158-AC76-4844-8431-E6A954BD1174.tif", "Week1_150607_B02_s1_w23FDB0AC4-EA74-4D33-A7D4-8FFC4C9ED7C8.tif", "Week1_150607_B02_s1_w429636E34-C663-4E49-84B5-3EA429CAB4CE.tif"],
    ["Week1_150607_B02_s2_w14AB22A28-7EF5-461A-8956-A7F6A013F412.tif", "Week1_150607_B02_s2_w261187024-FDFF-4974-A9AC-B09821E1F0B0.tif", "Week1_150607_B02_s2_w424B5B29B-1CEE-4A43-88C3-0A7389B25DE9.tif"]], "w1 · w2 · w4"],
    ["idr0045, a plane number that is another one in every cell", ["MoNoc.Cell01.Position_0.stack_0.<EGFP|iRFP>.Cam_Right_00008.tif", "MoNoc.Cell02.Position_0.stack_0.<EGFP|iRFP>.Cam_Right_00006.tif"], "EGFP · iRFP"],
  ["idr0068, light sheet", "tp^0000|0001^_c00<0|1|2>_a0000.tif", "c000 · c001 · c002"],
  ["idr0091, times of a mother machine", "20151204_switch6h_pos0_GL01_t^0001|0002^_c000<1|2|3>.tif", "c0001 · c0002 · c0003"],
  ["idr0097, plain colours", "SBS1_<red|yellow>_tile0{0|1}.tif", "red · yellow"],
  ["idr0097, one colour for each time", "{0h_green|3h_green}_tile0{0|1}.tif"],
  ["idr0097, a tile and its channels", "tile0{0|1}_c<0|1|2|3|4|5>.tif"],
  ["idr0103, channels split by Fiji", "R1-C<1|2>-JRFL_100mM_2DG_{100|400}ug_Chol_t1.tif", "C1 · C2"],
  ["idr0112, Columbus: numbers only", "002002-{1|2}-^001^~001|002~00<1|2|3>.tif", "001 · 002 · 003"],
  ["idr0133, Opera Phenix", "r02c02f0{1|2}p~01~-ch<1|2|3|4|5>sk^1^fk1fl1.tiff", "ch1 · ch2 · ch3 · ch4 · ch5"],
  ["idr0139, CellVoyager: the action changes with the channel", "1093711491_B02_T^0001^F00{1|2}L01<A01Z~01~C01|A02Z~01~C02|A03Z~01~C04|A04Z~01~C03>.tif", "C01 · C02 · C04 · C03"],
  ["S-BIAD2515, wells that look like channels", "C-02_F000{1|2}_T^0001|0002^_Z~0001~_C0<1|2|3|4>.tif", "C01 · C02 · C03 · C04"],
  ["S-BIAD3018, proteins of a figure", "figure 3g_Delta F508-CFTR{_ARF1-Q71L|}_<CFTR|HA|SNX27|+Merged>.TIF", "CFTR · HA · SNX27"],
  ["S-BIAD3275, the stain glued to the number of the field", "Cc{1|2}<DAPI|EdU|+merge>.tif", "DAPI · EdU"],
  ["S-BIAD3275, a marker with a number of its own", "Cneuron_ki{1|2}<DAPI|TUBB3>.tif", "DAPI · TUBB3"],
  // A folder for each image, with files called by nothing but what they show.
  ["S-BIAD1261, a folder for each slice (apart in the first run)", "2019.10.01/OGD/Hippo MMF 30 {1|2|3}/<dapi|pi>.tif", "dapi · pi"],
  ["S-BIAD746, a folder for each patient (apart in the first run)", ["Figure 1N-BC patient tumor samples/{#3 TNBC|#5 ER+|#6 TNBC}/<DAPI|EglN1|TOM20>.tif", "Figure 1N-BC patient tumor samples/#4 ER+/<DAPI |EglN1|TOM20>.tif"], "DAPI · EglN1 · TOM20"],
  ["S-BIAD2957, a folder for each animal (apart in the first run)", "{202502171301_Somatosensory_CBA-CAJ_P12_Mouse1|202502101247_Somatosensory_CBA-CAJ_P18_Mouse2}/<dapi|polyt>.png", "dapi · polyt"],
  ["S-BIAD473, a folder for each matrix, with sections of the same proteins (two colours in the first run)", ["Fig 5C/{Ecad Matri|Ecad noMatri|FN Matri}/<Actin|DAPI|Ecad|PAR3>.tif", "Fig 5C/{Ecad Matri|Ecad noMatri|FN Matri}/XZ PAR3.tif", "Fig 5C/FN Matri/FN Matri {RGB|XZ}.tif"], "Actin · DAPI · Ecad · PAR3"],
  // One colour, or none that the names tell.
  ["S-BIAD1498, stains of the sample and one channel", "channelhoechst_gfp_seq0001c1xy0{1|2}t^01|02|03^.tif", "c1"],
  ["S-BIAD634, images and masks of the same names", "{groundtruth|rawimages}/Ganglioneuroblastoma_{0|1|2}.tif"],
  ["S-BIAD2202, genotypes", ["Raw_4006_WT.tif", "Raw_4100_3xFG.tif"]],
  ["idr0018, sections of organs", "Cpa2-14_22-a{87|88|89|90}.tif"],
  ["idr0063, hours of meiosis at which other cells were filmed", "HET5WT1_t{0|1|2|3|4|5|6}.tif"],
  ["idr0045, frames that no letter counts", "Embryo1.EGFP.Cam_Right_0015{0|1}.tif"],
  ["idr0066, a line that carries a fluorescent protein", "{Reslice_VIPcre-tdTomato-ASLM-off-slice1088|Reslice_VIPcre-tdTomato-ASLM-on-slice1088|VIPcre-tdTomato-ASLM-off}.tif"],
  ["idr0073, samples of tissue", "kidney_0{3|4|5}_{1|2}.ome.tiff"],
  ["idr0099, times, one channel", "TP^0|1|2|3|4|5|6^_Ch0_Ill0_Ang1,2,3,4,5.tif", "Ch0"],
  ["idr0099, times, one channel called after its colour", "TP^0|1|2|3|4|5|6^_Chgreen_Ill0_Ang0,1,2.tif"],
  ["idr0108, parts of a recording in two dyes", "01_638i100_UVi50_Boosti150mW_x20_2C-A647-CF680_1_MMStack_Pos0{|_1|_2|_3}.ome.tif"],
  ["idr0111, wells and positions", "2019-07-29_10Amutants_{Migration2019-07-29_10Amutants_3minFrames_XY0001|Migration2019-07-29_10Amutants_3minFrames_XY0002|PreTiling2019-07-29_WellA1|PreTiling2019-07-29_WellA2}.ome.tiff"],
  ["idr0114, sections stained for one protein each", ["1032,1,head,CS19,47_CALB1.ome.tiff", "1032,1,head,CS19,47_CALB2.ome.tiff", "992,1,whole,CS19,65_KI67.ome.tiff"]],
  ["idr0118, images and their segmentation", "byn_sample{1|2}_{Raw_Images|Segmented_Dots|Segmented_Nuclei}.tif"],
  ["idr0146, two views of the same times", "{front|side}/t^00000|00001|00002^_s01.tif"],
  ["idr0147, volumes at several heights", "kidney1_D1_projections_height{1|2|3|4}.ome.tiff"],
  ["idr0154, two channels in one file", "CS16 CRABP2 {1|2}_c1+2.tif"],
];
/** What the names leave open: nothing is guessed. */
const UNDECIDED: Row[] = [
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
const UNSEEN: Row[] = [
  ["idr0008, MetaXpress", "Act1_Plate1-SP-P1_A01_s{1|2}_w<1|2|3|4>.TIF", "w1 · w2 · w3 · w4"],
  ["idr0033, ImageXpress in small letters", [
    ["1506fb051-c2ad-45db-8a52-674278937a31", "2e7e571af-8408-4d59-89ad-9141739170ac", "396a49edf-a2af-4b25-88bf-cc5e82097e69", "4aa25898c-cfcb-4930-9217-af6b79d8fd7d", "5e47a4e68-3442-42e2-b756-ef7e68abc332"].map(mark => `taoe005-u2os-72h-cp-a-au00044859_a01_s1_w${mark}.tif`),
    ["120ef055e-86ef-410f-9d7e-705f682cc370", "2feeb40bb-9b62-4b2e-a72b-ef2b4f3ee99d", "31db0aa69-6dd8-43e9-9160-a4997f7c7d59", "4a48b50ba-f7e8-4ef9-bffe-aea0d9f7d5f0", "58f4610c8-61a5-4717-b02d-e5d6a18a4e6f"].map(mark => `taoe005-u2os-72h-cp-a-au00044859_a01_s2_w${mark}.tif`)], "w1 · w2 · w3 · w4 · w5"],
  ["idr0093, CellVoyager", "001_B02_T^0001^F00{1|2}L01<A01Z~01~C01|A01Z~01~C03|A01Z~01~C05|A02Z~01~C02|A02Z~01~C04>.tif", "C01 · C03 · C05 · C02 · C04"],
  ["idr0123, the dye before the field", "<Cy5|a488|a594|a700|dapi|ir800|tmr>_00{1|2}.tif"],
  ["idr0160, Opera Phenix", "r02c02f01p~01|02~-ch<1|2|3|4|5>sk^1^fk1fl1.tiff", "ch1 · ch2 · ch3 · ch4 · ch5"],
  // One colour, or all of them in one file.
  ["idr0019, wells and fields", ["002002-{1|2|3}.tif", "002004-{7|8}.tif"]],
  ["idr0051, times of one channel", "embryo_dmso_2_new_17-00-44_p00_c00_t^0000|0001|0002^_reg_preview.tiff"],
  ["idr0075, animals at two magnifications", "{MBLipOverviewBee|MicroglomeruliBee}{1|2}.tif"],
  ["idr0079, an image and its segmentation", "056F63395C_8bit_lynEGFP{|_seg}.tif"],
  ["idr0085, the dyes of a file in its name", "Brain_two_channel_CMDiI_{HCSCellMask_pxl_xy_4.47|Lectin_pxl_xy_2.75}_pxl_z_2.58.tif"],
  ["idr0089, the dyes of a file in its name", "AC16_Rep1_8d24h_HNRNPC488_NUP594_0{1|2|3}_SIR_THR_ALN.tif"],
  ["idr0092, times", "Plate1_A01_{0h|24h|48h}.tiff"],
  ["idr0101, embryos and what was done with them", "embryo0{1|2}{|_hyb|_stain}.ome.tiff"],
  ["idr0106, the planes of each colour: that L[1] to L[3] are the colours only the description says", "Mosaic Image_Z[~00001|00002~]_L[{1|2|3}].ome.tiff"],
  ["idr0098, tomograms of the skin", "T000{3|4|5|6}.ome.tif"],
  ["idr0107, traces of a composite", "{Composite|Path1|Path2}.tif"],
  ["idr0113, places of an animal", "Image5D_bf3092_SPOT{1|2|5}.tif"],
  ["idr0115, cells", "160701-Nup107-cell-{1|2|3}-t6.tif"],
  ["idr0127, hours of treatment", "CI1374_patient_EP_{24h|48h}.ome.tiff"],
  ["idr0148, sections", "{1810-1-1_15317_week12|15317_week12_PAS|15335_week12_PAS}.tiff"],
  ["idr0156, an image and the regions drawn in it", "20180329_RI510_ESC_12_11_SIR_2C_ALN_THR_1{|_domains-ROIs|_overlap-ROIs|_subdomains-ROIs}.ome.tiff"],
];
/** The colours that it does not find in those studies: they stay fields of their own. */
const MISSED: Row[] = [
  ["idr0050, structures instead of dyes", "{Actin|Microtubules}_{1h_05|control_04}.tif"],
  ["idr0100, cells instead of dyes", "Sample{1|2}_{Axon|Nucleus|Oligodendrocyte|Ground_Truth}.tif"],
  ["idr0106, a folder for each labelled tissue", "{A549-mCherry|VEGFR3-Alexa546|alpha-SMA-FITC}/Mosaic Image_Z[~00001|00002~]_L[3].tiff"],
];
/** Names that makers of microscopes and tools document. */
/** Names of records of Zenodo that were drawn at random when the reading was written. The first run joined the folders called
 * after a size and the spheroids; what it left apart is noted, too. */
const DRAWN: Row[] = [
  ["Zenodo 13685286, MetaXpress", "Plate73 RAB10 HAP1_{B02|E04}_s{1|9}_<w1|w2|w3|w4>.TIF", "w1 · w2 · w3 · w4"],
  ["Zenodo 17917082, an antibody and DAPI", ["Abcam_ab110314_1in1000__<DAPI|ab>_Plate135 PC HAP1_C02_s1_.tif", "Synaptic Systems_494 005_1in500__<DAPI|ab>_Plate135 PC HAP1_C11_s5_.tif"], "DAPI · ab"],
  ["Zenodo 8371367, LAS X", "LLPS_FGDF_{wt|FGDF}XxrG1-wtx1.25xuMXx1h-{1|2}_z0_<ch00|ch01>.tif", "ch00 · ch01"],
  ["Zenodo 14043236, a film", "test/frame^0063|0064|0065^.tif"],
  ["Zenodo 14043236, films made by a model", "MICROTUBULE snr 7 density {high|low} t^000|001|002^ z0.tif"],
  ["Zenodo 22696913, a folder for each channel", "<ch0|ch1>/frame_^000000|000001|000002^.tif", "ch0 · ch1"],
  ["Zenodo 16790974, Cellomics", "c2ko_m1_{1|2}_Plate_R_p00_0_A04f00<d1|d3>.TIF", "d1 · d3"],
  ["Zenodo 18078231, counts in a row behind the shape of the data", "TZCYX_T5_Z10_C2_Z~00|01|02~_<C0|C1>_T^0|1|2^.ome.tif", "C0 · C1"],
  ["Zenodo 25549612, a word beside brightfield (apart in the first run)", "HM0{29|30}_<actin|brightfield|marker|nuclei>.tif", "actin · brightfield · marker · nuclei"],
  ["Zenodo 6795124, short for phase contrast (apart in the first run)", "LSM{1|2}_s01_<act1|cdc10|phase_contr>.tif", "act1 · cdc10 · phase_contr"],
  ["Zenodo 20704482, figures", "{Health|Periodontitis}_<DAPI|PAD4|+Merge>.tif", "DAPI · PAD4"],
  ["Zenodo 10400947, a Keyence microscope", "vm_<CH1|CH3|CH4|+Overlay>.tif", "CH1 · CH3 · CH4"],
  ["Zenodo 10400947, ZEN, a list with a channel that is not there", "20x1_<c0|c1|c2|+c0-3>x0-1388y0-1040.tif", "c0 · c1 · c2"],
  ["Zenodo 3985099, a letter and a number behind samples of many kinds (apart in the first run)", ["{3TG1A5|3TG2A6|4KI6B3R|4KI5B1R|TG2AR2|TG3AM2|2ki2Dc1|2ki5Dr2}_<C1|C2|C3>.tif", "TG3AL4_C2(2).tif"], "C1 · C2 · C3"],
  ["Zenodo 3985099, antibodies", "{4G14D1|SOD3A|VCP1DFITC}-<DAPI|CHAT|RBP1|RBP2>.tif", "DAPI · CHAT · RBP1 · RBP2"],
  ["Zenodo 5790253, NIS-Elements writes its counts on to the title (apart in the first run)", "mg_7dpi_gg-488_hoescht_nucleiz~001|002|003~<c1|c2>.tif", "c1 · c2"],
  ["Zenodo 5790253, a folder with the name of the image", "Figure 8A.tif/T^00001^<C01|C02>Z~001|002|003~.tif", "C01 · C02"],
  ["Zenodo 7962726", "MAX_04_mjt5-2_1.a_r1s{1|2}_<psmad|sox2|topro3>.tif", "psmad · sox2 · topro3"],
  ["Zenodo 8308244", "CET111_{CLB2|EFG1}Q670_SPIDER37_<DIC|CY5|DAPI>_01.tif", "DIC · CY5 · DAPI"],
  ["Zenodo 11238552, an IN Cell with transmitted light", "{B|C} - 02(fld {1|2} wv <Blue - FITC|TL-Brightfield - dsRed|UV - DAPI>).tif", "FITC · TL-Brightfield · DAPI"],
  ["Zenodo 19430837, a picture split into its colours (apart in the first run)", "MOUSE {1|2}/Merged_<RGB_Red|RGB_Green|RGB_Blue|+RGB>.tif", "Red · Green · Blue"],
  ["Zenodo 21333343, times in front of other counts (apart in the first run)", "cell_{4|5}/stack/Stack_t^0|1|2|3|4^_xy0_z0_c0.ome.tif"],
  ["Zenodo 16115947, folders called after a size (joined in the first run)", "partitioning/{250nm|300nm|350nm|400nm}/{0|1}.tiff"],
  ["Zenodo 16115947, folders called after a frequency (joined in the first run)", "{500nm|600nm|700nm|800nm}/variance_vs_frequency.png"],
  ["Zenodo 22045727, spheroids with an antibody each (joined in the first run)", ["Day {3|7} {actin|EdU|cadherin|p53} with scale.tif", "Day {3|7} cleaved casp with scale.tif", "Day {3|7} dapi only.tif", "Day 3_HIF only.tif", "EdU_monolayer_{dapi|EdU} only.tif"]],
  ["Zenodo 17136555, days, hours and minutes", "VID1416_A1_{1|2}_0{0|1}d{00|12}h00m.tif"],
  ["Zenodo 7635015, outlines", "{mito|nuc}Binary_20221022_s2_3t3dsRed_wt_DAPI_DNA647_{1|2}.tif_cell0.tif"],
  ["Zenodo 17176857, settings of two lasers", "90X_HILO_488_OD3_640narrow_OD0p8_3ms_{1|2}_MMStack_Pos{0|4}.ome.tif"],
  ["Zenodo 11200452, heights of a stack", "Image0408-3#225_z{0|4}-43_2023-12-28 (A,Radius20,Smoothing4).tif"],
  ["Zenodo 13149421, seconds", "{0s|9,4s|29,4s|12,6|36,4}.tif"],
  ["Zenodo 7634646, images of cells with several stains", "20221029_s2_3t3dsRed_wt_DAPI_DNA647_{1|2|3}.tif"],
];
/** Colours that are not found: these images stay apart. */
const LEFT: Row[] = [
  ["Zenodo 7229061, a protein and an antibody", "P15 {KO|WT}1 {CD31|MbTomato}.tif"],
  ["Zenodo 16992499, the light of a lamp behind an x", "10R_{x365_F5|x385_F4|x525_F5}_5000ms_24-07-23.tif"],
  ["Zenodo 25233833, the files of an Incucyte", "ScanData/2511/11/1141/1406/D3-{1|2}-{C2|Ph}.tif"],
  ["Zenodo 19337393, the colour at the end and in the middle", ["B2095-M4-VEC-1-1{|-DAPI|-Edu}.tif", "B2095-M4-Adamts7{|-DAPI|-Edu}-1-1.tif"]],
];

const DOCUMENTED: Row[] = [
  // github.com/ome/bio-formats-documentation, sphinx/formats/pattern-file.rst
  ["Bio-Formats pattern files", "test_Z~0|1~_C<0|1|2>.tif", "C0 · C1 · C2"],
  ["Bio-Formats pattern files, one file for each colour", "<red|green|blue>.tif", "red · green · blue"],
  // micro-manager.org/Micro-Manager_File_Formats
  ["Micro-Manager 1.4", "Pos{0|1}/img_^000000000|000000001^_<DAPI|Default>_~000|001~.tif", "DAPI · Default"],
  ["Micro-Manager 2", "img_channel00<0|1>_position00{0|1|2}_time^000000000^_z~000|001~.tif", "channel000 · channel001"],
  // imagej.net/ij/source/ij/plugin/ChannelSplitter.java: "C" + channel + "-" + title
  ["Fiji, Split Channels", "C<1|2>-WT_DAPI_GFP_0{1|2}.tif", "C1 · C2"],
  // github.com/CellProfiler/CellProfiler, modules/metadata.py and namesandtypes.py
  ["CellProfiler, MetaXpress", [["PLATE_A01_s1_w11C78E18A-356E-48EC-B204-3F4379DC43AB.tif", "PLATE_A01_s1_w2AB78E18A-356E-48EC-B204-3F4379DC43AB.tif"]], "w1 · w2"],
  ["CellProfiler, wells, sites and wavelengths", "P-12345_A01_s{1|2}_w<1|2>.tif", "w1 · w2"],
  // github.com/ome/bioformats, components/formats-gpl: CellVoyagerReader, CellomicsReader, InCellReader, BDReader
  ["CellVoyager", "W{1|2}F001T^0001^Z~01|02~C<1|2>.tif", "C1 · C2"],
  ["Cellomics", "MFGTMP_140602120001_A01f0{0|1}d<0|1|2>.tif", "d0 · d1 · d2"],
  ["IN Cell", "B - 02(fld 0{3|4} wv <UV - DAPI|Blue - FITC|Red - Cy5>).tif", "DAPI · FITC · Cy5"],
  ["BD Pathway", "<DAPI|GFP> - n00000{0|1}.tif", "DAPI · GFP"],
  // svi.nl/LeicaTiff and /RenamingTiffSeries
  ["Leica, as Huygens reads it", "sTCh_t^00|01^_z~000|001~_ch0<0|1>.tif", "ch00 · ch01"],
  // github.com/hmbotelho/htmrenamer, README
  ["htmrenamer", "plate--compound--10uM--W0001--P00{1|2}--T^0000^--Z~000~--C0<0|1>.ome.tif", "C00 · C01"],
  ["Leica Navigator, in the same place", "TileScan {1|2}_A1-1_t0_z~0|1~_ch0<0|1>.tif", "ch00 · ch01"],
  // zenodo.org/records/10627948: plates named after the number of their wells, colours, times, fields and planes
  ["Columbus, colours, times, fields and planes", "001002-{1|2}-^001|002^~001|002|003~00<1|2|3>.tif", "001 · 002 · 003"],
  // moleculardevices.com, MetaXpress 6: batch importing and exporting images
  ["ImageXpress, folders of times and planes", "TimePoint_^1|2^/ZStep_~1|2~/A01_s{1|2}_w<1|2>.TIF", "w1 · w2"],
  // bbbc.broadinstitute.org/BBBC006
  ["BBBC006, a folder for each plane", "BBBC006_v1_images_z_~00|01~/mcf-z-stacks-03212011_a01_s{1|2}_w<1|2>.tif", "w1 · w2"],
  // github.com/hammerlab/cytokit, python/pipeline/cytokit/io.py
  ["Keyence, tiles, planes and channels", "1_XY0{1|2}_0000{1|2}_Z~001|002~_CH<1|2|3|4>.tif", "CH1 · CH2 · CH3 · CH4"],
  // celltrackingchallenge.net, image data and naming conventions
  ["Cell Tracking Challenge", ["{01|02}/t^000|001|002^.tif", "{01_GT/TRA/man_track000|01_GT/TRA/man_track001}.tif"]],
];
/** Ordinary names of a laboratory. */
const ORDINARY: Row[] = [
  ["stain first", "<DAPI|Alexa488|Alexa 594>_{WT_1|WT_2|KO_1}.tif", "DAPI · Alexa488 · Alexa 594"],
  ["stain in the middle", "{WT|KO}_<DAPI|GFP>_1.tif", "DAPI · GFP"],
  ["stains at different places", [["GFP_A01.tif", "A01_DAPI.tif"], ["A02_GFP.tif", "A02_DAPI.tif"]]],
  ["two series of the same samples, written in two ways", ["WT_{1|2}_<DAPI|GFP>.tif", "<ch00|ch01> WT-{1|2}.tif"]],
  ["a word beside a dye is a colour", "slide{1|2}_<DAPI|CD3|FoxP3>_20x.tif", "DAPI · CD3 · FoxP3"],
  ["histone marks", "{WT|KO}_<DAPI|H3K4me1|H3K9me3>.tif", "DAPI · H3K4me1 · H3K9me3"],
  ["a folder for each image, with files called by their marker alone", "{WT|KO}_{1|2}/<DAPI|GFAP|Iba1>.tif", "DAPI · GFAP · Iba1"],
  ["one such folder", "WT_1/<DAPI|GFAP|Iba1>.tif", "DAPI · GFAP · Iba1"],
  ["such folders inside those of the conditions, with a merged picture", "{WT|KO}/{1|2}/<DAPI|p-ERK|ERK|+merge>.tif", "DAPI · p-ERK · ERK"],
  ["such folders, brightfield, and markers of two words", "{B02|B03|C02}/<BF|E-cadherin|HA tag|NOX>.tif", "BF · E-cadherin · HA tag · NOX"],
  ["such folders, a name with a blank at its end, and one that is also an animal", "{WT|KO}/<DAPI|GFAP |FISH>.tif", "DAPI · GFAP · FISH"],
  ["such folders of planes", "{WT|KO}/z~01|02~/<DAPI|Iba1>.tif", "DAPI · Iba1"],
  ["such folders, a second picture of one marker, and what was made of another", ["{WT|KO}/<DAPI|GFAP|Iba1>.tif", "{WT|KO}/{GFAP-2|Iba1 zoom|mask|overview}.tif"], "DAPI · GFAP · Iba1"],
  ["such folders, with a picture called like the folder", ["mouse A/<DAPI|GFAP>.tif", "mouse B/<DAPI|GFAP>.tif", "mouse A/mouse A.tif", "mouse B/mouse B.tif"], "DAPI · GFAP"],
  ["such folders, and a figure elsewhere", ["{WT|KO}/<DAPI|PI|+merge>.tif", "figure/{WT|KO|cortex|liver}.tif"], "DAPI · PI"],
  ["the nuclei beside the antibody", "対照{1|2}_<核|抗体>.tif", "核 · 抗体"],
  ["the same in English", "{ctrl|drug}{1|2}_<nuc|ab>.tif", "nuc · ab"],
  ["the same in one word more", "s{1|2}_<nuclei|antibody>.tif", "nuclei · antibody"],
  ["the same said in full", "s{1|2}_<核染色|二次抗体>.tif", "核染色 · 二次抗体"],
  ["the same in front", "<核|抗体>_{1|2}.tif", "核 · 抗体"],
  ["the nuclei said in short", "{対照|処理}_{1|2}_<核染|抗体>.tif", "核染 · 抗体"],
  ["what the antibody is against", "{対照|処理}_{1|2}_<核染色像|NPM1抗体>.tif", "核染色像 · NPM1抗体"],
  ["the first antibody and the second", "{WT|KO}{1|2}_<Nucleus|1st Ab|2nd Ab>.tif", "Nucleus · 1st Ab · 2nd Ab"],
  ["the same in Japanese", "p{1|2}_<核|1次抗体|2次抗体>.tif", "核 · 1次抗体 · 2次抗体"],
  ["the light and its name, as MetaXpress writes them", "A3 {NI|SARS} 488 phall 647 dapi {1|2}_<w1LED Cy5|w2LED GFP|w4LED Dapi>.TIF", "Cy5 · GFP · Dapi"],
  ["cells that express a protein, in two colours of which one is called like it", "{GFP|mCherry}_{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["the nuclei beside a protein that nobody knows", "{WT|KO}_{1|2}_<核|53BP1>.tif", "核 · 53BP1"],
  ["the same in a folder for each image", "{WT|KO}{1|2}/<核|抗体>.tif", "核 · 抗体"],
  ["the same with proteins", "{WT|KO}{1|2}/<核染色|GFAP|Iba1>.tif", "核染色 · GFAP · Iba1"],
  ["nuclei beside drawings", "s{1|2}_{Nucleus|Axon|Ground_Truth}.tif"],
  ["nuclei of two treatments", "nuclei_{ab|drug}.tif"],
  ["antibodies that were tried", "{antibody|control}_{1|2}.tif"],
  ["antibodies by themselves", "{抗体|二次抗体}_{1|2}.tif"],
  ["structures at positions", "cell_<nuclei|actin>-pos{1|2}.tif", "nuclei · actin"],
  ["a protein that is written like a position", "A0{1|2}_<DAPI|p53>.tif", "DAPI · p53"],
  ["Greek letters", "WT_{1|2}_<DAPI|γH2AX>.tif", "DAPI · γH2AX"],
  ["Japanese", "{対照|処理}_1_<DAPI|アクチン>.tif", "DAPI · アクチン"],
  ["Japanese, repeats and images", "{対照|処理}_{1回目|2回目}_{01|02}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["Japanese, written on to the stain", "{対照|処理}<DAPI|GFP>_{1|2}.tif", "DAPI · GFP"],
  ["conditions and stains in capitals, written in one piece", "{WT|KO}<DAPI|GFP>{1|2}.tif", "DAPI · GFP"],
  ["circled digits, and the stains of the right and the left", "{①|②}{右|左}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["laser lines", "cell{1|2}_<405|488|561>.tif", "405 · 488 · 561"],
  ["laser lines with their unit", "cell{1|2}_<405nm|488nm|550nm>.tif", "405 · 488 · 550"],
  ["laser lines numbered in their order", "cell{1|2}_<1_405|2_488|3_561>.tif", "405 · 488 · 561"],
  ["laser lines written on to their count", "exp1_<w1405|w2488|w3561>_s{1|2}.TIF", "w1405 · w2488 · w3561"],
  ["a stain and its laser line in one word", "A01_<DAPI-405|GFP-488>.tif", "DAPI · GFP"],
  ["a stain and its laser line apart", "A0{1|2}_<DAPI_405|GFP_488>.tif", "DAPI · GFP"],
  ["dyes with a number of their own", "A0{1|2}_<Hoechst 33342|Alexa 488>.tif", "Hoechst 33342 · Alexa 488"],
  ["MetaMorph, a field without all of its colours", ["A01_<w1DAPI|w2GFP>.tif", "A02_w1DAPI.tif"], "DAPI · GFP"],
  ["MetaMorph, without the first colour", "A0{1|2}_<w2GFP|w3Cy5>.tif", "GFP · Cy5"],
  ["channels in words", "WT_{1|2}_Channel <1|2>.tif", "Channel 1 · Channel 2"],
  ["light and fluorescence", "ecoli_{1|2}_<phase|fluo>.tif", "phase · fluo"],
  ["doses with a point, behind a dye", [["Cy5-5uM-z0.tif", "DAPI-5uM-z0.tif"], ["Cy5-0.5uM-z0.tif"]], "Cy5 · DAPI"],
  ["the exposure goes with the stain", "A0{1|2}_<DAPI_50ms|GFP_200ms>.tif", "DAPI · GFP"],
  ["excitation and emission", "cell{1|2}_<ex405em450|ex488em525>.tif", "ex405 · ex488"],
  ["the stains of the sample and a count of channels", "WT_DAPI_GFP_{01|02}_c<1|2>.tif", "c1 · c2"],
  ["conditions in folders", "{WT|KO}/01_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["numbered folders of stains", "<1_DAPI|2_GFP>/s{1|2}.tif", "DAPI · GFP"],
  ["a merged picture beside its colours", "{ctrl|dox}_1_<c1|c2|+c1-2>.tif", "c1 · c2"],
  ["a picture named after all colours", "cell_{1|2}_<c1|c2|c3|+c1-3>.tif", "c1 · c2 · c3"],
  ["a picture named after two of them", "jw-1h 1_<c1|c5|+(c1+c5)>.TIF", "c1 · c5"],
  ["Keyence, and what it lays over each other", "Image_XY0{1|2}_<CH1|CH2|CH3|+Overlay>.tif", "CH1 · CH2 · CH3"],
  ["a folder for each stain, and one of merged pictures", "<DAPI|GFP|+merge>/A0{1|2}.tif", "DAPI · GFP"],
  ["a file without a colour beside a field", [["A01_DAPI.tif", "A01_GFP.tif"], ["A01.tif"], ["A02_DAPI.tif", "A02_GFP.tif"]]],
  ["a mask beside a field", [["A01_DAPI.tif", "A01_GFP.tif"], ["A01_mask.tif"], ["A02_DAPI.tif", "A02_GFP.tif"], ["A02_mask.tif"]]],
  // Heights and times
  ["a Z stack", "cell 1_z~01|02|03~.tif"],
  ["a Z stack in a folder of its own", "cell{1|2}/z~1|2|3|4|5~.tif"],
  ["a Z stack of two colours, counted from 0", "WT_{1|2}_z~0|1|2~_ch0<0|1>.tif", "ch00 · ch01"],
  ["planes of one channel", "cell_z~1|2|3~_c1.tif", "c1"],
  ["a folder for each plane", "cell{1|2}/z~01|02~/<DAPI|GFP>.tif", "DAPI · GFP"],
  ["a time series of two stains", "pos{1|2}_t^001|002|003^_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["times in a word", "cell{1|2}_time_^1|2|3^.png"],
  ["times and planes in words", "embryo 1 time point ^1|2^ z plane ~1|2~.tif"],
  ["MetaMorph, sites and times", "exp1_<w1DAPI|w2GFP>_s{1|2}_t^1|2^.TIF", "DAPI · GFP"],
  ["frames of a film", "film{1|2}_frame^0001|0002|0010^.png"],
  ["a time series that lacks some", "cell_t^01|02|03|05|06|07|08|09|10|11|12^.tif"],
  ["Japanese, with planes", "{対照|処理}_1_z~01|02~_<DAPI|アクチン>.tif", "DAPI · アクチン"],
  ["what is laid over each other in every plane", "WT_z~01|02~_<DAPI|GFP|+merge>.tif", "DAPI · GFP"],
  // What looks like one, and may be another sample.
  ["times", "cell_t{1|2|3}.tif"],
  ["hours at which dishes were fixed", "WT_t{0|6|24}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["amounts", ["cell_z{5um|10um}.tif", "WT_t{0h|24h}.tif"]],
  ["tumours", "T{1|2|3}_<DAPI|CD3>.tif", "DAPI · CD3"],
  ["tumours and normal tissues", "patient_{T01|T02|N01|N02}_<DAPI|CD3>.tif", "DAPI · CD3"],
  ["patients", "T00{1|2|3}_<DAPI|CD3>.tif", "DAPI · CD3"],
  ["slices of a tissue", "slice0{1|2|3}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["zones of a tissue", "liver_Z{1|2|3}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["cell lines", "{NIH3T3|T47D|T24|T84|4T1}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["a protein with a number", "{WT|KO}_<DAPI|TP53>.tif", "DAPI · TP53"],
  ["sizes of a voxel", "Brain_pxl_z_{1.72|2.58}.tif"],
  ["second images", "cell_{T1-1|T1-2|T2-1|T2-2}.tif"],
  ["samples in the folder of a dye, one of them a control", "{day1|day2}/{DAPI|control|drug}.tif"],
  ["places in the folder of a dye, counted from the first", "{WT|KO}/{DAPI|cortex1|cortex2}.tif"],
  ["places in the folder of a dye, one in each", ["WT/{DAPI|cortex1}.tif", "KO/{DAPI|cortex2}.tif"]],
  ["panels, cells, a channel and signs in the folder of a dye", "{WT|KO}/{DAPI|A|B|C2|cells|mouseA|mouseB|field|細胞|GFAP+|GFAP-}.tif"],
  ["a word that stands beside a dye in some folders only", ["{WT|KO}/{DAPI|PI}.tif", "KD/PI.tif"]],
  ["a word of two pieces beside a dye, once only", "WT/{DAPI|left cortex|HA tag}.tif"],
  ["a word beside a protein, which may be the sample", "{1|2}/{GFP|KRAS}.tif"],
  // Different fields, conditions and positions are never joined.
  ["numbers", ["WT_{1|2|3}.tif", "KO_1.tif"]],
  ["conditions", ["control.tif", "treated.tif"]],
  ["conditions of one stain", "{control|treated}_GFP.tif"],
  ["a construct and its control", "{GFP|KRAS}_{1|2}.tif"],
  ["wells", "exp_{B|C}0{2|3}.tif"],
  ["rows and columns", "r0{1|2}c0{1|2}.tif"],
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
  ["wells of several rows", "LC3_{A01|A02|C01}.tif"],
  ["wells or controls, and nothing else in the name", "C0{1|2|3}.tif"],
  ["wells of two plates in folders", "plate{1|2}/C{1|2}.tif"],
  ["controls whose images are not as many", ["C1_0{1|2|3}.tif", "C2_0{1|2}.tif"]],
  ["controls in folders whose images are not as many", ["C1/0{1|2|3}.tif", "C2/0{1|2}.tif"]],
  ["two letters that could each count channels", "C{1|2}_w{1|2}_02.tif"],
  ["some cells counted by a letter", "cell_c{11|13|15}.tif"],
  ["counts that do not begin with the first", "cell_c{2|3}.tif"],
  ["cells counted by a letter", `cell_c{${Array.from({length: 24}, (_, index) => index + 1).join("|")}}.tif`],
  ["a channel and its dye", "A0{1|2}_<ch00_DAPI|ch01_FITC>.tif", "DAPI · FITC"],
  ["a channel and its protein", "A0{1|2}_<ch00_GFP|ch01_mCherry>.tif", "GFP · mCherry"],
  ["channels and brightfield", "A0{1|2}_<ch00|ch01|BF>.tif", "ch00 · ch01 · BF"],
  ["a filter and its dye", "A0{1|2}_<UV-DAPI|Blue-FITC>.tif", "DAPI · FITC"],
  ["a wave and a name that nobody knows", "A0{1|2}_<w1KRAS|w2LC3>.tif", "KRAS · LC3"],
  ["a sign on the condition", "Dox{-|+}_{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["genotypes", "{-_-|+_-|+_+}_{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["sorted cells in stains of their own", "{GFP+|GFP-}_{1|2}_<DAPI|Cy5>.tif", "DAPI · Cy5"],
  ["a positive and a negative control beside a dye", "<DAPI|GFP>_{pos|neg}_{1|2}.tif", "DAPI · GFP"],
  ["positions, and no positive cells", "<GFP|RFP>_pos{1|2}.tif", "GFP · RFP"],
  ["letters of full width", "\uff57\uff54\uff3f\uff10{\uff11|\uff12}\uff3f<\uff43\uff48\uff10\uff10|\uff43\uff48\uff10\uff11>.tif", "\uff43\uff48\uff10\uff10 · \uff43\uff48\uff10\uff11"],
  ["several experiments, each with its colours", "Ex{1|2}_{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["exposures that go with the colours", "{1|2}_<DAPI_50ms|GFP_200ms>.tif"],
  ["cells called p53 and p21, also in brightfield", "<BF|GFP>_{p53|p21}_{1|2}.tif", "BF · GFP"],
  ["wells of row C in several stains", "{C01|C02|C03}_f0{1|2}_z~0|1|2~_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["six channels that a program counts from 0", "{WT|KO}_<c0|c1|c2|c3|c4|c5>.tif", "c0 · c1 · c2 · c3 · c4 · c5"],
  ["dyes with a number that is no laser line", "WT_{1|2}_<DAPI|BODIPY 493|SYTO 13>.tif", "DAPI · BODIPY 493 · SYTO 13"],
  ["a wave behind the well", "{A01|A02}_<w1|w2>.tif", "w1 · w2"],
  ["a wave written on to the site", "exp_A01s{1|2}<w1|w2>.tif", "w1 · w2"],
  ["a channel in front of the lens", "HeLa_{1|2}_<c1|c2>_20x.tif", "c1 · c2"],
  ["the colours of a screen", "HeLa_1_<r|g|b>.tif", "r · g · b"],
  ["an identifier for each field", "{64FBEEF7-F77C-4892-86F5-72D0160D4FB2|2CA7BDF3-1425-4AE6-8E57-9C004D6F7FF2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["an identifier for each field, a folder for each stain", "<DAPI|GFP>/{64FBEEF7-F77C-4892-86F5-72D0160D4FB2|2CA7BDF3-1425-4AE6-8E57-9C004D6F7FF2}.tif", "DAPI · GFP"],
  ["rows and columns without zeros", "r{2|3}c{3|4}f1_<GFP|mCherry>.tif", "GFP · mCherry"],
  ["a site and its heights", "A01_s{1|2}_z~1|2|3~.tif"],
  ["MetaXpress, one time and several heights", "TimePoint_^1^/ZStep_~1|2~/A01_s1_<w1|w2>.TIF", "w1 · w2"],
  ["times in capitals behind a position", "exp_XY0{1|2}_T^01|02|03^_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["times in capitals of four digits", "exp_T^0001|0002^_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["a long film", "WT_t^0|1|2|3|4|5|6|7|8|9|10|11^.tif"],
  ["a folder for each stain and one for spoilt files", [["20585-Hoechst/A01_s1_w1.tif", "20585-ERSyto/A01_s1_w2.tif"], ["20585-Hoechst/A01_s2_w1.tif", "20585-ERSyto/A01_s2_w2.tif"], ["corrupted-files/A02_s1_w1.tif", "corrupted-files/A02_s1_w2.tif"]]],
  ["a channel behind its dye", "A0{1|2}_<DAPI_ch00|FITC_ch01>.tif", "DAPI · FITC"],
  ["a channel and a name that nobody knows", "A0{1|2}_<ch00_KRAS|ch01_LC3>.tif", "KRAS · LC3"],
  ["numbers that a dye may have in its name", "{WT|KO}_<DAPI|Cy3|Cy5>_{3|4|5|6}.tif", "DAPI · Cy3 · Cy5"],
  ["numbers that a dye may have in its name, twelve images", "<syto|DAPI>_{1|2|3|4|5|6|7|8|9|10|11|12|13}.tif", "syto · DAPI"],
  ["dyes that have a number", "{WT|KO}_<Hoechst 33342|SYTO 13|Alexa 488|Cy5-5|TO-PRO-3>_{1|2}.tif", "Hoechst 33342 · SYTO 13 · Alexa 488 · Cy5-5 · TO-PRO-3"],
  ["markers of many pieces in folders of conditions", "{WT|KO}/<DAPI|E-cadherin|H3K4me3|ZO-1|IL-6>_{1|2}.tif", "DAPI · E-cadherin · H3K4me3 · ZO-1 · IL-6"],
  ["a stain in front of the condition", "<DAPI|Actin|α-tubulin|NCL>_{WT|KO}_{1|2}.tif", "DAPI · Actin · α-tubulin · NCL"],
  ["a marker called like a map", "{WT|KO}_{1|2}_<DAPI|MAP2|NeuN>.tif", "DAPI · MAP2 · NeuN"],
  ["phases of the cell beside a merged picture", "<CH1|CH2|+Overlay>_{G1|G2|S}_{1|2}.tif", "CH1 · CH2"],
  ["a marker called like a site, and controls", "<DAPI|S6|LC3>_{C1|C2}_XY01.tif", "DAPI · S6 · LC3"],
  ["a colour and what it shows", "A0{1|2|3}_<green_nuclei|red_actin>.tif", "nuclei · actin"],
];

/** Samples that are called like a colour, as an independent review tried them. Two parts of a name that could both be the
 * colour leave the files apart, unless one of them is plainly the channel; what is told apart keeps its names. */
const SAMPLES: Row[] = [
  ["a protein expressed and stained", "{EV|GFP}_{1|2}_<DAPI|GFP|RFP>.tif", "DAPI · GFP · RFP"],
  ["a knock-out of the protein stained", "{WT|NCL-KO|NCL KD}_{1|2}_<DAPI|NCL>.tif", "DAPI · NCL"],
  ["siRNA against the protein stained", "{siCtrl|siNCL}_{1|2}_<DAPI|NCL|UBF>.tif", "DAPI · NCL · UBF"],
  ["lines that carry a protein", "{H2B-GFP|H2B-RFP}_{1|2}_<DAPI|GFP|RFP>.tif", "DAPI · GFP · RFP"],
  ["controls stained", "{C1|C2}-{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["controls stained, the second image of each counted behind them", "{c1|c1-2|c2|c2-2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["controls stained, the stain behind its count", "{C1|C2|C3}-{1|2}_<w1DAPI|w2GFP>.tif", "DAPI · GFP"],
  ["controls, and channels as Leica writes them", "{C1|C2}-{1|2}-<ch00|ch01>.tif", "ch00 · ch01"],
  ["lines, and channels as Leica writes them", "{GFP|mCherry}_{01|02}_<ch00|ch01>.tif", "ch00 · ch01"],
  ["conditions in folders called like a stain", "{HeLa GFP|HeLa mCherry}/{01|02}_<BF|fluo>.tif", "BF · fluo"],
  ["lines in folders that hold a folder for each image", "{GFP|mCherry}/{1|2}/<DAPI|LC3>.tif", "DAPI · LC3"],
  ["animals numbered like laser lines, in folders that hold a folder for each image", "{350|470}/{1|2}/<DAPI|LC3>.tif", "DAPI · LC3"],
  ["stains in folders that hold a folder for each condition, and a merged picture there", ["<DAPI|GFP>/{WT|KO}/{1|2}.tif", "GFP/WT/DAPI_GFP_merge.tif"], "DAPI · GFP"],
  ["two stains and a picture named after both", "<GFP|RFP|+GFP-RFP>.tif", "GFP · RFP"],
  // Proteins beside a part that holds a dye say what the cells express.
  ["every sample with every stain", "{GFP|RFP}_<DAPI|GFP|RFP>_1.tif", "DAPI · GFP · RFP"],
  ["lines and their stains", "{GFP|mCherry}_{01|02}_<DAPI|p65>.tif", "DAPI · p65"],
  ["lines and a stain written like a position", "{GFP|mCherry}_1_<DAPI|S6>.tif", "DAPI · S6"],
  ["lines and a histone mark", "{GFP|mCherry}_<DAPI|H3K4me1>.tif", "DAPI · H3K4me1"],
  ["lines in folders, and their stains", "{GFP|mCherry}/<DAPI|IL-1a>_0{1|2}.tif", "DAPI · IL-1a"],
  ["lines in folders, and their stains, one image each", "{GFP|mCherry}/<DAPI|LC3>.tif", "DAPI · LC3"],
  ["the merged pictures of two samples beside their stains", "{GFP|RFP}_{1|2}_<DAPI|LC3|+merge>.tif", "DAPI · LC3"],
  // Either part could be the colour.
  ["single-stain controls", "{DAPI|GFP|RFP}_{DAPI|GFP|RFP}_1.tif"],
  ["single-stain controls and laser lines", "{DAPI|GFP}_{405|488}_{1|2}.tif"],
  ["lines in transmitted light", "{GFP|mCherry}_{01|02}_{BF|GFP}.tif"],
  ["animals in folders, numbered like laser lines", "{350|470}/{DAPI|LC3}.tif"],
  ["stains that a title lists", "DAPI-GFP-RFP_A01_{GFP|RFP}.tif"],
  ["lines and their structures", "{GFP|mCherry}_{01|02}_{nuclei|actin}.tif"],
  ["lines and a letter", "{GFP|mCherry}_{01|02}_c{1|2}.tif"],
  ["a letter as Fiji writes it, and lines", "C{1|2}-{GFP|mCherry}_{01|02}.tif"],
  ["lines in folders, and a letter", "{GFP|mCherry}/{01|02}_c{1|2}.tif"],
  ["wells of two lines", "w{1|2}_{GFP|RFP}_{01|02}.tif"],
  ["two letters", "{c1|c2}_{C2|C3}.tif"],
  // One of the parts stays the same: it may be the colour, and the part that changes the sample.
  ["controls in one stain", "C{1|2}-Cy5.tif"],
  ["wells in one stain, with its laser line", "DAPI-405 W{1|3}.tif"],
  ["samples in one stain", "{GFP|RFP}_{1|2}_DAPI.tif"],
  ["samples in one structure", "{GFP|RFP}_{1|2}_actin.tif"],
  ["the merged pictures of two samples", "{GFP|RFP}_{1|2}_merge.tif"],
  // A number belongs to the word it counts, and a folder is a colour only by its whole name.
  ["slides of one stain each", "{slide 1 GFP|slide 2 RFP}/0{1|2}.tif"],
  ["slides of one stain each, in the file names", "{slide 1 GFP|slide 2 RFP}_0{1|2}.tif"],
  ["experiments of one stain each", "{exp 5 GFP|exp 6 mCherry}/img{1|2}.tif"],
  ["animals of one stain each", "{mouse 1 DAPI|mouse 2 GFP}/0{1|2}.tif"],
  ["cell lines in folders, with a space", "{HeLa GFP|HeLa mCherry}/img{1|2}.tif"],
  ["constructs in folders", "{H2B-GFP|H2B-RFP|pEGFP}/img{1|2}.tif"],
  ["animals numbered like laser lines, and their stains, in folders", "{350_DAPI|350_p62|470_DAPI|470_p62}/s{1|2}.tif"],
  ["stains counted in folders", "{DAPI 001|DAPI 002|GFP 001|GFP 002}/{A|B}.tif"],
  ["cells sorted by a protein", "{GFP+|GFP-}/img{1|2}_{IL-1a|IL-1b}.tif"],
  // Four images may be what is left of a larger set.
  ["images numbered by chance in the order of their stains", ["s1_1_DAPI.tif", "s1_2_GFP.tif", "s2_1_DAPI.tif", "s2_2_GFP.tif"]],
  ["numbers with a sign", "{1|-1}_{A01|A02}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["a channel and a protein, once", "A01_{ch00_GFP|ch01_mCherry}.tif"],
  ["tumours behind the stain of the sections", "HE_T00{1|2}.tif"],
  ["tumours, their images counted and exported by LAS X", "exp_T0{1|2}_Pos0{1|2}_<ch00|ch01>.tif", "ch00 · ch01"],
  ["patients and their tumours", "Patient{1|2}_T0{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["zones of a tissue at several times", "HeLa_Z{1|2|3}_t^01|02^_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["zones of a tissue and their planes", "HE_Z{1|2|3|4|5}_XY01_z~1|2|3|4|5~.tif"],
  ["cells called like a protein in folders of stains with a title", "{DAPI IF|IL-1a IF}/{GFP|RFP}_XY0{1|2}.tif"],
  ["folders that only read like the dye CF 021 without their hyphens", "C-f02-_{1|2}/<blue|green>.tif", "blue · green"],
  ["cells called like a colour in a folder of merged pictures", ["HE CH{1|2}/{green|red}_1.tif", "HE Overlay/{green|red}_1.tif"]],
  ["images that are left of a larger set, each with a number of its own", ["NCL KD DAPI (1).tif", "NCL KD E-cadherin (2).tif", "NCL KD ZO-1 (2).tif"]],
  ["cells called like a protein, each folder with its merged pictures", "{GFP|RFP}/cell{1|2}{|_merge}.tif"],
  ["conditions called like structures, each folder with one colour and its merged pictures", ["Actin/cell{1|2}-{GFP|merge}.tif", "Lamin/cell{1|2}-{DAPI|merge}.tif"]],
  ["cell lines in a folder of DAPI images", "DAPI_HeLa/H2B-{GFP|RFP}.tif"],
  ["controls in a folder of DAPI images", "DAPI_HeLa/{C1|C2}.tif"],
  ["cells that have a protein, by a plus", "{RFP+|GFP+}_{1|2}.tif"],
  ["cells that have it not, by a minus", "{RFP-|GFP-}_{1|2}.tif"],
  ["cells sorted by a marker", ["{CD4+|CD8+}_{1|2}.tif", "{Ki67-|Ki67+}_x{1|2}.tif"]],
  ["a sign in brackets, or in front", ["{GFP(+)|RFP(+)}_{1|2}.tif", "{+GFP|+RFP}_x{1|2}.tif"]],
  ["a sign as a word", ["{GFP|RFP}pos_{1|2}.tif", "x_{GFP|RFP}_{pos|neg}_{1|2}.tif", "{CD4|CD8}neg {1|2}.tif"]],
  ["a sign in Japanese", ["{GFP|RFP}陽性_{1|2}.tif", "{GFP|RFP}_陰性_x{1|2}.tif"]],
  ["with and without a treatment, by a sign alone", ["Dox_1_GFP.tif", "Dox-_1_DAPI.tif"]],
  ["Zenodo 15050478, two ways to stain with a dose in one", ["IsolatedNucleiNucBlue_00{1|2|3|4}.tif", "IsolatedNuclei_PI_100nM_A4GFP_00{1|2|3|4}.tif"]],
  ["a stain and the hours of another one", "WT_{DAPI|GFP 24h}_{1|2}.tif"],
  ["a word beside a dye in some fields only", ["Nuclei_NucBlue_00{1|2|3|4}.tif", "Nuclei_PI_00{2|3|4|5|6}.tif"]],
  ["a word that is set apart in another way than the dye", "Nuclei{NucBlue|_PI}_00{1|2|3}.tif"],
  ["segments of a spine", "rat{1|2}_C{1|2|3|4|5|6|7}.tif"],
  ["chambers of a slide", "slide1_c{1|2|3|4|5|6|7|8}.tif"],
  ["a row of wells on two plates", "plate{1|2}_C{01|02|03|04|05|06|07|08|09|10|11|12}.tif"],
  ["clones with two digits", "{WT|KO}_c{01|02|03}.tif"],
  ["wells of a row that goes on", "plate_C{01|02|03|04|05|06}.tif"],
  ["wells of a row that begins later", "plate_C{03|04}.tif"],
  ["wells beside those of another row, written in another way", ["plate_C{01|02}.tif", "B{01|02}_x_{1|2}.tif"]],
  ["wells that other names call so", ["x_C{01|02}.tif", "C{01|02}_f{1|2}_DAPI.tif"]],
  ["rows and columns", "plate_r02-C{01|02|03}.tif"],
  ["experiments, each with a colour", ["Ex1_GFP_{1|2}.tif", "Ex2_RFP_{1|2}.tif"]],
  ["experiments as folders", ["Ex1/GFP_{1|2}.tif", "Ex2/RFP_{1|2}.tif"]],
  ["embryos", ["Em1_DAPI_{1|2}.tif", "Em2_GFP_{1|2}.tif"]],
  ["wells of row C, their planes in a stain", "{C01|C02|C03}_f0{1|2}_z~0|1|2~.tif"],
  ["weeks", "mouse{A|B}_{w1|w2}.tif"],
  ["a section with another stain", "mouse{1|2}_{HE|DAPI|IHC}.tif"],
  ["plants under a light", "{Blue|Red}_light_{1|2}.tif"],
  ["lines that carry a protein, all words set apart alike", "{GFP|RFP}_line_{1|2}.tif"],
  ["red cells and green cells", "{Red|Green} cells_{1|2}.tif"],
  ["red cells and green cells, all words set apart alike", "{Red|Green}_cells_{1|2}.tif"],
  ["mice that carry a protein", "{GFP|RFP}_mice_{1|2}.tif"],
  ["mice that carry a protein, stained", "{GFP|RFP}_mice_{1|2}_<DAPI|GFP>.tif", "DAPI · GFP"],
  ["folders of lines called like a stain, with channels and a merged picture", "{DAPI|GFP|RFP}/<CH1|CH2|+Overlay>.tif", "CH1 · CH2"],
  ["samples in the names of files whose folders are the stains", ["DAPI/GFP__{1|2}.tif", "S6/{GFP|RFP}__1.tif", "pS6/RFP__{1|2}.tif"]],
  ["controls stained with an antibody and its dye", "NCL-Alexa488_{c1|c2}.tif"],
  ["a protein in the cells and as the colour, once each", "{GFP_GFP|RFP_RFP}_{1|2}.tif"],
];


const sorted = (value: Iterable<string>) => [...value].sort();
/** A plan as the patterns write it. */
const asExpected = ({fields = []}: ReturnType<typeof planOf>): ExpectedField[] => fields.filter(({files}) => files.length > 1).map(({files, overlays = []}) => ({files: files.map(({path, z, t}) => ({path, ...(z === undefined ? {} : {z: z!}), ...(t === undefined ? {} : {t: t!})})), overlays}));
const inOrder = (value: ExpectedField[]) => value.map(({files, overlays}) => ({files: files.toSorted((a, b) => a.path < b.path ? -1 : 1), overlays: sorted(overlays)})).sort((a, b) => a.files[0].path < b.files[0].path ? -1 : 1);

describe("which files are one field", () => {
  for (const [title, table] of [["public studies", STUDIES], ["studies kept aside", UNSEEN], ["studies kept aside whose colours are not found", MISSED], ["what the names leave open", UNDECIDED], ["names drawn at random", DRAWN], ["names drawn at random whose colours are not found", LEFT], ["documented names", DOCUMENTED], ["ordinary names", ORDINARY], ["samples called like a colour", SAMPLES]] as const) {
    it.each(table.map(([source, names, colours]) => ({source, names, colours})))(`${title}: $source`, ({names, colours}) => {
      // A file alone is a field by itself: the plan may name it for its colour, and says no more of it.
      const expected = listed(names).filter(({files}) => files.length > 1), all = paths(names), plan = planOf(all);
      expect(inOrder(asExpected(plan))).toEqual(inOrder(expected));
      if (colours) expect([...new Set(plan.fields!.find(({files}) => files.length > 1)!.files.map(({colour}) => colour))].join(" · ")).toBe(colours);
      for (const {files, ...field} of plan.fields!) if (files.length < 2) expect({...field, ...files[0], stain: ""}).toEqual({path: files[0].path, colour: expect.any(String), stain: ""});
      // The order in which files are chosen says nothing.
      expect(inOrder(asExpected(planOf(all.toReversed())))).toEqual(inOrder(expected));
    });
  }
});

describe("what a plan says", () => {
  const plan = (...names: string[]) => planOf(names).fields!;
  it("names a field after what its files have in common, and a colour as it is written", () => {
    expect(plan(...paths("exp 1/WT_{1|2}_z~01|02~_<DAPI|Cy3|+merge>.tif"))[0]).toEqual({name: "WT_1", files: [
      {path: "exp 1/WT_1_z01_DAPI.tif", colour: "DAPI", stain: "DAPI", z: 1}, {path: "exp 1/WT_1_z02_DAPI.tif", colour: "DAPI", stain: "DAPI", z: 2},
      // A filter says nothing about what was stained.
      {path: "exp 1/WT_1_z01_Cy3.tif", colour: "Cy3", z: 1}, {path: "exp 1/WT_1_z02_Cy3.tif", colour: "Cy3", z: 2}], overlays: ["exp 1/WT_1_z01_merge.tif", "exp 1/WT_1_z02_merge.tif"]});
    const names = (pattern: Names) => plan(...paths(pattern)).map(({name}) => name);
    expect(names("B - 02(fld 0{3|4} wv <UV - DAPI|Blue - FITC>).tif")).toEqual(["B - 02(fld 03)", "B - 02(fld 04)"]);
    expect(names("A1--W00001--P0000{1|2}--Z~00000~--T^00000|00001^--<Cy3|eGFP>.tif")).toEqual(["A1--W00001--P00001", "A1--W00001--P00002"]);
    expect(names("{-1|1}_A01_<DAPI|GFP>.tif")).toEqual(["-1_A01", "1_A01"]);
    expect(names("TimePoint_^1|2^/ZStep_~1|2~/A01_s1_w<1|2>.TIF")).toEqual(["A01_s1"]);
    // Signs belong to the word they stand at.
    expect(names("{Dox-|-Dox|-_-_1|--_1|+_-_1}_<DAPI|GFP>.tif")).toEqual(["Dox-", "-Dox", "-_-_1", "--_1", "+_-_1"]);
    expect(names("WT - <DAPI|GFP>.tif")).toEqual(["WT"]);
    expect(names("--W00001--P00001--<dapi|pm-647>.tif")).toEqual(["W00001--P00001"]);
    // Nothing in common but the colours.
    expect(names("<DAPI|GFP>.tif")).toEqual([null]);
    expect(names("WT/<DAPI|GFP>.tif")).toEqual(["WT"]);
  });
  it("names only pictures that may lie in several files: no previews, tables or whole files of a microscope", () => {
    const field = paths("A01_<DAPI|GFP>.tif");
    expect(plan(...field, "A01.txt", "A01_GFP.csv", "A01_DAPI.xml", "Thumbs.db", "._A01_DAPI.tif", "A01_RFP", "Thumbnails/A01_GFP.tif", "A01_DAPI_thumb.png")).toEqual(plan(...field));
    // Control 1 and well 1, with all colours in each file.
    expect(plan("C1_w1_02.nd2", "C1_w2_02.nd2", "WT_c1.czi", "WT_c2.czi", "WT_DAPI.lif", "WT_GFP.lif")).toEqual([]);
    expect(planOf([])).toEqual({fields: []});
  });
  it("keeps a projection apart from its planes, and a picture without heights from those that have some", () => {
    const planes = paths("A01_<DAPI|GFP>_z~01|02|03~.tif"), field = plan(...planes);
    expect(field).toHaveLength(1);
    // Read as one more plane it would be added up with the others.
    expect(plan(...planes, "A01_BF.tif", "A01_DAPI.tif")).toEqual([field[0], {name: "A01", files: [{path: "A01_BF.tif", colour: "BF"}, {path: "A01_DAPI.tif", colour: "DAPI", stain: "DAPI"}]}]);
    expect(plan(...planes, "A01_BF.tif")).toEqual([field[0], {files: [{path: "A01_BF.tif", colour: "BF"}]}]);
    expect(plan(...planes, "A01_merge.tif")).toEqual([{...field[0], overlays: ["A01_merge.tif"]}]);
  });
  it("makes the same fields whatever the order in which the files were chosen", () => {
    const names = paths("WT_{1|2}_<DAPI|GFP|+merge>.tif"), turned = plan(...names.toReversed());
    expect(turned.toReversed().map(({files, ...field}) => ({...field, files: files.toReversed()}))).toEqual(plan(...names));
  });
  it("reads the same pictures in two formats one by one", () => {
    expect(plan(...paths("A01_<DAPI|GFP>.{tif|jpg}")).map(({files}) => files.map(({path}) => path))).toEqual([["A01_DAPI.tif", "A01_GFP.tif"], ["A01_DAPI.jpg", "A01_GFP.jpg"]]);
    // One colour may have a format of its own.
    expect(plan("A01_DAPI.tif", "A01_BF.png")).toHaveLength(1);
  });
  it("leaves two files for one colour apart, whichever is the right one", () => {
    expect(plan("A01_s1_w1164FBEEF-F77C-4892-86F5-72D0160D4FB2.tif", "A01_s1_w1264FBEEF-F77C-4892-86F5-72D0160D4FB2.tif", "A01_s1_w2364FBEEF-F77C-4892-86F5-72D0160D4FB2.tif").map(({files}) => files.map(({colour}) => colour))).toEqual([["w1"], ["w1"], ["w2"]]);
  });
  it("gives a file alone the colour and the stain of its name, and no name of its own", () => {
    expect(plan("A01_DAPI.tif")).toEqual([{files: [{path: "A01_DAPI.tif", colour: "DAPI", stain: "DAPI"}]}]);
    // All pictures of one colour in one choice, those of the next in another.
    expect(plan(...paths("A0{1|6}_DAPI.tif"))).toEqual(["A01_DAPI.tif", "A06_DAPI.tif"].map(path => ({files: [{path, colour: "DAPI", stain: "DAPI"}]})));
    expect(plan("GFP/1.tif")).toEqual([{files: [{path: "GFP/1.tif", colour: "GFP", stain: "GFP"}]}]);
    // A filter says nothing about what was stained.
    expect(plan("A01_Cy5.tif", "A02_ch01.tif")).toEqual([{files: [{path: "A01_Cy5.tif", colour: "Cy5"}]}, {files: [{path: "A02_ch01.tif", colour: "ch01"}]}]);
    // What is the sample in one name is none of the colours in another, and a title says what all its images show.
    expect(plan("GFP_2_KRAS.tif", "HE DAPI/GFP_3.tif", "A01_c2.tif", "GFP_1_DAPI.tif").flatMap(({files}) => files.map(({path, colour}) => [path, colour]))).toEqual([["GFP_1_DAPI.tif", "DAPI"]]);
    // Nothing is said of the image where the name says it of the sample, or says several colours.
    expect(plan("WT_1.tif", "RFP+_1.tif", "CD4-_1.tif", "NCL-KO_1.tif", "C1_1.tif", "HeLa GFP/1.tif", "WT_DAPI_GFP.tif", "WT_DAPI_merge.tif")).toEqual([]);
  });
  it("takes the twelve wells of row C for twelve fields, not for twelve colours, however they are written", () => {
    const wells = Array.from({length: 12}, (_, at) => `C${String(at + 1).padStart(2, "0")}`), of = (paths: string[]) => planOf(paths).fields!.map(({name, files, sure}) => [name, files.map(({path, colour, stain}) => `${path} ${colour} ${stain ?? ""}`.trim()), sure]);
    // One stain: each well is a field, and its file says the stain.
    for (const gap of ["-", "_", " "]) expect(of(wells.map(well => `${well}${gap}dapi.tif`))).toEqual(wells.map(well => [undefined, [`${well}${gap}dapi.tif dapi DAPI`], undefined]));
    for (const some of [["C01", "C02"], ["C03", "C07"], ["C1", "C2", "C3"]]) expect(of(some.map(well => `${well}-DAPI.tif`))).toHaveLength(some.length);
    // Two: each well is a field of both, also where the colours are only counted.
    expect(of(wells.flatMap(well => [`${well}-DAPI.tif`, `${well}-GFP.tif`]))).toEqual(wells.map(well => [well, [`${well}-DAPI.tif DAPI DAPI`, `${well}-GFP.tif GFP GFP`], undefined]));
    expect(of(wells.flatMap(well => [`${well}_w1.tif`, `${well}_w2.tif`]))).toEqual(wells.map(well => [well, [`${well}_w1.tif w1`, `${well}_w2.tif w2`], false]));
    for (const names of [wells, ["C1", "C2", "C3"], ["C10", "C11"]]) expect(of(names.flatMap(well => [`${well}-dapi.tif`, `${well}-edu.tif`])).map(([name, files]) => [name, (files as string[]).length])).toEqual(names.map(name => [name, 2]));
    expect(of(["C1", "C2"].flatMap(slip => [`${slip}-dapi.tif`, `${slip}-gfp.tif`])).map(([name]) => name)).toEqual(["C1", "C2"]);
    // Fiji splits an image into C1-, C2-: the name behind it is that of the image.
    for (const name of ["exp1", "DAPI_GFP_1"]) expect(planOf([`C1-${name}.tif`, `C2-${name}.tif`]).fields!.map(field => [field.name, field.files.length])).toEqual([[name, 2]]);
  });
  it("says where the files of a field may be samples as well as colours", () => {
    const sure = (pattern: Names) => (plan(...paths(pattern)) as Array<{files: unknown[]; sure?: boolean}>).filter(({files}) => files.length > 1).map(field => field.sure ?? true);
    // Channels or wells (#284); coverslips, clones or controls; two lines; a word that nobody knows.
    for (const open of ["BBBC007-a9-<C01|C02>.tif", "s{1|2}_<C01|C02>.tif", "{WT|KO}_{1|2}_<C01|C02|C03|C04|C05>.tif", "{WT|KO}_<c1|c2|c3>.tif", "{day1|day2}_<C1|C2>.tif", "{A01|A02}_<w1|w2>.tif", "<C1|C2>-exp.tif", "<GFP|RFP>_{1|2}.tif", "<tdTomato|GFP>/section{1|2}.tif", "<nuclei|actin>_{1|2}.tif", "<DAPI|KRAS>_{1|2}.tif", "WT_1/<DAPI|GFAP|Iba1>.tif", "{WT|KO}/<DAPI|GFP|Iba1>.tif",
      // Chambers of a slide, slides, and images of a database.
      "<Channel 1|Channel 2>/{1|2}.tif", "<ch1|ch2>_{1|2}.tif", "<1_DAPI|2_GFP>_{a|b|c}.tif", ["cell_5af20a10-82ae-48fa-ac50-7ae8ac3aa544_GFP.tif", "cell_eaeea614-51ed-43b3-a4ff-088730911e4c_DAPI.tif"]]) expect(new Set(sure(open)), String(open)).toEqual(new Set([false]));
    for (const plain of ["{1|2}_<DAPI|GFP>.tif", "{1|2}_<BF|GFP>.tif", "{WT|KO}_<ch00|ch01>.tif", "{A01|A02}_s1_<w1|w2>.tif", "exp{1|2}_<z1c1|z1c2>.tif", "exp{1|2}_T0001_Z0001_<C01|C02>.tif", "r01c0{1|2}f01p01-<ch1|ch2>sk1fk1fl1.tiff", "exp{1|2}_<w1DAPI|w2GFP>.tif", "<DAPI|GFP>/{1|2}.tif",
      "{1|2}_<CH1|CH2|CH4>.tif", "{1|2}_<ch1|ch2>_z01.tif", "x{1|2}_time1_pos1_<ch1|ch2>_frame000001_Nz12.tif", "<ch00|ch01>/{1|2}.tif", ["A01_s1_w1164FBEEF-F77C-4892-86F5-72D0160D4FB2.tif", "A01_s1_w2364FBEEF-F77C-4892-86F5-72D0160D4FB2.tif"]]) expect(new Set(sure(plain)), String(plain)).toEqual(new Set([true]));
    // The planes of one colour leave nothing open, whatever is called so.
    expect(sure("WT_GFP_z~01|02|03~.tif")).toEqual([true]);
  });
  it("takes the files of a folder for the stains of one image only as far as a panel goes", () => {
    const words = (count: number) => Array.from({length: count}, (_, at) => `x/${"abcdefghij"[Math.floor(at / 10)]}${"klmnopqrst"[at % 10]}q.tif`);
    expect(plan("x/DAPI.tif", ...words(40)).map(({files}) => files.length)).toEqual([41]);
    expect(plan("x/DAPI.tif", ...words(80))).toEqual(plan("x/DAPI.tif"));
  });
  it("tells folders of the same name apart by the order of their files, or not at all", () => {
    const files = paths("img/A0{1|2}_<DAPI|GFP>.tif");
    // The first mention of a path is the first file that has it.
    expect(plan(...files, ...files).map(({name, files}) => [name, ...files.map(({path}) => path)])).toEqual([1, 1, 2, 2].map(well => [`A0${well}`, `img/A0${well}_DAPI.tif`, `img/A0${well}_GFP.tif`]));
    // One of the two has no GFP, and nothing says which: DAPI of the one never goes with GFP of the other.
    const alone = (...names: string[]) => plan(...names).map(({files}) => files.map(({colour}) => colour));
    expect(alone("A01_DAPI.tif", "A01_DAPI.tif", "A01_GFP.tif")).toEqual([["DAPI"], ["DAPI"], ["GFP"]]);
    expect(alone("A01_DAPI.tif", "A01_DAPI.tif", "A01_GFP.tif", "A01_GFP.tif")).toEqual([["DAPI"], ["DAPI"], ["GFP"], ["GFP"]]);
  });
  it("keeps to the lengths that the API takes", () => {
    const long = "\u{1f9eb}".repeat(400), [{name, files}] = plan(`${long}_DAPI.tif`, `${long}_${"\u{1f9eb}".repeat(150)}.tif`, `${long}_GFP.tif`);
    expect(name!.length).toBeLessThanOrEqual(300);
    for (const {colour} of files) expect(colour!.length).toBeLessThanOrEqual(120);
    // No character is cut in half.
    for (const text of [name!, ...files.map(({colour}) => colour!)]) expect(text.isWellFormed()).toBe(true);
  });
});
