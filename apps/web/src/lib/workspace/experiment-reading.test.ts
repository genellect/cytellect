import {describe, expect, it} from "vitest";
import {readExperiment, type NamedField} from "./experiment-reading";

/**
 * Which groups, which independent runs or animals and which control the folders and names of a choice tell.
 *
 * `{1|2}` stands for different fields and `<DAPI|GFP>` for the colours of one field, which the list takes out of its key.
 * The names are those of files in public repositories (the BioImage Archive, `S-…`, and Zenodo), a few of each study.
 * What they hold was written down by hand from the names and the studies' public descriptions before anything was read of
 * them. The rules were decided on some of the studies; the others were kept aside, and what is read wrongly there is kept
 * here as it is.
 */
const each = (text: string, mark: RegExp): string[] => {
  const found = mark.exec(text);
  return found ? found[1].split("|").flatMap(value => each(text.slice(0, found.index) + value + text.slice(found.index + found[0].length), mark)) : [text];
};
type Names = string | string[];
const fieldsOf = (names: Names): NamedField[] => [names].flat().flatMap(pattern => each(pattern, /\{([^{}]*)\}/)).map(field => ({id: field, key: field.replace(/[-_. ]?<[^<>]*>|\.[a-z0-9]+$/gi, ""), paths: each(field, /<([^<>]*)>/)}));
const read = (names: Names) => readExperiment(fieldsOf(names));

/** A reading in one line: the groups (the control with a star), a further difference, the runs or animals, what was left
 * unread and what is offered. */
function told(names: Names): string {
  const {groups, control, second, units: {kind, count, matched}, fields, unread, proposal} = read(names), labels = new Set([...fields.values()].flatMap(({unit}) => unit ? [unit.label] : []));
  return [
    `${groups.map((group, at) => at === control ? `${group}*` : group).join(" | ") || "no groups"}${second.length ? ` × ${second.join(" | ")}` : ""}`,
    kind === "single" ? "one run" : `${count} ${kind}${count > 1 ? "s" : ""}${matched ? " across groups" : ""}: ${[...labels].join(", ")}`,
    ...unread.map(({why, marks}) => `unread ${why}: ${marks.join(" ")}`), ...proposal ? [`offered as ${proposal.count} ${proposal.kind}s: ${proposal.marks.join(" ")}`] : [],
  ].join("; ");
}
/** Every field is in the group whose name it bears, the longest one where a name holds several (KO in KO_dox). */
function placed(names: Names) {
  const {groups, fields} = read(names), bears = (id: string, group: string) => group.split(/[\s_]+/).every(word => id.split(word).slice(0, -1).some(before => !/^\d/.test(word) || !/[\d.]$/.test(before)));
  for (const [id, {group}] of fields) if (group !== null) expect(groups.filter(own => bears(id, own)).sort((a, b) => b.length - a.length)[0], id).toBe(groups[group]);
}
type Row = [study: string, names: Names, told: string];
const check = (rows: Row[]) => {for (const [study, names, expected] of rows) {expect(told(names), study).toBe(expected);placed(names);}};

const lines = ["WT", "KO1", "KO2"].map(line => `${line}_{EtOH_15min/A549-${line}-EtOH|LLOMe_15min/A549-${line}-LLOMe}-15min-n{1|2|3}-Zscan{1|2}.ims`);
describe("the studies on which the rules were decided", () => {
  it("runs: folders and names that call them so, and days on which the same groups were taken again", () => check([
    ["S-BIAD3304, cell lines are a further difference", "Rep{1|2|3}/{MKL1|WaGa}_{DMSO|PRMT5i}/{1_1|1_2}.czi", "DMSO* | PRMT5i × MKL1 | WaGa; 3 runs across groups: Rep1, Rep2, Rep3"],
    ["S-BIAD3804", "Rep {1|2|3}/{SRRM2_2|SRRM2_FL} {Ctrl|Srrm2}/241008_{001|002}.nd2", "Ctrl* | Srrm2 × SRRM2_2 | SRRM2_FL; 3 runs across groups: Rep 1, Rep 2, Rep 3"],
    ["zenodo.21741149", "25dpf.{Control|PRL3A111S|PRL3C104D|PRL3WT}.Rep{1|2|3}.<BrightField|mCherry>.tif", "Control* | PRL3A111S | PRL3C104D | PRL3WT; 3 runs across groups: Rep1, Rep2, Rep3"],
    ["zenodo.17586449", "Figure6_HIO_{EBOV|MARV}_{Infected_Day1|Infected_Day3|Mock_Day1}_Rep{1|2}.czi", "Mock_Day1* | Infected_Day1 | Infected_Day3 × EBOV | MARV; 2 runs across groups: Rep1, Rep2"],
    ["S-BIAD1563, days; one strain bears no known word", "2024-08-{19|20}/{N2|pdl-1}_pl1_1p5h_{001|002}.nd2", "N2_pl1 | pdl-1; 2 runs across groups: 2024-08-19, 2024-08-20"],
    ["zenodo.15772431, days; the numbers count fish", "IJ{20240816|20240827|20240904}_gfapgal4uasSigDendra2_{control|smh_mut}_DMVdorsopost_#{1|2|3}.czi", "control* | smh_mut; 3 runs across groups: 20240816, 20240827, 20240904"],
    ["zenodo.7398277, days", "{1-11-2022|2-11-2022} {3HA|Envy} 8% {A|B}_t01c1_ORG.tif", "3HA | Envy; 2 runs across groups: 1-11-2022, 2-11-2022"],
    ["zenodo.11517778, days", "{210826|211001|211019}/transversal/data/Y240,SC,6h,{CHX|CHX+MYR|MYR|control},{1|2}.czi", "control* | CHX | MYR | CHX+MYR; 3 runs across groups: 210826, 211001, 211019"],
  ]));
  it("animals: an animal with several groups is one, the same number in two groups is not", () => check([
    ["S-BIAD1170, patients before and during a therapy", "{Patient 1_Vemurafenib|Patient 1_naive|Patient 2_Vemurafenib-Cobimetinib|Patient 2_naive|Patient 3_Dabrafenib-Trametinib|Patient 3_naive}_staining.tif", "Dabrafenib-Trametinib | naive | Vemurafenib | Vemurafenib-Cobimetinib; 3 animals across groups: Patient 1, Patient 2, Patient 3"],
    ["zenodo.22810851, two places in each monkey", "Monkey{C|D|F}_binary_images/{Distal to lesion|Proximal to lesion}/region{1|2}.tif", "Distal | Proximal; 3 animals across groups: MonkeyC, MonkeyD, MonkeyF"],
    ["S-BIAD3836, fish numbered from 1 in each group", "{negMB_negPPi/Fig3_MBneg-PPineg|negMB_pozPPi/Fig3_MBneg-PPipoz}_Fish-{A1|A2|D4}_{a|b}.czi", "negPPi | pozPPi; 6 animals: Fish-A1, Fish-A2, Fish-D4"],
    ["S-BIAD3762, two words the other way round are told", ["{Control-Case{27|33}|PD-Case{3|7|10|12}}-Tyr39_GFAP_ADAR_dsRNA-20x.ome.tiff", "Control-Case38-Tyr39_GFAP_dsRNA_ADAR-20x.ome.tiff"], "Control* | PD; 7 animals: Case27, Case33, Case38, Case3, Case7, Case10, Case12; unread order: dsRNA_ADAR"],
  ]));
  it("groups: doses and times by their amount, mixtures, times of exposure, clones; a control that is misspelt", () => check([
    ["S-BIAD161", "Cytosoft {0.2|2|16|64} kPa/Combination {B|C}/A1-{1|2}.tif", "0.2 kPa | 2 kPa | 16 kPa | 64 kPa × B | C; one run"],
    ["zenodo.19635959", "{0.05mM|0.1mM|0.5mM|1mM} MTZ/MTZ_{negative|positive}_anm{1|2}_40X.nd2", "0.05mM | 0.1mM | 0.5mM | 1mM × negative | positive; one run"],
    ["S-BIAD4042", "FerroOrange_{DFO|DFO_plus_RT53|DMSO|RT53}_{1|2|3}_63x.czi", "DMSO* | RT53 | DFO | DFO_plus_RT53; one run"],
    ["S-BIAD1268, a number that belongs to its word", "1C_U251_p288_pLATS2_{siCEP192|siCon_AurAi|siCon_DMSO|siTPX2}.tif", "siCon_DMSO* | siCEP192 | siTPX2 | siCon_AurAi; one run"],
    ["zenodo.3670966", "QPI_{PC-3|PNT1A}_{0mj|30mj_1000ms|30mj_500ms}_{001|002}.tiff", "0mj | 30mj_500ms | 30mj_1000ms × PC-3 | PNT1A; one run"],
    ["zenodo.8157671, genotype and day in either order", "MAX-{656_WT E12.5|658_KO_E12.5|703_KO_E13.5|705_WT_E13.5}.tif", "WT* | KO × E12.5 | E13.5; one run"],
    ["zenodo.25465903", "Clone{35_8|44_2|5_3|N2_2}-Chosen_<ch00|ch01>.tif", "Clone5 | Clone35 | Clone44 | CloneN2; one run"],
    ["S-BIAD2388", "30dpp_{CKO|Cre_contorl}_{1|2|3}_section.jpg", "Cre_contorl* | CKO; one run"],
  ]));
  it("a mark that can mean several things is never used: it is left unread, and one reading of it is offered", () => check([
    ["S-BIAD2092, n1 to n3", lines, "WT* | KO1 | KO2 × EtOH | LLOMe; one run; unread mark: n1 n2 n3; offered as 3 runs: n1 n2 n3"],
    ["S-BIAD2388, long numbers are those of mice", "SYCP3_{Nfya_cko_{13508|13510}|cre_{13512|13514}}_cryo_1_2000_20x_08_{1|2|3}.jpg", "cre | Nfya_cko; one run; unread mark: 13508 13510 13512 13514; offered as 4 animals: 13508 13510 13512 13514"],
    ["S-BIAD2502, numbered from 1 in each group beside the name of a tissue", "{Control{1|2|3}|Sham{1|2|3}}_Iba1_40x_cortex_{1|2}.czi", "Control | Sham; one run; unread mark: 1 2 3; offered as 6 animals: 1 2 3"],
    ["S-BIAD746, numbered folders in the folders of the groups", "{hypoxia|normoxia}/{#2/mito Tracker-2|#3/mito Tracker-3|#4/mito Tracker-4}.tif", "hypoxia | normoxia; one run; unread mark: #2 #3 #4"],
    ["zenodo.7005123, letters that differ may be the groups", "U13_{C1|C2|P1|P2|R1|R2}_{1|2}_ACB.tif", "no groups; one run; unread mark: C1 C2 P1 P2 R1 R2; offered as 3 groups: C P R"],
  ]));
});

describe("the studies kept aside", () => {
  it("what is read as it was written down", () => check([
    ["zenodo.18339116", "repetition {1|2|3}/{Hs294T|WM9} {control|resistant} {1|2}.tif", "control* | resistant × Hs294T | WM9; 3 runs across groups: repetition 1, repetition 2, repetition 3"],
    ["S-BIAD1183", "{0h|1h}_{BafA|H2O|Pam3}_Rep{1|2|3}_Site{1|2}_<405|635>.tif", "BafA | H2O | Pam3 × 0h | 1h; 3 runs across groups: Rep1, Rep2, Rep3"],
    ["S-BSST895", "b567_{Siblings|hom_DMSO|hom_SU5402}_pFAK_Exp{1|2|3}_ ({1|2}).nd2", "hom_DMSO* | Siblings | hom_SU5402; 3 runs across groups: Exp1, Exp2, Exp3"],
    ["S-BIAD7, one replicate on a plate", "Rep1_{DIV7|DIV10|DIV14}_{Cortical|Hippocampal}_r02c0{4|5}f0{1|2}.tiff", "Cortical | Hippocampal × DIV7 | DIV10 | DIV14; 1 run across groups: Rep1"],
    ["S-BIAD2437", "{ATG13 KO|ATG7 KO|WT cells}/{Before|LLOMe|5 min|10 min}-1.tif", "WT* | ATG7 KO | ATG13 KO × 5 min-1 | 10 min-1 | Before-1 | LLOMe-1; one run"],
    ["S-BIAD2124", "HeLaTres_MAR-488_UBCJ2-633_{siCTRL|siPARP6|siPARP7|siPARP10|siPARP12}__DUBi_{1|2|3}.czi", "siCTRL* | siPARP6 | siPARP7 | siPARP10 | siPARP12; one run"],
    ["zenodo.3673425", "QPI_{A2780|G361}_{0mj|30mj_1000ms|300mj_1000ms}_00{1|2|3}.tiff", "0mj | 30mj_1000ms | 300mj_1000ms × A2780 | G361; one run"],
    ["S-BIAD2398, numbered dishes", "{A1331852-MCF7-{1|2|3}|ABT-199-MCF7-{1|2|3}|Ctrl_MCF7_{1|2|3}}/{0|1|2}/DA.tif", "Ctrl* | A1331852 | ABT-199; one run; unread mark: 1 2 3; unread mark: 0 1 2; offered as 3 runs: 1 2 3"],
    ["zenodo.7950222, days and numbers alone tell no groups", "{20230407|20230413|20230502}_{1|2|3}.nd2", "no groups; one run; unread unit: 20230407 20230413 20230502"],
  ]));
  // What the study holds stands before the names; a correction of the rules shows here.
  it("what is left unread there", () => check([
    ["zenodo.7005090: C is the control, P the compression", "{24hr|48hr}_{C1|C2|P1|P2}_{72|73|74}_MIP_ACB.tif", "no groups; one run; unread mark: C1 C2 P1 P2; offered as 2 groups: C P"],
    ["S-BIAD1824: M is the mutant, W the wild type", "{104dpf/B6_104|211dpf/B8_211}_{M2|M4|W2|W4}_lb.tif", "no groups; one run; unread mark: M2 M4 W2 W4; offered as 2 groups: M W"],
    ["zenodo.15795268: concentrations without a unit are the groups, the days a further difference", "{day1|day4|day7}-{1.95|3.91|62.5|control}.tif", "day1-control | day4-control | day7-control | day1 | day4 | day7; one run; unread mark: 1 3 62"],
    ["S-BIAD953: HeLa and C2C12, one with a day written 04242023", "{20230426 HeLa Tiffs/HeLa{1|2|3}|C2C12 04242023/C2C12_{1|2|3}}.tif", "04242023 | HeLa; one run; unread unit: 20230426; unread mark: 1 2 3; offered as 3 runs: 1 2 3"],
  ]));
  it("what is read wrongly there", () => {
    const wrong: Row[] = [
      ["S-BIAD1687: four lines; A13 and A40 are put together and nothing is said", "{A13_treated_EGF_green_EGFR_pink_3|A13_untreated_EGF_green_EGFR_pink_1|A40_treated_EGF_green_EGFR_pink_3|A40_untreated_EGF_green_EGFR_pink 1|ME180_treated_EGF_green_EGFR_pink_1|ME180_untreated_EGF_green_EGFR_pink_1|VII11_treated_EGF_green_EGFR_pink_2|VII11_untreated_EGF_green_EGFR_pink_2}.nd2",
        "untreated* | treated × EGF_green_EGFR_pink | ME EGF green EGFR pink | VII EGF green EGFR pink; one run"],
      ["S-BIAD2124: without and with DUBi, of which the archive replaced the plus sign; nothing is said", "HeLaTrex-PARP12_-doxy_NT_{-DUBi|_DUBi|_DUBi__PARPi}_{1|2|3|4}.czi", "PARP12 | PARPi; one run"],
      ["zenodo.7294798: NCF, HCF, HCF-N MSCwt and HCF-H MSCwt; the number of the image is taken for a group", ["1-NCF", "2-HCF", "3-HCF-N MSCwt", "4-HCF-H MSCwt"].map(name => `Fig.2C-${name} Upload/Fig.2C-${name}-{01|02|03}.tif`), "01 | 02 | 03 | H MSCwt | N MSCwt × NCF | HCF; one run"],
      ["S-BIAD2226: deep and top, with the number of the root and the letter of the place", "{deep|top}{1|2}{a|b}.ome.tiff", "deep1a | deep1b | deep2a | deep2b | top1a | top1b | top2a | top2b; one run"],
      ["zenodo.17401800: two and three groups; remarks are written on to the number of the image", "240613_48h_{NO|SI}_OLAP_{Apt1|AptREV|NC}_{001|003low}.nd2", "NC* | Apt1 | AptREV × 48h_NO_OLAP · 001 | 48h_NO_OLAP · 003low | 48h_SI_OLAP · 001 | 48h_SI_OLAP · 003low; one run"],
      ["S-BIAD2987: three experiments with Roman numbers", "Dataset {I|II|III}/Strain{15120|15158}_{1|2|ST_1|ST_2}_MMStack_Pos0.ome.tif", "I | II | III × Strain15120 · MMStack ome | Strain15120 · ST MMStack ome | Strain15158 · MMStack ome | Strain15158 · ST MMStack ome; one run"],
      ["zenodo.20308039: R1 to R3 are the replicates; the folder counts them", "QVDOPh-treated-DMSOcontrol-5dpr-20dpr-replicates1-3/R{1|2|3}_{T5|T20}_{QVD|QVD_dmso}_{1|2}.tif", "QVD_dmso* | QVD × T5 | T20; 1 run across groups: replicates1; unread mark: R1 R2 R3"],
      ["zenodo.5012410: each folder is an embryo; Exp1 and Exp2 are how its file is called", "ShapeCC/{MT2/Exp1|MT3/Exp1|MT4/Exp2|MT5/Exp2|WT2/Exp1|WT3/Exp2|WT4/Exp2|WT5/Exp2}.TIF", "WT* | MT; 2 runs across groups: Exp1, Exp2; unread mark: 2 3 4 5"],
      ["S-BIAD1444: two sets of one mutant", "{WT/WT|c8-1_set1/c8-1_set1|c8-1_set2/c8-1_set2}-00{1|2|3}.tif", "WT* | set1 | set2; one run"],
      ["S-BIAD419: before and after in four pigs, two lobes of the lung, one name misspelt", "Pig_{10_LU_ECMO|10_RL_Baseline|11_LL_ECMO|11_RL_Baseline|12_LL_EMO|12_RL_Baseline|13_LL_ECMO|13_RL_Baseline}_END.vsi", "LL_ECMO | LL_EMO | LU_ECMO | RL_Baseline; 4 animals across groups: Pig_10, Pig_11, Pig_12, Pig_13"],
    ];
    for (const [study, names, expected] of wrong) expect(told(names), study).toBe(expected);
  });
});

describe("the rules of the design", () => {
  it("folders of the same groups are runs when their names differ by a number, another difference when they differ by words", () => check([
    ["", "{1|2|3}/{WT|KO}/{01|02}.tif", "WT* | KO; 3 runs across groups: 1, 2, 3"],
    ["", "{HeLa|A549}/{DMSO|ActD}/{01|02}.tif", "DMSO* | ActD × A549 | HeLa; one run"],
    ["", "{Day 1|Day 3}/{DMSO|ActD}/{01|02}.tif", "DMSO* | ActD × Day 1 | Day 3; one run"],
    ["a number in the folder of a group is not the same thing in the next group", "{WT|KO}/{1|2|3}/{01|02}.tif", "WT* | KO; one run; unread mark: 1 2 3; offered as 6 animals: 1 2 3"],
  ]));
  it("a day is a run only where several groups were taken on it; days that go with the groups are told", () => {
    expect(told("{20210304|20210311}_{siCtrl|siNCL}_{1|2}.tif")).toBe("siCtrl* | siNCL; 2 runs across groups: 20210304, 20210311");
    expect(told("{20210304_siCtrl|20210311_siNCL}_{1|2}.tif")).toBe("siCtrl* | siNCL; one run; unread unit: 20210304 20210311");
  });
  it("numbers at the end count the images of a field and are not even offered", () => {
    for (const names of ["{DMSO|ActD}_{1|2|3|4|5}.tif", "{DMSO|ActD}/{1|2|3}.tif", "{DMSO|ActD} ({1|2|3}).tif"]) expect(told(names), names).toBe("DMSO* | ActD; one run");
  });
  it("right and left are two groups of one animal only where nothing else gives groups", () => {
    expect(told("mouse{1|2|3}_{L|R}_{1|2}.tif")).toBe("L | R; 3 animals across groups: mouse1, mouse2, mouse3");
    expect(told("{sham|SNI}_mouse{1|2}_{left|right}_{1|2}.tif")).toBe("sham* | SNI; 4 animals: mouse1, mouse2");
  });
  it("#1, P3, C1 and four digits are never used by themselves, and say what choosing them would do", () => {
    const {proposal, units} = read("P{1|2|3|4|5}_{ctrl|drug}_{1|2}.tif");
    expect(units).toEqual({kind: "single", matched: false, count: 1});
    expect(proposal).toMatchObject({kind: "animal", marks: ["P1", "P2", "P3", "P4", "P5"], count: 5, matched: true});
    expect(proposal!.units.get("P3_drug_2.tif")).toEqual({id: "p p3", label: "P3", source: {place: "name", text: "P3"}});
    expect(told("{siCtrl|siNCL}#{1|2}_{1|2}.tif")).toBe("siCtrl* | siNCL; one run; unread mark: #1 #2; offered as 2 runs: #1 #2");
    expect(told("{0304|0311}/{WT|KO}/{1|2}.tif")).toBe("WT* | KO; one run; unread mark: 0304 0311; offered as 2 runs: 0304 0311");
    expect(told("{WT|KO}_C{1|2}_{1|2}.tif")).toBe("WT* | KO; one run; unread mark: C1 C2");
  });
  it("numbers that only some words have are their names: clones, siRNAs and doses are not put together", () => check([
    ["", "{WT|KO1|KO2}_{1|2|3}.tif", "WT* | KO1 | KO2; one run"], ["", "{siCtrl|siNCL#1|siNCL#2}_{1|2}.tif", "siCtrl* | siNCL#1 | siNCL#2; one run"], ["", "{Ctrl|LPS_100|LPS_1000}_{1|2}.tif", "Ctrl* | LPS_100 | LPS_1000; one run"],
  ]));
  it("a sample called like a stain is a group, and a folder of a colour is not", () => {
    expect(readExperiment(["GFP/1", "GFP/2", "NCL-KO/1", "NCL-KO/2", "HeLa GFP/1", "HeLa GFP/2"].map(key => ({id: key, key, paths: [`${key}.tif`]}))).groups).toEqual(["GFP", "HeLa GFP", "NCL-KO"]);
    expect(readExperiment(["WT", "KO"].map(group => ({id: group, key: `exp/${group}/1`, paths: [`exp/${group}/GFP/1.tif`]})))).toMatchObject({groups: ["WT", "KO"], control: 0, units: {kind: "single"}});
  });
  it("a number belongs to the word it counts, also in folders", () => {
    expect(told("exp {1|5}/slide {1|2}/{WT|KO}_{1|2}.tif")).toBe("WT* | KO; 2 runs across groups: exp 1, exp 5");
    expect(told("exp{100|200}_{WT|KO}_{1|2}.tif")).toBe("WT* | KO; one run; unread unit: exp100 exp200");
  });
  it("Japanese names, full-width digits and characters stored in parts", () => {
    const names = "{\u5bfe\u7167|\u51e6\u7406}/{1|2|3}\u56de\u76ee/\u8996\u91ce{1|2}.tif", reading = "\u5bfe\u7167* | \u51e6\u7406; 3 runs across groups: 1\u56de\u76ee, 2\u56de\u76ee, 3\u56de\u76ee";
    expect(told(names)).toBe(reading);
    expect(told("{\u5bfe\u7167|\u51e6\u7406}/{\uff11|\uff12|\uff13}\u56de\u76ee/\u8996\u91ce{1|2}.tif").normalize("NFKC")).toBe(reading);
    expect(told("\u30c9\u30ca\u30fc{1|2}_{\u53f3|\u5de6}_{1|2}.tif".normalize("NFD")).normalize("NFC")).toBe("\u53f3 | \u5de6; 2 animals across groups: \u30c9\u30ca\u30fc1, \u30c9\u30ca\u30fc2");
  });
  it("without groups the wells and dishes that may hold them are told", () => {
    expect(told("{A01|A02|B01}_f{1|2}.tif")).toBe("no groups; one run; unread place: A01 A02 B01");
    expect(readExperiment([])).toMatchObject({groups: [], control: null, second: [], units: {kind: "single", count: 1}, unread: [], proposal: null});
  });
});

describe("what may not change a reading", () => {
  const names = "Rep{1|2|3}/{MKL1|WaGa}_{DMSO|PRMT5i}/{1_1|1_2}.czi", fields = fieldsOf(names), whole = readExperiment(fields);
  it("the order in which the files were chosen", () => {
    const turned = [...fields].reverse(), mixed = [...fields.slice(7), ...fields.slice(0, 7)];
    for (const own of [turned, mixed]) {const other = readExperiment(own);for (const {id} of fields) expect(other.fields.get(id)).toEqual(whole.fields.get(id));expect({...other, fields: null}).toEqual({...whole, fields: null});}
  });
  it("one other file among them has no group, and the rest is read as before", () => {
    for (const odd of ["overview of the plate.tif", "readme.tif", "scale bar.tif", "Image 1.czi"]) {
      const other = readExperiment([...fields, {id: "odd", key: odd.replace(/\.\w+$/, ""), paths: [odd]}]);
      expect(other.groups, odd).toEqual(whole.groups);
      expect(other.fields.get("odd"), odd).toEqual({group: null, second: null, unit: null});
      for (const {id} of fields) expect(other.fields.get(id)).toEqual(whole.fields.get(id));
    }
  });
  it("files added later keep the runs and animals that are there", () => {
    const more = readExperiment([...fields, ...fieldsOf("Rep4/{MKL1|WaGa}_{DMSO|HU|PRMT5i}/{1_1|1_2}.czi")]);
    expect(more.groups).toEqual(["DMSO", "HU", "PRMT5i"]);
    for (const {id} of fields) expect(more.fields.get(id)!.unit).toEqual(whole.fields.get(id)!.unit);
    const mice = readExperiment(fieldsOf("{WT|KO}_mouse{1|2}_{1|2}.tif")), later = readExperiment(fieldsOf("{WT|KO|HET}_mouse{1|2|3}_{1|2}.tif"));
    for (const [id, {unit}] of mice.fields) expect(later.fields.get(id)!.unit).toEqual(unit);
  });
  it("thousands of names are read at once", () => {
    const many = fieldsOf(`Rep{1|2|3}/{HeLa|A549}_{DMSO|10nM|100nM|1uM}/{${Array.from({length: 200}, (_, at) => String(at + 1).padStart(3, "0")).join("|")}}.tif`), started = performance.now(), reading = readExperiment(many);
    expect(many.length).toBe(4800);
    expect(reading).toMatchObject({groups: ["DMSO", "10nM", "100nM", "1uM"], control: 0, second: ["A549", "HeLa"], units: {kind: "run", matched: true, count: 3}});
    expect(performance.now() - started).toBeLessThan(4000);
  });
});
