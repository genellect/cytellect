import {describe, expect, it} from "vitest";
import {readExperiment, type NamedField} from "./experiment-reading";
import {planOf, restOf} from "./import-plan";

/**
 * Which groups, which independent runs or animals and which control the folders and names of a choice tell.
 *
 * `{1|2}` stands for different fields and `<DAPI|GFP>` for the files of one field. The input is what the product has: one entry
 * for each field that the plan makes of the files (import-plan.ts), with the paths of all its files.
 * The names are those of files in public repositories (the BioImage Archive, `S-…`, and Zenodo), a few of each study.
 * What they hold was written down by hand from the names and the studies' public descriptions before anything was read of
 * them. What is read wrongly is kept here as it is: a correction of the rules shows there.
 */
const each = (text: string, mark: RegExp): string[] => {
  const found = mark.exec(text);
  return found ? found[1].split("|").flatMap(value => each(text.slice(0, found.index) + value + text.slice(found.index + found[0].length), mark)) : [text];
};
type Names = string | string[];
const pathsOf = (names: Names) => [names].flat().flatMap(pattern => each(pattern, /[{<]([^{}<>]*)[}>]/));
function fieldsOf(names: Names): NamedField[] {
  const paths = pathsOf(names), planned = (planOf(paths).fields ?? []).map(({files}) => files.map(({path}) => path)), taken = new Set(planned.flat());
  return [...planned, ...paths.filter(path => !taken.has(path)).map(path => [path])].map(own => ({id: own[0], paths: own}));
}
const read = (names: Names) => readExperiment(fieldsOf(names));

/** A reading in one line: the groups (the control with a star), a further difference, images without a group, the runs or
 * animals, what was left unread and what is offered. */
function told(names: Names): string {
  const {groups, control, second, units: {kind, count, matched}, fields, unread, proposal} = read(names), labels = new Set([...fields.values()].flatMap(({unit}) => unit ? [unit.label] : [])), none = groups.length ? [...fields.values()].filter(({group}) => group === null).length : 0;
  return [
    `${groups.map((group, at) => at === control ? `${group}*` : group).join(" | ") || "no groups"}${second.length ? ` × ${second.join(" | ")}` : ""}`,
    ...none ? [`${none} without a group`] : [], kind === "single" ? "one run" : `${count} ${kind}${count > 1 ? "s" : ""}${matched ? " across groups" : ""}: ${[...labels].join(", ")}`,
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
    ["S-BIAD1563, days; one strain bears no known word", "2024-08-{19|20}/{N2|pdl-1}_pl1_1p5h_{001|002}.nd2", "N2 | pdl-1; 2 runs across groups: 2024-08-19, 2024-08-20"],
    ["zenodo.15772431, days; the numbers count fish", "IJ{20240816|20240827|20240904}_gfapgal4uasSigDendra2_{control|smh_mut}_DMVdorsopost_#{1|2|3}.czi", "control* | smh_mut; 3 runs across groups: 20240816, 20240827, 20240904; unread mark: #1 #2 #3"],
    ["zenodo.7398277, days", "{1-11-2022|2-11-2022} {3HA|Envy} 8% {A|B}_t01c1_ORG.tif", "3HA | Envy; 2 runs across groups: 1-11-2022, 2-11-2022"],
    ["zenodo.11517778, days", "{210826|211001|211019}/transversal/data/Y240,SC,6h,{CHX|CHX+MYR|MYR|control},{1|2}.czi", "control* | MYR | CHX | CHX+MYR; 3 runs across groups: 210826, 211001, 211019"],
  ]));
  it("animals: an animal with several groups is one, the same number in two groups is not", () => check([
    ["S-BIAD1170, patients before and during a therapy", "{Patient 1_Vemurafenib|Patient 1_naive|Patient 2_Vemurafenib-Cobimetinib|Patient 2_naive|Patient 3_Dabrafenib-Trametinib|Patient 3_naive}_staining.tif", "naive* | Dabrafenib-Trametinib | Vemurafenib | Vemurafenib-Cobimetinib; 3 animals across groups: Patient 1, Patient 2, Patient 3"],
    ["zenodo.22810851, two places in each monkey", "Monkey{C|D|F}_binary_images/{Distal to lesion|Proximal to lesion}/region{1|2}.tif", "Distal | Proximal; 3 animals across groups: MonkeyC, MonkeyD, MonkeyF; unread mark: region1 region2"],
    ["S-BIAD3836, fish numbered from 1 in each group", "{negMB_negPPi/Fig3_MBneg-PPineg|negMB_pozPPi/Fig3_MBneg-PPipoz}_Fish-{A1|A2|D4}_{a|b}.czi", "negPPi | pozPPi; 6 animals: Fish-A1, Fish-A2, Fish-D4"],
    ["S-BIAD3762, two words the other way round are told", ["{Control-Case{27|33}|PD-Case{3|7|10|12}}-Tyr39_GFAP_ADAR_dsRNA-20x.ome.tiff", "Control-Case38-Tyr39_GFAP_dsRNA_ADAR-20x.ome.tiff"], "Control* | PD; 7 animals: Case27, Case33, Case38, Case3, Case7, Case10, Case12; unread order: dsRNA_ADAR"],
  ]));
  it("groups: doses and times by their amount, mixtures, times of exposure, clones; a control that is misspelt", () => check([
    ["S-BIAD161", "Cytosoft {0.2|2|16|64} kPa/Combination {B|C}/A1-{1|2}.tif", "0.2 kPa | 2 kPa | 16 kPa | 64 kPa × B | C; one run"],
    ["zenodo.19635959", "{0.05mM|0.1mM|0.5mM|1mM} MTZ/MTZ_{negative|positive}_anm{1|2}_40X.nd2", "0.05mM | 0.1mM | 0.5mM | 1mM × negative | positive; 16 animals: anm1, anm2"],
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
    ["S-BIAD746, numbered folders in the folders of the groups", "{hypoxia|normoxia}/{#2/mito Tracker-2|#3/mito Tracker-3|#4/mito Tracker-4}.tif", "normoxia* | hypoxia; one run; unread mark: #2 #3 #4"],
    ["zenodo.7005123, letters that differ may be the groups", "U13_{C1|C2|P1|P2|R1|R2}_{1|2}_ACB.tif", "no groups; one run; unread mark: C1 C2 P1 P2 R1 R2; offered as 3 groups: C P R"],
  ]));
});

describe("the studies evaluated first, on which the rules were corrected since", () => {
  it("what is read as it was written down", () => check([
    ["zenodo.18339116", "repetition {1|2|3}/{Hs294T|WM9} {control|resistant} {1|2}.tif", "control* | resistant × Hs294T | WM9; 3 runs across groups: repetition 1, repetition 2, repetition 3"],
    ["S-BIAD1183", "{0h|1h}_{BafA|H2O|Pam3}_Rep{1|2|3}_Site{1|2}_<405|635>.tif", "BafA | H2O | Pam3 × 0h | 1h; 3 runs across groups: Rep1, Rep2, Rep3"],
    ["S-BSST895", "b567_{Siblings|hom_DMSO|hom_SU5402}_pFAK_Exp{1|2|3}_ ({1|2}).nd2", "hom_DMSO* | hom_SU5402 | Siblings; 3 runs across groups: Exp1, Exp2, Exp3"],
    ["S-BIAD7, one replicate on a plate", "Rep1_{DIV7|DIV10|DIV14}_{Cortical|Hippocampal}_r02c0{4|5}f0{1|2}.tiff", "Cortical | Hippocampal × DIV7 | DIV10 | DIV14; 1 run across groups: Rep1; unread place: c04 c05"],
    ["S-BIAD2437", "{ATG13 KO|ATG7 KO|WT cells}/{Before|LLOMe|5 min|10 min}-1.tif", "WT* | ATG7 KO | ATG13 KO × 5 min-1 | 10 min-1 | Before-1 | LLOMe-1; one run"],
    ["S-BIAD2124", "HeLaTres_MAR-488_UBCJ2-633_{siCTRL|siPARP6|siPARP7|siPARP10|siPARP12}__DUBi_{1|2|3}.czi", "siCTRL* | siPARP6 | siPARP7 | siPARP10 | siPARP12; one run"],
    ["zenodo.3673425", "QPI_{A2780|G361}_{0mj|30mj_1000ms|300mj_1000ms}_00{1|2|3}.tiff", "0mj | 30mj_1000ms | 300mj_1000ms × A2780 | G361; one run"],
    ["S-BIAD2398, numbered dishes", "{A1331852-MCF7-{1|2|3}|ABT-199-MCF7-{1|2|3}|Ctrl_MCF7_{1|2|3}}/{0|1|2}/DA.tif", "Ctrl* | A1331852 | ABT-199; one run; unread mark: 1 2 3; unread mark: 0 1 2; offered as 3 runs: 1 2 3"],
    ["zenodo.7950222, days and numbers alone tell no groups", "{20230407|20230413|20230502}_{1|2|3}.nd2", "no groups; one run; unread unit: 20230407 20230413 20230502"],
    ["S-BIAD953, a day written 04242023, and cells called C2C12", "{20230426 HeLa Tiffs/HeLa{1|2|3}|C2C12 04242023/C2C12_{1|2|3}}.tif", "C2C12 | HeLa; one run; unread unit: 04242023 20230426"],
    ["zenodo.7294798, a letter in the place of a number", ["1-NCF", "2-HCF", "3-HCF-N MSCwt", "4-HCF-H MSCwt"].map(name => `Fig.2C-${name} Upload/Fig.2C-${name}-{01|02|03}.tif`), "HCF | HCF-H MSCwt | HCF-N MSCwt | NCF; one run"],
    ["S-BIAD2226, the number of the root and the letter of the place", "{deep|top}{1|2|3}{a|b}.ome.tiff", "deep | top; one run; unread mark: 1a 1b 2a 2b 3a 3b"],
    ["S-BIAD2987, three experiments with Roman numerals", "Dataset {I|II|III}/Strain{15120|15158}_{1|2|ST_1|ST_2}_MMStack_Pos0.tif", "MMStack | ST MMStack × Strain15120 | Strain15158; 3 runs across groups: Dataset I, Dataset II, Dataset III"],
    ["S-BIAD2516, sets in folders; what their files say beside the groups is how a set was named", "{setI/PLK1_{WT_control|WT_siPLK1}/expt2024_018_setI_WT-PsiRNA|setVII/PLK1_{WT_control|WT_siPLK1}/expt2024_018_setVII_WT-p}_0{1|2}.dv", "control* | siPLK1; 2 runs across groups: setI, setVII"],
    ["zenodo.20308039, R1 to R3 are the replicates, which the folder counts", "QVDOPh-treated-DMSOcontrol-5dpr-20dpr-replicates1-3/R{1|2|3}_{T5|T20}_{QVD|QVD_dmso}_{1|2}.tif", "QVD_dmso* | QVD × T5 | T20; 3 runs across groups: R1, R2, R3"],
    ["S-BIAD1444, two sets of one mutant", "{WT/WT|c8-1_set1/c8-1_set1|c8-1_set2/c8-1_set2}-00{1|2|3}.tif", "WT* | c8-1; one run; unread mark: set1 set2"],
    ["zenodo.25298682, one coating with a blank and with a hyphen", "{ZnO PEEK|TiO2-PEEK|UV ZnO-PEEK|UV TiO2-PEEK} ({1|2}).png", "TiO2 | ZnO × PEEK | UV PEEK; one run"],
  ]));
  const REPEATS = ["BR", "Ex", "Test", "Bio", "Biol", "Pt", "Pat", "HD", "ms", "\u691c\u4f53", "\u57f9\u990a", "\u8a66\u884c", "\u56de"], STEPS = ["Tx", "IF", "IP", "Chip", "Stain"];
  const runs = (names: string) => {const {groups, units: {count}, fields} = read(names);return [groups.length, count, [...new Set([...fields.values()].map(({unit}) => unit?.label ?? "-"))]];};
  it.each([...REPEATS, ...STEPS])("%s with a number counts the folders that hold the same groups", word => {
    for (const names of [`${word}{1|2|3}/{WT|KO}/{1|2}.tif`, `Fig1/${word}{1|2|3}/{WT|KO}/{1|2}.tif`]) {
      const {groups, units: {count, matched}} = read(names);
      expect([groups, count, matched], names).toEqual([["WT", "KO"], 3, true]);
    }
  });
  // Three repeats on one day are three; three transfections of one day are parts of it.
  it.each([...REPEATS.map(word => [word, 3] as const), ...STEPS.map(word => [word, 1] as const)])("%s with a number on one day: %i", (word, count) => {
    for (const names of [`${word}{1|2|3}/20250310/{WT|KO}/{1|2}.tif`, `20250310/${word}{1|2|3}/{WT|KO}/{1|2}.tif`]) expect(read(names).units.count, names).toBe(count);
  });
  it.each([...REPEATS.slice(1), ...STEPS, "", "Set"])("the days, the runs and the n that the names state go before the folders %s1 and 2 in them", word => {
    for (const [one, two] of [["20250310", "20250317"], ["Rep1", "Rep2"], ["n1", "n2"], ["N1", "N2"]]) for (const names of [`{${one}|${two}}/${word}{1|2}/{DMSO|ActD}_{1|2}.tif`, `{${one}|${two}}/${word}{1|2}/{WT|KO}/{1|2}.tif`]) expect(runs(names), names).toEqual([2, 2, [one, two]]);
  });
  it("an n inside a transfection is the run, and inside a repeat it is not", () => {
    expect(runs("Tx{1|2}/{DMSO|ActD}_{n1|n2}_{1|2}.tif")).toEqual([2, 2, ["n1", "n2"]]);
    expect(runs("BR{1|2}/{DMSO|ActD}_{n1|n2}_{1|2}.tif")).toEqual([2, 2, ["BR1", "BR2"]]);
    // Within a wild type and a knockout n may be an animal: no runs, and both are said.
    expect(told("Tx{1|2}/{WT|KO}_{n1|n2}_{1|2}.tif")).toMatch(/one run; unread mark: .*1 2/);
  });
  it("BR, a biological replicate, is a run wherever it stands, as Rep is", () => {
    for (const names of ["exp/{WT|KO}/BR{1|2}/{1|2}.tif", "{WT|KO}/BR{1|2}/{1|2}.tif", "{WT|KO}_BR{1|2}_0{1|2}.tif", "{WT|KO}/BR{1|2}_{1|2}.tif", "Tx{1|2|3}/BR{1|2}/{WT|KO}/{1|2}.tif", "{20250310|20250317}/BR{1|2}/{WT|KO}_{1|2}.tif"]) {
      expect(runs(names), names).toEqual([2, 2, ["BR1", "BR2"]]);expect(runs(names.replace("BR", "Rep")), names).toEqual([2, 2, ["Rep1", "Rep2"]]);
    }
    expect(runs("{20250310/BR1|20250310/BR2|20250317/BR3}/{WT|KO}_{1|2}.tif")).toEqual([2, 3, ["BR1", "BR2", "BR3"]]);
  });
  it("strains that only have a number (zenodo.13880486) are not one group called by the folder of all images", () => {
    expect(read("Raw/{240713, BR1|240714, BR2|240714, BR3}, Y{1286|1288|1582}, SC, control, {1|2}.czi")).toMatchObject({groups: [], units: {count: 3}, maybeGroups: true});
    expect(read("Raw/{BR1|BR2}_control_{1|2}.czi")).toMatchObject({maybeGroups: false});
  });
  it("a step beside a sample counts no runs, and an n goes before a folder that says no more than a number", () => {
    for (const word of REPEATS.slice(1)) expect(read(`Tx{1|2|3}/${word}{1|2}/{WT|KO}/{1|2}.tif`).units.count, word).toBe(2);
    for (const folder of ["{1|2|3}", "Set{1|2|3}"]) expect(runs(`${folder}/N{1|2}/{WT|KO}/{1|2}.tif`)).toEqual([2, 2, ["N1", "N2"]]);
  });
  it("a number behind the name of what is compared is a further difference, and one that may count images or repeats is not", () => {
    for (const line of ["KO{1|2}", "KO_{1|2}", "KO#{1|2}", "sg{1|2}", "si{1|2}", "MKL{1|2}", "clone{1|2}"]) expect(read(`Rep{1|2|3}/${line}_{DMSO|ActD}/{1|2}.tif`).second, line).toHaveLength(2);
    // S-BIAD1563, S-BSST979, zenodo.5059552 and S-BIAD2388: plates, images, and repeats behind the names of the groups.
    for (const names of ["raw/2024-08-{19|20}/{N2|pdl-1}_pl{1|2}/00{1|2}.nd2", "{N2|rad-54}/spread_1_SI_00{2|3}_SIR_{1|2}.tif", "HeLa{L|S}_Control/WF{1|2|3}/Pos0.tif", "Rep{1|2}/{WT|KO}{1|2|3}/{1|2}.tif"]) expect(read(names).second, names).toEqual([]);
  });
  it("a technical repeat is no run", () => {expect(told("TR{1|2|3}/{WT|KO}/{1|2}.tif")).toMatch(/^WT\* \| KO; one run; unread mark: 1 2 3/);});
  it("the number of a line, a guide or a clone makes no run", () => {
    for (const word of ["KO", "KO_", "sg", "sh", "NCL", "MKL"]) expect(read(`${word}{1|2|3}/{DMSO|ActD}/{1|2}.tif`).units.count, word).toBe(1);
  });
  // What the study holds stands before the names.
  it("what is left unread there", () => check([
    ["zenodo.7005090: C is the control, P the compression", "{24hr|48hr}_{C1|C2|P1|P2}_{72|73|74}_MIP_ACB.tif", "no groups; one run; unread mark: C1 C2 P1 P2; unread word: 24hr 48hr; offered as 2 groups: C P"],
    ["S-BIAD1824: M is the mutant, W the wild type", "{104dpf/B6_104|211dpf/B8_211}_{M2|M4|W2|W4}_lb.tif", "no groups; one run; unread mark: M2 M4 W2 W4; unread word: 104dpf 211dpf; offered as 2 groups: M W"],
    ["zenodo.15795268: concentrations without a unit are the groups, the days a further difference", "{day1|day4|day7}-{1.95|3.91|62.5|control}.tif", "control* | 1.95 | 3.91 | 62.5 × day1 | day4 | day7; one run"],
  ]));
  it("what was read wrongly there, and is right since a number is never cut and one beside an unknown word is an amount", () => {for (const [study, names, expected] of [
    ["S-BIAD1666: per cent in a word, with a point and without", "{0.5percent/0.5percent|1.0percent/1percent|2.0percent/2percent|2.5percent/2.5percent|5percent/5percent|NoDiol/NoDiol}_image{1|2|3}_mask.png", "0.5percent | 1.0percent | 2.0percent | 2.5percent | 5percent | NoDiol; one run"],
    ["S-BIAD1269: doses with a unit that is not known", ["20230524_UV_unsync/WL UV - high density/{0 jcm2/CHO_unsync_UV-live-01-Scene-01-P10-A01|6 jcm2/CHO_unsync_UV-live-01-Scene-11-P1-A02|60 jcm2/CHO_unsync_UV-live-01-Scene-31-P10-A04}.czi",
      "20230620_unsync_UV_night/WL UV - high density/{0 jcm2/CHO_UV_live-01-Scene-01-P6-A01|6 jcm2/CHO_UV_live-01-Scene-11-P6-A02}.czi"], "0 jcm2 | 6 jcm2 | 60 jcm2 × UV_unsync | unsync_UV_night; 2 runs across groups: 20230524, 20230620; unread order: unsync_UV"],
  ] as Row[]) expect(told(names), study).toBe(expected);});
  it("what is read wrongly there, but not without a word", () => {
    const wrong: Row[] = [
      ["S-BIAD1687: four lines; A13 and A40 are put together", "{A13_treated_EGF_green_EGFR_pink_3|A13_untreated_EGF_green_EGFR_pink_1|A40_treated_EGF_green_EGFR_pink_3|A40_untreated_EGF_green_EGFR_pink 1|ME180_treated_EGF_green_EGFR_pink_1|ME180_untreated_EGF_green_EGFR_pink_1|VII11_treated_EGF_green_EGFR_pink_2|VII11_untreated_EGF_green_EGFR_pink_2}.nd2",
        "untreated* | treated × EGF_green_EGFR_pink | ME180 EGF green EGFR pink | VII11 EGF green EGFR pink; one run; unread mark: 11 180 A13 A40"],
      ["S-BIAD2124: without and with DUBi, of which the archive replaced the plus sign", "HeLaTrex-PARP12_-doxy_NT_{-DUBi|_DUBi|_DUBi__PARPi}_{1|2|3|4}.czi", "HeLaTrex-PARP12_-doxy_NT__DUBi | HeLaTrex-PARP12_-doxy_NT__DUBi__PARPi; one run; unread mark: -DUBi"],
      ["zenodo.5012410: each folder is an embryo; Exp1 and Exp2 are how its file is called", "ShapeCC/{MT2/Exp1|MT3/Exp1|MT4/Exp2|MT5/Exp2|WT2/Exp1|WT3/Exp2|WT4/Exp2|WT5/Exp2}.TIF", "WT* | MT; 2 runs across groups: Exp1, Exp2; unread mark: 2 3 4 5"],
      ["S-BIAD419: before and after in four pigs, two lobes of the lung; a misspelt name is a group of its own", "Pig_{10_LU_ECMO|10_RL_Baseline|11_LL_ECMO|11_RL_Baseline|12_LL_EMO|12_RL_Baseline|13_LL_ECMO|13_RL_Baseline}_END.vsi", "LL_ECMO | LL_EMO | LU_ECMO | RL_Baseline; 4 animals across groups: Pig_10, Pig_11, Pig_12, Pig_13"],
      ["S-BIAD1162: a misspelt word beside the right one", "{WT|KO}_{non-irradiated|irradiated|irrdiated}_{5447|5446}_kidney.tif", "non-irradiated* | irradiated | irrdiated × KO | WT; one run"],
    ];
    for (const [study, names, expected] of wrong) expect(told(names), study).toBe(expected);
  });
});

describe("the studies of the second evaluation, read once after the rules were frozen", () => {
  it("what is read as it was written down", () => check([
    ["S-BIAD808, mice numbered from 1 in each group", ["KOCasp1/KOCasp{1|2|3|4|5}.tif", "{PBS/PBS|WT/WT}{1|2|3|4|5}.tif"], "KOCasp1 | PBS | WT; one run; unread word: KOCasp"],
    ["S-BSST979, mutants of one, two and three genes", ["AV776-spo-11 1|2", "N2 1|3", "TG3319 1|2", "rad-54.L-spo-11-rad-54.B 2|4", "spo-11-rad-54.B 2|3"].map(name => `2021-05-23_${name.replace(" ", "_rbRAD-51_chHTP-3_gpSUN-1S24Pi_gonad_{")}}_fused_bottom_max.tif`),
      "N2 | spo-11-rad-54 | TG3319 | AV776-spo-11 | rad-54.L-spo-11-rad-54; one run"],
    ["S-BIAD1666, chemicals whose names begin with a number", ["NoRNA/ProcessedDataAndMasks/{12CHD/19|12CHD/20|14BD/7|14BD/8|NoDiol/1|NoDiol/3}.png", "polyU_RNA/ProcessedDataAndMasks/{12CHD/12CHD|14BD/14BD|NoDiol/NoDiol}_image{1|2|3}_mask.png"],
      "12CHD | 14BD | NoDiol × NoRNA | polyU_RNA; one run"],
    ["zenodo.13880486, a replicate a day", "{230607, BR1|240713, BR2}, Y1288, SC, 12h, {control|IAA}, {1|2|3}.czi", "control* | IAA; 2 runs across groups: BR1, BR2"],
    ["S-BIAD1266, N is the culture and n the cell", ["N1_{miR153|miRCon}_{Sham|iLTP}_n{1|2|3}", "N2_{miR153|miRCon}_{Sham|iLTP}_n{13|14|15}", "N3_{miR153|miRCon}_{Sham|iLTP}_n{25|26|27}"].map(name => `Fig.5D-E_${name}.Project Maximum Z_XYc<488|561|640>.tif`),
      "Sham* | iLTP × miR153 | miRCon; 3 runs across groups: N1, N2, N3; unread mark: n1 n2 n3 n13 n14 n15 n25 n26 n27"],
    ["zenodo.22667171, four days", ["220618/{WT_dazl_cyclinB1_1|d6_dazl_cyclinB1_1|d6+11_dazl_cyclinB1_1}", "220904/{WT_dazl_cyclinB1_12|d6_dazl_cyclinB1_6|d6+11_dazl_cyclinB1_14}", "230114/{WT_dazl_cyclinB1_22|d6_dazl_cyclinB1_16|d6+11_dazl_cyclinB1_27}"].map(name => `oocyte_zstacks_${name}.tif`),
      "WT* | d6 | +11; 3 runs across groups: 220618, 220904, 230114"],
    ["S-BIAD491, a numbered folder for each field and a file for each plane", "{Whi5mRNA|control}/{01tif_files/01|03tif_files/03|04tif_files/04}_h0b0t0z<0|1|2>c0x0-512y0-512.tif", "control* | Whi5mRNA; one run; unread mark: 01 03 04"],
    ["S-BIAD3060", ["{1|2}", "3"].map((run, at) => `U-ExM PfPEARLiKD-PfSFA2iKO Biological Replicate ${run}/UExM PfPEARLiKD-PfSFA2iKO NHS-Ester RbGAP45 MsTub SYTOX {ATc|NoATc|Rapa}_{03|${at ? "01" : "05"}}.tif`),
      "ATc | NoATc | Rapa; 3 runs across groups: Replicate 1, Replicate 2, Replicate 3"],
    ["S-BIAD2528, the number that the microscope gives to a file is no experiment", ["AfadincKO_CagTdtomRetro/Experiment-{452|453|454}.czi", "C57Bl6_CagTdtomRetro/Experiment-{449|450|451}.czi"], "AfadincKO | C57Bl6; one run; unread unit: Experiment-449 Experiment-450 Experiment-451 Experiment-452 Experiment-453 Experiment-454"],
  ]));
  it("what is left unread there", () => check([
    ["zenodo.13375846: the dorsal and the ventral side", ["LEPI_WHI_{001|002|003}_{D|V}.svs", "LEPI_WHI_{287|436}_{D1|D2|D3|V1|V2|V3}.svs"], "no groups; one run; unread mark: D1 D2 D3 V1 V2 V3; unread mark: 001 002 003 287 436"],
    ["zenodo.13880486: strains by a number of the laboratory", "{BR1-230603|BR2-240621|BR3-240621}/transversal/data/{Y1288|Y1439|Y1440},SC,30h,control,{1|2|3}.czi", "no groups; 3 runs: BR1, BR2, BR3; unread mark: Y1288 Y1439 Y1440"],
    ["zenodo.5045374: S is a muscle like the others", ["Pig 1", "Pig 2", "Pig 3"].flatMap(pig => ["EDL", "PL", "S"].map(muscle => `${pig}/${pig} ${muscle}/raw_images/${pig} ${muscle} <TRITC>-BTX SV22H3${pig === "Pig 2" ? "" : " "}{001|002}.nd2`)),
      "EDL | PL; 6 without a group; 3 animals across groups: Pig 1, Pig 2, Pig 3; unread mark: 3 3001 3002"],
  ]));
  it("what is read wrongly there, but not without a word", () => {
    const wrong: Row[] = [
      ["S-BIAD2807: a word that only one of the experiments has is no further difference", ["Exp1-20241015/Supp-Fig5_Exp1-20241015_{wa|wb|xb}-A1-{02|03}.tif", "Exp2-20251009/Supp-Fig5_Exp2-20251009_Dox1-{wa|wb|xb}-A{01|02}.tif", "Exp3-20251013/Supp-Fig5_Exp3-20251013_{wa|wb|xb}-{02|03}.tif"],
        "wa | wb | xb × Supp-Fig5 | Supp Fig5 Dox1; 3 runs across groups: Exp1, Exp2, Exp3; unread mark: 02 03 A1; unread place: A01 A02"],
      ["zenodo.5059552: two coverslips with a Roman numeral", ["20160725", "20160731"].flatMap(day => ["Control", "shTRF1"].map(line => `Samples ${day}/HeLaS_${line}/20160804_${line}_53BP1_IF_FISH_${day}_{I_1|I_2|II_20|II_21}.lsm`)), "Control* | shTRF1 × 53BP1 IF FISH I | 53BP1 IF FISH II; 2 runs across groups: 20160725, 20160731"],
      ["S-BIAD3059: twelve patients of two cohorts", ["EXT-{F|G|H|L}_{1|2|3}.tif", "PAT-{1|2|3|4|5}_{1|2|3}.tif"], "EXT-F | EXT-G | EXT-H | EXT-L | PAT-1 | PAT-2 | PAT-3 | PAT-4 | PAT-5; one run"],
      ["S-BIAD2528: ages like P7", ["P7/Repeat_Recoverin", "P14/Repeat_Recoverin", "P28"].map(folder => `${folder}/Afadin{Ctrl|cKO}_${folder.split("/")[0]}_rbRecoverin_gtChx10_msSMI32_{1|2}.czi`),
        "AfadincKO | AfadinCtrl | Repeat_Recoverin AfadincKO | Repeat_Recoverin AfadinCtrl × P7 | P14 | P28; one run"],
    ];
    for (const [study, names, expected] of wrong) expect(told(names), study).toBe(expected);
  });
  // The two selections of 67 in which groups were put together and nothing said so. A correction of the rules shows here. All names of
  // S-BIAD1261 together tell it today, by a second number; these few do not.
  it("what is put together there without a word", () => {
    const silent: Row[] = [
      ["zenodo.10553084: 0D, 3D and 7D are one group beside 14D and 30D, and only the numbers of the animals are told", "Td{066_0D|080_0D|071_3D|072_3D|012_7D|062_7D|020_14D|025_14D|033_30D|043_30D}_MCAO_Ipsi.tif", "Td MCAO Ipsi | Td 14D MCAO Ipsi | Td 30D MCAO Ipsi; one run; unread mark: 012 020 025 033 043 062 066 071 072 080"],
      ["S-BIAD1261: the doses are one group; their number is told, but the 1 of a slice (MMF 1) is the same as that of a dose (MMF 1 1)", ["2018.11.16/OGD/OGD 16.11.18 KH {OB|MMF} {1|2|3}/<DAPI>.tif", "2020.12.04/OGD/KH {MMF 1|MMF 3} {1|2|3}/<DAPI>.tif"], "MMF | OB; one run; unread unit: 2018.11.16 2020.12.04; unread mark: 1 2 3; offered as 3 runs: 1 2 3"],
    ];
    for (const [study, names, expected] of silent) expect(told(names), study).toBe(expected);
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
    expect(told("{sham|SNI}_mouse{1|2}_{left|right}_{1|2}.tif")).toBe("sham* | SNI; 4 animals: mouse1, mouse2; unread word: left right");
  });
  it("the two sides are of one body, and so are before and after: a label says which, a number may count the pictures and is offered", () => {
    const [right, left, circled] = ["\u53f3", "\u5de6", "{\u2460|\u2461|\u2462}"], both = `${right} | ${left}`;
    check([
      ["both hind legs of six mice", `{\u2460|\u2461|\u2462|\u2463|\u2464|\u2465}{${right}|${left}}.tif`, `${both}; 6 animals across groups: \u2460, \u2461, \u2462, \u2463, \u2464, \u2465`],
      ["several images of each side", `${circled}{${right}|${left}}_{1|2}.tif`, `${both}; 3 animals across groups: \u2460, \u2461, \u2462`], ["one side of one is missing", [`${circled}{${right}|${left}}.tif`, `\u2463${right}.tif`], `${both}; 4 animals across groups: \u2460, \u2461, \u2462, \u2463`],
      ["a folder for each body", `{1|2|3}/{${right}|${left}}.tif`, `${both}; 3 animals across groups: 1, 2, 3`], ["legs by their name", "{\u2460|\u2461}{\u53f3\u811a|\u5de6\u811a}.tif", "\u53f3\u811a | \u5de6\u811a; 2 animals across groups: \u2460, \u2461"],
      ["a number in front", "{1|2|3}_{left|right}.tif", "left | right; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3"], ["the same numbers behind both sides", `{${right}|${left}}{1|2|3}.tif`, `${both}; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3`],
      ["S-BIAD464, both sides of a leaf of each plant", ["2R_leaf_10_in_left-Extended Depth of Focus-180", "2R_leaf_10_in_right-Extended Depth of Focus-179", "3R_leaf_14_in_left-Extended Depth of Focus-159", "3R_leaf_14_in_right-Extended Depth of Focus-158", "4R_leaf_12_in_left-Extended Depth of Focus-88", "4R_leaf_12_in_right-Extended Depth of Focus-87"].map(name => `estradiol/exp3/plant_${name}.czi`),
        "left | right; 1 run across groups: exp3; unread mark: 2R 3R 4R; offered as 3 animals: 2R 3R 4R"],
      ["patients", "P{1|2|3}_{before|after}.tif", "before | after; one run; unread mark: P1 P2 P3; offered as 3 animals: P1 P2 P3"], ["treatments", "{1|2|3}_{\u6cbb\u7642\u524d|\u6cbb\u7642\u5f8c}.tif", "\u6cbb\u7642\u524d | \u6cbb\u7642\u5f8c; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3"],
    ]);
  });
  it("numbers that go on differently on both sides, that count nothing, or that stand behind before and after stay what they are", () => check([
    ["zenodo.3985099, the pictures of each side of a section", ["4KI1B{1|2|3|4}L_C<1|2|3>.tif", "4KI1B{1|2|3|4|5|6}R_C<1|2|3>.tif"], "4KI1B L | 4KI1B R; one run; unread mark: 1 2 3 4 5 6"], ["more images of one side", ["\u53f3{1|2|3|4|5|6|7|8}.tif", "\u5de6{1|2|3|4|5}.tif"], "\u53f3 | \u5de6; one run"],
    ["doses", "{5|10|50}_{left|right}.tif", "left | right; one run; unread mark: 5 10 50"], ["images before and after", "{before|after}_{1|2|3}.tif", "before | after; one run"], ["runs", "Rep{1|2}/{\u2460|\u2461}{\u53f3|\u5de6}.tif", "\u53f3 | \u5de6; 2 runs across groups: Rep1, Rep2; unread mark: \u2460 \u2461"],
    ["morning and afternoon", "{1|2|3}_{\u5348\u524d|\u5348\u5f8c}.tif", "\u5348\u524d | \u5348\u5f8c; one run; unread mark: 1 2 3"],
  ]));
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
    expect(told("exp {1|5}/slide {1|2}/{WT|KO}_{1|2}.tif")).toBe("WT* | KO; 2 runs across groups: exp 1, exp 5; unread place: slide 1 slide 2");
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

describe("what is put together is said", () => {
  it("whatever differs among the images of a group and was not used is named; only the count of the images is not", () => check([
    ["times beside the panels of a figure, of which one is called 3H", ["Figure3C/{WT|KO}_{0h|3h}.tif", "Figure3H/{WT|KO}_{0h|3h}.tif"], "WT* | KO × 0h | 3h; one run; unread mark: Figure3C Figure3H"],
    ["a letter behind a number that may be a unit", "{WT|KO}_{3a|3b|3h}.tif", "WT* | KO; one run; unread mark: 3a 3b 3h"],
    ["letters with a number, also at the end", "{WT|KO}_m{1|2|3}.tif", "WT* | KO; one run; unread mark: m1 m2 m3"], ["", "{WT|KO}#{1|2|3}.tif", "WT* | KO; one run; unread mark: #1 #2 #3"],
    ["a letter before the count, and behind it", "{WT|KO}_{A|B}{1|2}.tif", "WT* | KO; one run; unread mark: A1 A2 B1 B2"], ["", "{WT|KO}_{1|2}{a|b}.tif", "WT* | KO; one run; unread mark: 1a 1b 2a 2b"],
    ["a number before the words", "{1|2|3}_{WT|KO}.tif", "WT* | KO; one run; unread mark: 1 2 3"],
    ["a sign that may be a hyphen", "{ctrl|drug}_{-dox|_dox}_{1|2}.tif", "ctrl* | drug; one run; unread mark: -dox"], ["alone it tells no groups", "WT_{-dox|_dox}_{1|2}.tif", "no groups; one run; unread mark: -dox"],
    ["wells, dishes, slides and sections", "{WT|KO}_slide{1|2}_section{1|2}_{1|2}.tif", "WT* | KO; one run; unread place: slide1 slide2; unread place: section1 section2"],
    ["frames of a film", "{WT|KO}_t{01|02|10}_{1|2}.tif", "WT* | KO; one run; unread mark: t01 t02 t10"], ["a letter behind a region", "{WT|KO}_region {14M|7C}_{1|2}.tif", "WT* | KO; one run; unread mark: region 7C region 14M"],
    ["a magnification that only some names have", "{WT|KO}_{1|2}.tif ; {WT|KO}_{3|4}_40x.tif".split(" ; "), "WT* | KO; one run; unread mark: 40x"],
    ["the size of a picture", "{WT|KO}_{512x512|1024x1024}_{1|2}.tif", "WT* | KO; one run; unread word: 512x512 1024x1024"],
    ["figures", "{Fig 4A|Fig 4B}/{WT|KO}_{1|2}.tif", "WT* | KO; one run; unread mark: Fig 4A Fig 4B"],
    ["a file that leaves out the name of its folder says the same", ["{WT_dox|KO_dox}/{1|2}.tif", "KO_dox/KO_dox_{3|4}.tif"], "WT* | KO; one run"],
    ["but not a word that the folder of all has", "utag_v2/KDM5B_{UTag_|}{1|2}.tif", "KDM5B | KDM5B_UTag; one run"],
    ["the colours of pictures that the plan leaves alone, as nothing else tells them", "{WT|KO}_{DAPI_1|GFP_2}.tif", "WT* | KO; one run; unread word: DAPI GFP"],
    ["but not one colour written in two ways", "{WT|KO}/{1/DAPI|2/dapi|3/DAPI}.tif", "WT* | KO; one run"],
    ["the count at the end, positions and the time of the day", "{WT|KO}/2024-01-05_12-30-4{1|2}_Pos{0|1}_{1|2}.tif", "WT* | KO; one run"],
  ]));
  it("an image that does not say the further difference has none, and more groups than an experiment can hold are not read", () => {
    const {second, fields} = read(["{WT|KO}_{20x|40x}_{1|2}.tif", "WT_{7|8}.tif"]);
    expect(second).toEqual(["20x", "40x"]);
    expect([...fields].flatMap(([id, own]) => own.second === null ? [id] : [])).toEqual(["WT_7.tif", "WT_8.tif"]);
    const genes = (count: number) => read(Array.from({length: count}, (_, at) => `${String.fromCharCode(97 + at % 26, 97 + Math.floor(at / 26))}gene_{1|2}.tif`));
    expect(genes(100).groups).toHaveLength(100);
    const many = genes(101);
    expect([many.groups, many.control, many.unread.map(({marks}) => marks.length)]).toEqual([[], null, [101]]);
  });
  it("no two groups have the same name, also where the screen shows the first 80 characters", () => {
    const long = `${"a very long description of the preparation ".repeat(3)}with`, {groups} = read(`{${long} drug|${long}out drug}/{1|2}.tif`);
    expect(new Set(groups.map(group => group.slice(0, 80))).size).toBe(2);
    expect(Math.max(...groups.map(group => group.length))).toBeLessThanOrEqual(80);
  });
});

describe("one name in several spellings", () => {
  it("case, a blank, a hyphen and an underscore make no other word, also where some write it in one piece", () => {
    expect(told("{lymph node|lymphnode|Lymph-Node|spleen}_{1|2}.tif")).toBe("spleen | lymph node; one run");
    expect(told("{WT|wt|KO}_{1|2}.tif")).toBe("WT* | KO; one run");
    expect(told("{noVirus|no virus|virus}_{1|2}.tif")).toBe("no virus | virus; one run");
    // Between two numbers they do.
    expect(told("{0.5uM|5uM}_{1|2}.tif")).toBe("0.5uM | 5uM; one run");
  });
  it("a misspelt word beside the right one is a group of its own; the control is the one that is spelt rightly", () => {
    expect(told("{control|contorl|treated}_{1|2}.tif")).toBe("control* | contorl | treated; one run");
    expect(told("{contorl|treated}_{1|2}.tif")).toBe("contorl* | treated; one run");
  });
  it("a number written on to a word is part of a name where it does not count: genes, strains, drugs; not on samples", () => check([
    ["", "{ATG7 KO|ATG13 KO|FIP200|WT}_{1|2}.tif", "WT* | ATG7 KO | ATG13 KO | FIP200; one run"], ["", "{CD3|CD4|CD8}_{1|2}.tif", "CD3 | CD4 | CD8; one run"], ["", "{SU5402|SU11274}_{1|2}.tif", "SU5402 | SU11274; one run"], ["", "{Wnt3a|Wnt5a|Wnt7a}_{1|2}.tif", "Wnt3a | Wnt5a | Wnt7a; one run"],
    ["", "{WT710|WT713|KO709|KO712}_{1|2}.tif", "WT* | KO; one run; unread mark: 709 710 712 713"], ["", "{ctrl|drug A|drug B}_{1|2}.tif", "ctrl* | drug A | drug B; one run"],
    ["the stages of an embryo", "{WT|KO}_{2-cell|4-cell}_{1|2}.tif", "WT* | KO × 2-cell | 4-cell; one run"],
  ]));
});

describe("sets, ranges and pictures of pictures", () => {
  it("numbered sets are runs where folders hold the same groups, else a mark that is offered", () => check([
    ["", "{Set 1|Set 2}/{WT|KO}_{1|2}.tif", "WT* | KO; 2 runs across groups: Set 1, Set 2"], ["", "{Batch II|Batch IV}/{ctrl|drug}/{1|2}.tif", "ctrl* | drug; 2 runs across groups: Batch II, Batch IV"], ["", "{Exp I|Exp II}/{ctrl|drug}_{1|2}.tif", "ctrl* | drug; 2 runs across groups: Exp I, Exp II"],
    ["", "{WT|KO}_set{1|2}_{1|2}.tif", "WT* | KO; one run; unread mark: set1 set2; offered as 2 runs: set1 set2"], ["", "{WT|KO}/Set {1|2}/{1|2}.tif", "WT* | KO; one run; unread mark: Set 1 Set 2; offered as 2 runs: Set 1 Set 2"],
    ["a Roman numeral that is part of a name", "{collagen I|collagen IV}_{1|2}.tif", "collagen I | collagen IV; one run"],
  ]));
  it("several numbers are no run and no animal", () => check([
    ["", "replicates1-3/{ctrl|drug}_R{1|2|3}_{1|2}.tif", "ctrl* | drug; 3 runs across groups: R1, R2, R3"],
    ["", "{ctrl|drug}_{embryo 1&2|embryo 3&4}_{1|2}.tif", "ctrl* | drug; one run; unread mark: embryo 1&2 embryo 3&4"],
  ]));
  it("a picture that shows another one again has no group, whatever is the original", () => check([
    ["", ["{WT|KO}_{1|2}.tif", "{WT|KO}_{1|2}_crop.tif"], "WT* | KO; 4 without a group; one run; unread word: crop"], ["", ["{WT|KO}_{1|2}.tif", "masks/{WT|KO}_{1|2}_mask.tif"], "WT* | KO; 4 without a group; one run; unread word: masks mask"],
    ["", "{raw|processed}/{WT|KO}_{1|2}.tif", "WT* | KO; 4 without a group; one run; unread word: processed"], ["", ["{WT|KO}_{1|2}.tif", "{WT|KO}_{1|2}_3D.tif"], "WT* | KO; 4 without a group; one run; unread word: 3D"],
    ["an enlarged one need not have the number of its original", ["{WT|KO}_{1|2}.tif", "zoom/{WT|KO}_{7|8}.tif"], "WT* | KO; 4 without a group; one run; unread word: zoom"],
    ["without an original they are the images", "{WT|KO}_{1|2}_crop.tif", "WT* | KO; one run"],
  ]));
  it("a picture with the name of another field shows it once more: in a second format, or with all colours in one", () => check([
    ["S-BIAD1104, exported beside the files of the microscope", "5A/{ant|dif1|ino|WT}.{nd2|tif}", "WT* | ant | dif1 | ino; 4 without a group; one run; unread word: .tif"],
    ["S-BIAD2437, the overlay that is saved beside the colours", ["{ATG13|ATG7} KO Crystal 4x_<ch00|ch01|ch02>.tif", "{ATG13|ATG7} KO Crystal 4x.tif"].map(name => `Figure 5/5A/${name}`), "ATG7 | ATG13; 2 without a group; one run; unread word: ATG7 KO Crystal 4x.tif ATG13 KO Crystal 4x.tif"],
    ["zenodo.15050478, a photograph and a separator too many", ["{MCF7|HeLa}_P1_CellMask_NucBlue_{001|002}.{nd2|JPG}", "{MCF7|HeLa}_P1_CellMask_NucBlue{.JPG|_.nd2}"], "HeLa | MCF7; 6 without a group; one run; unread word: .JPG"],
    ["the colours of a picture that the microscope's own file holds", ["{WT|KO}_{1|2}.czi", "{WT|KO}_{1|2}_<ch00|ch01>.tif"], "WT* | KO; 4 without a group; one run; unread word: .tif"],
    ["zenodo.6383117, one colour beside the whole picture", ["{GDAP1_wt|GDAP1_R120W}_63X_{1|2}.tif", "{GDAP1_wt|GDAP1_R120W}_63X_{1|2}_channel594.tif"], "wt* | R120W; 4 without a group; one run; unread word: channel594"],
    ["the index that MetaMorph writes is no picture", ["{WT|KO}_{1|2}_<w1DAPI|w2GFP>.TIF", "{WT|KO}_{1|2}.nd"], "WT* | KO; 4 without a group; one run; unread word: .nd"],
    ["other images in another format", ["{WT|KO}_{1|2}.nd2", "{WT|KO}_{3|4}.tif"], "WT* | KO; one run"], ["numbers that only look alike", ["{WT|KO}_1-1.nd2", "{WT|KO}_11.tif"], "WT* | KO; one run; unread mark: 1 11"],
    ["exported into a folder of its own", ["WT_1", "WT_2", "KO_1", "KO_2"].flatMap(name => [`${name}.czi`, `${name}/${name}_<ch00|ch01>.tif`]), "WT* | KO; 4 without a group; one run; unread word: .tif"],
  ]));
});

describe("what the plan reads as a colour, a height or a time is no group and no run", () => {
  it("its cut is taken as it is: what is left of the folders and the name, and what was taken out", () => {
    const paths = ["day 1/WT_DAPI_z001.tif", "day 1/WT_GFP_z001.tif", "day 1/KO/GFP/x_1.tif", "KO_mouse1.czi"], rest = restOf(paths);
    expect(paths.map(path => rest.get(path))).toEqual([{names: ["day 1", "WT"], taken: "DAPI z1"}, {names: ["day 1", "WT"], taken: "GFP z1"}, {names: ["day 1", "KO", "x_1"], taken: "GFP"}, undefined]);
  });
  it("a plus or a minus at an end of the name stays, also where the colour beside it is cut out", () => {
    const rest = restOf(["-Dox_1.tif", "+Dox_1.tif", "-_-_1_DAPI.tif", "+_-_1_DAPI.tif", "Dox-_DAPI.tif", "Dox+_DAPI.tif", "DAPI_-Dox.tif", "WT - DAPI.tif", "WT-DAPI.tif"]);
    expect([...rest.values()].map(({names}) => names.join("/")).sort()).toEqual(["+Dox_1", "+_-_1", "-Dox", "-Dox_1", "-_-_1", "Dox+", "Dox-", "WT", "WT"].sort());
    // Genotypes as the name of a file can hold them, which has no slash.
    expect(told("{+_+|+_-|-_-}_{1|2|3}.tif")).toBe("+_+* | +_- | -_-; one run");
    expect(told("{+\uff0f+|-\uff0f-}_{1|2|3}.tif")).toBe("+\uff0f+* | -\uff0f-; one run");
    expect(told("{++|+-|--}_{1|2|3}.tif")).toBe("++* | +- | --; one run");
    // What the cells have is no colour of the file, and the signs of two words are no genotype.
    expect(told("{Edu-_RFP-|Edu+_RFP+}_({1|2|3}).tif"), "zenodo.4248921").toBe("Edu-_RFP- | Edu+_RFP+; one run");
    check([
      ["without and with", "{+Dox|-Dox}_{1|2|3}.tif", "-Dox | +Dox; one run"], ["a minus that may be a hyphen", "{Dox|-Dox}_{1|2|3}.tif", "no groups; one run; unread mark: -Dox"],
      ["beside a colour", "{WT|KO}_{Dox+|Dox-}_<DAPI|GFP>.tif", "WT* | KO × Dox- | Dox+; one run"],
    ]);
  });
  it("a field is one entry with all its files", () => check([
    ["colours and heights", "Rep{1|2}/{WT|KO}_{1|2}_z<0|1|2>_<DAPI|GFP>.tif", "WT* | KO; 2 runs across groups: Rep1, Rep2"],
    ["times that are frames", "{WT|KO}_{1|2}_t<001|002|010>.tif", "WT* | KO; one run"], ["but not hours of a treatment", "{WT|KO}_{0h|24h}_{1|2}_<DAPI|GFP>.tif", "WT* | KO × 0h | 24h; one run"],
    ["the forms that a program writes", "{WT|KO}/r0{1|2}c01f01p01-<ch1|ch2>sk1fk1fl1.tiff", "WT* | KO; one run; unread place: r01 r02"],
    ["a folder for each image, with files called by their marker alone", "{WT|KO}/{m1|m2|m3}/{1|2}/<DAPI|GFAP|Iba1>.tif", "WT* | KO; one run; unread mark: m1 m2 m3; offered as 6 animals: m1 m2 m3"],
    ["such folders, and runs", "exp{1|2|3}/{WT|KO}_{1|2}/<DAPI|GFAP|Iba1>.tif", "WT* | KO; 3 runs across groups: exp1, exp2, exp3"],
    ["S-BIAD1261, one day: a folder for each slice", "2019.03.07/{Kontrolle|OGD}/{Hippo|KH} {MMF 10|MMF 12.5|OB} {1|2}/<DAPI|PI>.tif", "OB | MMF 10 | MMF 12.5 × Kontrolle · Hippo | Kontrolle · KH | OGD · Hippo | OGD · KH; one run"],
  ]));
  it("colours that the plan does not decide are told, or kept apart, and never are the groups beside others", () => check([
    ["S-BIAD1246, a channel written on to a number", ["{con|pal}{1|2}c{1|2|3}.tif", "pal_pk27c3 ({1|2|3}).tif"], "con* | pal | pal_pk27; one run; unread mark: c1 c2 c3"],
    ["zenodo.20747680", ["{yAT2487-24h-2|yAT2487-expo-6|yAT3110-expo-4}_{w1GFP-Cam-c-Mos|w2Trans-Cam-C-Mos}.TIF", "yAT2487-7days-4_{w1Trans-Cam-C-Mos|w2GFP-Cam-c-Mos}.TIF"], "yAT2487-24h-2 | yAT2487-7days-4 | yAT2487-expo-6 | yAT3110-expo-4; one run; unread word: w1GFP w1Trans w2GFP w2Trans"],
    ["zenodo.5059552", ["Control_A488", "Control_A647", "shTRF1_A488", "shTRF1_A647"].flatMap(name => ["WF1", "WF2"].map(field => `HeLaL_${name.split("_")[0]}/HeLaL_${name}_${field}/HeLaL_${name}_${field}_MMStack_Pos0.ome.tif`)), "Control* | shTRF1; one run; unread mark: 1 2; unread word: A488 A647"],
  ]));
});
describe("names as people write them every day, here in Japan", () => {
  const [control, drug, right, left, normal, patient, day] = ["\u5bfe\u7167", "\u85ac", "\u53f3", "\u5de6", "\u6b63\u5e38", "\u60a3\u8005", "\u65e5"];
  it("one character of a script without capitals is a whole word; a letter is an initial, which is only offered", () => check([
    ["a control and a drug", `{${control}|${drug}}{1|2|3}.tif`, `${control}* | ${drug}; one run`], ["two sides", `{${right}|${left}}{1|2|3}.tif`, `${right} | ${left}; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3`],
    ["days", `{WT|KO}{3${day}|7${day}}_{1|2}.tif`, `WT* | KO × 3${day} | 7${day}; one run`], ["minutes and hours", "{30\u5206|2\u6642\u9593}_{1|2}.tif", "30\u5206 | 2\u6642\u9593; one run"],
    ["the young and the old", "{Y|O}{1|2|3}.tif", "no groups; one run; unread mark: O1 O2 O3 Y1 Y2 Y3; offered as 2 groups: O Y"],
  ]));
  it("a number in front of a word that is written on to it is told, and the word is read", () => check([
    ["circled numbers", `{\u2460|\u2461|\u2462}{${right}|${left}}.tif`, `${right} | ${left}; 3 animals across groups: \u2460, \u2461, \u2462`], ["numbers", `{1|2|3}{${right}|${left}}.tif`, `${right} | ${left}; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3`],
    ["the letters of the sides", "{1|2|3}{R|L}.tif", "L | R; one run; unread mark: 1 2 3; offered as 3 animals: 1 2 3"], ["groups", `{1|2|3}{${control}|${drug}}.tif`, `${control}* | ${drug}; one run; unread mark: 1 2 3`], ["groups in small letters", "{1|2}{wt|ko}.tif", "wt* | ko; one run; unread mark: 1 2"],
    ["a run and its groups in one word", "Rep{1|2}{WT|KO}_{1|2}.tif", "WT* | KO; 2 runs across groups: Rep1, Rep2"], ["a side behind the number of a group", `{WT|KO}{1|2}${right}.tif`, "WT* | KO; one run"],
  ]));
  it("a number that is a part of the word or its amount stays with it", () => check([
    ["S-BIAD1666, chemicals", "Figure 1/1F/ProcessedDataAndMasks/{12CHD|12HD|14BD|15PD|16HD|25HD}/image{1|2}_mask.png", "12CHD | 12HD | 14BD | 15PD | 16HD | 25HD; one run"],
    ["S-BIAD1293, times", "U2OS_10Tcells_{4|15|30}min{Ctrl|AL140|KB51}_PM_Endo_ER_B2-4_{01|02}.tif", "Ctrl* | AL140 | KB51 × 4min | 15min | 30min; one run"],
    ["S-BIAD584, a mixture", ["1eGFP-AFF4-IDR+{1|2|5}mCherry-SPT5-CTR", "{2|5}eGFP-AFF4-IDR+1mCherry-SPT5-CTR"].map(name => `${name}/G{1|2}.zvi`), "1eGFP-AFF4-IDR+1mCherry | 1eGFP-AFF4-IDR+2mCherry | 1eGFP-AFF4-IDR+5mCherry | 2eGFP-AFF4-IDR+1mCherry | 5eGFP-AFF4-IDR+1mCherry; one run; unread mark: G1 G2"],
    ["doses without a unit do not count", "{1|5|10}{PTX|DTX}_{1|2}.tif", "1DTX | 1PTX | 5DTX | 5PTX | 10DTX | 10PTX; one run"], ["a unit that the words begin with", "{1|2}h{ctrl|drug}_{1|2}.tif", "1hctrl | 1hdrug | 2hctrl | 2hdrug; one run"],
    ["letters that count", "{1a|1b|2a|2b}_{WT|KO}.tif", "WT* | KO; one run; unread mark: 1a 1b 2a 2b"],
  ]));
  it("the rows of a plate are no groups, however few they are and whatever stands between them and their columns", () => {
    // As an InCell writes them: two rows, two rows with a gap, and beside groups that the folders tell.
    expect(told("{B|C} - {02|03}(fld {1|2} wv <UV - DAPI|Blue - FITC>).tif")).toBe("no groups; one run; unread place: B - 02 B - 03 C - 02 C - 03");
    expect(told("230622/{C|E} - {02|11}(fld 1).tif")).toBe("no groups; one run; unread place: C - 02 C - 11 E - 02 E - 11");
    expect(told("{WT|KO}/{B|C} - {02|03}(fld 1).tif")).toMatch(/^WT\* \| KO; one run/);
    for (const names of ["{B|C}-{02|03}_f{1|2}.tif", "{B|C}_{02|03}.tif", "{B|C} {2|3}.tif"]) expect(told(names), names).toMatch(/^no groups; one run; unread mark: /);
    // Letters that stand apart are initials, and one behind a word belongs to it.
    expect(told("{C|P}_{01|02|03}.tif")).toMatch(/^C \| P;/);expect(told("{ctrl|drug A|drug B} - {01|02}.tif")).toMatch(/^ctrl\* \| drug A \| drug B;/);
  });
  it("a word for a person that takes turns with another word is a group, and its numbers are told and offered as persons", () => check([
    ["one image each", `{${normal}|${patient}}{1|2|3}.tif`, `${normal}* | ${patient}; one run; unread mark: 1 2 3`], ["several images each", `{${normal}|${patient}}{1|2|3}_{1|2}.tif`, `${normal}* | ${patient}; one run; unread mark: 1 2 3; offered as 6 animals: 1 2 3`],
    ["folders", "{control|patient} {1|2|3}/{a|b}.tif", "control* | patient; one run; unread mark: 1 2 3; offered as 6 animals: 1 2 3"],
    ["FISH is a method", "{FISH|IF}_{1|2|3}.tif", "FISH | IF; one run"], ["two words for animals", "{mouse|rat}{1|2}.tif", "no groups; 4 animals: mouse1, mouse2, rat1, rat2"], ["the persons of all images", `${patient}{1|2|3}_{${control}|${drug}}.tif`, `${control}* | ${drug}; 3 animals across groups: ${patient}1, ${patient}2, ${patient}3`],
    ["one number in common is not enough", `{${normal}1|${patient}1|${patient}2}_{1|2}.tif`, `no groups; one run; unread word: ${normal}; unread unit: ${patient}1 ${patient}2; unread mark: 1`],
  ]));
});
describe("one reading for the colours, the places, the groups, the runs and the animals", () => {
  it("a word is one thing: what the plan takes for a colour, or knows for one, is no group, no level, no run and no animal", () => {
    for (const names of ["{WT|KO}_{1|2}_<DAPI|GFP>.tif", "<DAPI|GFP>/{WT|KO}_{1|2}.tif", "{WT|KO}{1|2}/<核|抗体>.tif", "{WT|KO}_{1|2}_<核|53BP1>.tif", "{対照|薬}{1|2}_<青|緑>.tif", "{WT|KO}/{1|2}/<核染色|GFAP|Iba1>.tif", "{control|drug}_N={1|2}_{1|2}_<DAPI|γH2AX>.tif", "{WT|KO}/A488_{1|2}.tif"]) {
      const paths = pathsOf(names), colours = new Set(planOf(paths).fields!.flatMap(({files}) => files.flatMap(({colour}) => colour ?? []))), {groups, second, fields} = read(names);
      expect(colours.size, names).toBeGreaterThan(0);expect(groups, names).toHaveLength(2);expect(second, names).toEqual([]);
      for (const text of [...groups, ...[...fields.values()].flatMap(({unit}) => unit ? [unit.label] : [])]) for (const word of text.split(/[\s_]+/)) expect(colours.has(word), `${names}: ${word}`).toBe(false);
    }
  });
  it("and a stain in the place of a control is the sample, not its colour", () => {
    for (const [names, groups] of [["{control|NCL}_{1|2}.tif", ["control", "NCL"]], ["{空ベクター|NCL|KRAS}_{1|2}.tif", ["空ベクター", "KRAS", "NCL"]], ["{WT|GFP}_{1|2}.tif", ["WT", "GFP"]]] as const) {
      expect(read(names).groups, names).toEqual(groups);
      expect(planOf(pathsOf(names)).fields, names).toEqual([]);
    }
    // What the cells express, beside the colours of every image.
    expect(told("{GFP|mCherry}_{1|2}_<DAPI|GFP>.tif")).toBe("GFP | mCherry; one run");expect(told("{WT|KO}_{GFP|mCherry}_{1|2}_<DAPI|GFP>.tif")).toBe("WT* | KO × GFP | mCherry; one run");
    expect(told("{GFP|mCherry}_{01|02}_{nuclei|actin}.tif")).toBe("GFP | mCherry; one run; unread mark: 01 02; unread word: actin nuclei");
    expect(told("{NI|SARS}_Day {1|2}_<w1LED Cy5|w2LED mCherry|w4LED Dapi>.TIF")).toBe("NI | SARS × Day 1 | Day 2; one run");
  });
  it("a number belongs to the name of the condition, unless something says that it counts", () => check([
    ["beside a word without one", "{WT|KO1|KO2}.tif", "WT* | KO1 | KO2; one run"], ["siRNAs, each by its number", "{siNT|siCDK1|siCEP192|siNIN|siODF2}.tif", "siNT* | siCDK1 | siCEP192 | siNIN | siODF2; one run"],
    ["two siRNAs alone", "{siCDK1|siCDK2}_{1|2}.tif", "siCDK1 | siCDK2; one run"], ["two proteins", "{NT|IL2|IL6}.tif", "NT* | IL2 | IL6; one run"], ["two proteins alone", "{IL2|IL6}_<DAPI|GFP>.tif", "IL2 | IL6; one run"],
    ["two clones, with several images each", "{KO1|KO2}_{1|2}.tif", "KO1 | KO2; one run"],
    ["the same numbers in every group count", "{WT|KO}{1|2|3}.tif", "WT* | KO; one run"], ["several in every group count", ["WT{1|2}.tif", "KO{1|2|3}.tif"], "WT* | KO; one run"], ["numbers that go on count", ["WT{1|2}.tif", "KO{3|4}.tif"], "WT* | KO; one run"],
    ["a name that is there without a number as well", "{ctrl|drug|drug_1|drug_2}.tif", "ctrl* | drug; one run"], ["a control that was taken several times", "{ctrl1|ctrl2|drug}.tif", "ctrl* | drug; one run"], ["one group alone", "KO{1|2|3}.tif", "no groups; one run"],
  ]));
  it("a single capital behind different numbers is their unit, and not where others stand behind them", () => {
    expect(told("{1 J|5 J}/{1|2}.tif")).toBe("1 J | 5 J; one run");expect(told("{1M|2M|3F|4F}_{1|2}.tif")).toMatch(/^no groups/);
  });
  it("a wild type that is written on to a protein is the control of this one alone, and a gene called WT1 is none", () => {
    expect(told("{MYO10WT|MYO10dN|MYO10dC}_{1|2}.tif")).toMatch(/^MYO10WT\*/);
    for (const names of ["{Stat2L82A+StatWT|Stat1NLS+Stat1F77A|Stat3NES+Stat3L78R}/{1|2}.tif", "{EWSR1_WT1|EWSR1_ERG|CDK6_SFTA3}_{1|2}.tif", "{WT1|GATA4}_{1|2}.tif"]) expect(told(names), names).not.toContain("*");
  });
  it("the day of 1000_Day_1 is the first, and the thousand are something else", () => expect(told("{1000|3000}_Day_{1|2|3}.tif")).toBe("Day_1 | Day_2 | Day_3 × 1000 | 3000; one run"));
  it("a mark that is not explained and parts every group is a further difference, unless it counts something", () => check([
    ["S-BIAD2528, ages", "{WT|KO}_P{7|14|28}_{1|2}.tif", "WT* | KO × P7 | P14 | P28; one run"], ["S-BIAD468", "{control|drug}_H{1|2|3}_{a|b}.tif", "control* | drug × H1 | H2 | H3; one run"],
    ["S-BIAD617, times and repeats", "{Ctrl|Inf}_T{0|1|2|3}_R{1|2}_{1|2}.tif", "Ctrl* | Inf × T0 | T1 | T2 | T3; 2 runs across groups: R1, R2"], ["patients, places or passages", "{WT|KO}_P{1|2|3}_{1|2}.tif", "WT* | KO; one run; unread mark: P1 P2 P3; offered as 6 animals: P1 P2 P3"],
    ["sites", "{ctrl|drug}_s{1|2|3}_{1|2}.tif", "ctrl* | drug; one run; unread mark: s1 s2 s3"],
  ]));
  it("R1 is a repeat, and M1 or P1 that is in one group alone is an animal", () => check([
    ["repeats", "{WT|KO}_R{1|2|3}.tif", "WT* | KO; 3 runs across groups: R1, R2, R3"], ["mice", ["Vehicle_M{1|2}_{1|2}.tif", "Drug_M{3|4}_{1|2}.tif"], "Vehicle* | Drug; 4 animals: M3, M4, M1, M2"],
    ["by a sign, where the control has several", ["#{11|12}_sham_{1|2}.tif", "#{13|14}_MCAO_{1|2}.tif"], "sham* | MCAO; 4 animals: #11, #12, #13, #14"], ["but siRNAs are none", ["siA#{1|2}_{1|2}.tif", "siB#{3|4}_{1|2}.tif"], "siA | siB; one run; unread mark: #1 #2 #3 #4; offered as 4 runs: #1 #2 #3 #4"],
  ]));
  it("the usual names of Japanese laboratories", () => check([
    ["dates", "{240512|240519|240526}/{control|siRNA}_{1|2}.tif", "control* | siRNA; 3 runs across groups: 240512, 240519, 240526"],
    ["N=1, whatever stands behind it", "{コントロール|処理}_N={1|2|3}.tif", "コントロール* | 処理; 3 runs across groups: N=1, N=2, N=3"],
    ["n1 that holds images", "{コントロール|処理}_n{1|2|3}_{1|2}.tif", "コントロール* | 処理; 3 runs across groups: n1, n2, n3"],
    ["n1 may count the images", "{コントロール|処理}_n{1|2|3}.tif", "コントロール* | 処理; one run; unread mark: n1 n2 n3"],
    ["an n of a wild type and a knockout may be an animal", "{WT|KO}_N={1|2|3}_{1|2}.tif", "WT* | KO; one run; unread mark: N=1 N=2 N=3; offered as 3 runs: N=1 N=2 N=3"],
    ["but not one that holds both", "N={1|2|3}/{WT|KO}/{1|2}.tif", "WT* | KO; 3 runs across groups: N=1, N=2, N=3"],
    ["two siRNAs", "{1回目|2回目}_{siCtrl|siYAP#1|siYAP#2}_{1|2}.tif", "siCtrl* | siYAP#1 | siYAP#2; 2 runs across groups: 1回目, 2回目"],
    ["siRNAs by a hyphen, which the control has not", "{siCtrl|siNCL-1|siNCL-2}_{1|2}.tif", "siCtrl* | siNCL-1 | siNCL-2; one run"],
    ["but the numbers that the control has too are open", "{siCtrl|siNCL}-{1|2}_{1|2}.tif", "siCtrl* | siNCL; one run; unread mark: 1 2; offered as 2 runs: 1 2"],
    ["the first and the second in words", "{一回目|二回目}/{対照|薬}/{1|2}.tif", "対照* | 薬; 2 runs across groups: 一回目, 二回目"], ["第1回", "第{1|2}回_{対照|薬}_{1|2}.tif", "対照* | 薬; 2 runs across groups: 第1回, 第2回"],
    ["persons by a letter", "{患者A|患者B|患者C}_{腫瘍部|正常部}_{1|2}.tif", "正常部 | 腫瘍部; 3 animals across groups: 患者A, 患者B, 患者C"],
    ["persons of two groups by a letter", "{患者|健常}{A|B|C}_{1|2}.tif", "健常* | 患者; one run; unread mark: A B C; offered as 6 animals: A B C"],
    ["a folder of images that were added", ["images/{DMSO|ActD}_{1|2}.tif", "追加/ActD_3.tif"], "DMSO* | ActD; one run; unread word: images 追加"],
    ["doses with a point, and a blank before the unit", "Rep1/{DMSO|1.5 uM|2.5 uM}/{1|2}.tif", "DMSO* | 1.5 uM | 2.5 uM; 1 run across groups: Rep1"], ["times with a point", "{0 h|1.5 h}/{1|2}.tif", "0 h | 1.5 h; one run"],
    ["wells", "{B02_DMSO|C02_Noc}_{1|2}.tif", "DMSO* | Noc; one run"],
    ["signs in brackets", "Dox({-|+})_{1|2}.tif", "Dox(-) | Dox(+); one run"], ["signs in front", "HeLa_{+|-}Dox_{1|2}.tif", "-Dox | +Dox; one run"],
    ["a negative control beside a positive one", "{陰性対照|陽性対照|化合物A}_{1|2}.tif", "陰性対照* | 化合物A | 陽性対照; one run"],
  ]));
});
describe("folders that a microscope makes for every position", () => {
  const two = (at: number) => String(at).padStart(2, "0"), four = (at: number) => String(at).padStart(4, "0");
  /** The folder of a position and the name of its file, as the software of a microscope writes them. */
  const forms: Array<[string, (at: number) => [string, string]]> = [
    ["Keyence", at => [`XY${two(at)}`, `Image_XY${two(at)}`]], ["Leica", at => [`Position0${two(at)}`, `Position0${two(at)}`]], ["Leica", at => [`Series0${two(at)}`, `Series0${two(at)}`]], ["Leica", at => [`Region ${at}`, `Region ${at}_Merged`]],
    ["Zeiss", at => [`Scene-${two(at)}`, `Scene-${two(at)}-B2`]], ["Zeiss", at => [`S${two(at)}`, `Experiment-S${two(at)}`]], ["Zeiss", at => [`P${at}`, `P${at}`]], ["Nikon", at => [`Point${four(at)}`, `Point${four(at)}`]], ["Nikon", at => [`Seq${four(at)}`, `Seq${four(at)}`]],
    ["Evident", at => [`Image_${four(at)}`, `Image_${four(at)}`]], ["Evident", at => [`Track${at}`, `Image_${four(at)}`]], ["Harmony", at => [`r02c03f${two(at)}`, `r02c03f${two(at)}p01`]], ["ImageXpress", at => [`s${at}`, `plate_s${at}`]], ["Micro-Manager", at => [`Pos${at - 1}`, "img_000000000"]],
    ["", at => [`FOV_${at}`, "img"]], ["", at => [`field${at}`, "img"]], ["", at => [`\u8996\u91ce${at}`, "\u753b\u50cf"]], ["", at => [`\u4f4d\u7f6e${at}`, "\u753b\u50cf"]], ["", at => [`\u753b\u50cf${at}`, "a"]],
  ];
  const [control, glutamate, drug] = ["\u5bfe\u7167", "\u30b0\u30eb\u30bf\u30df\u30f3\u9178", "MK801"], runs = [1, 2, 3].map(at => `${at}\u56de\u76ee`);
  it("they name the field, never a group or a run, wherever they stand and however many there are", () => {
    const wrong: string[] = [];
    // As many positions as groups, and more.
    for (const [maker, form] of forms) for (const [count, groups] of [[3, [control, glutamate, drug]], [3, [control, glutamate]]] as const) {
      const places = Array.from({length: count}, (_, at) => form(at + 1)), made = (path: (run: string, group: string, folder: string, name: string) => string) => [...new Set(runs.flatMap(run => groups.flatMap(group => places.map(([folder, name]) => path(run, group, folder, name)))))].map((id): NamedField => ({id, paths: [`${id}_CH1.tif`]}));
      for (const [shape, fields, several] of [
        ["run/group/field", made((run, group, folder, name) => `${run}/${group}/${folder}/${name}`), true], ["group/run/field", made((run, group, folder, name) => `${group}/${run}/${folder}/${name}`), true], ["field/run/group", made((run, group, folder, name) => `${folder}/${run}/${group}_${name}`), true],
        ["group/field", made((_, group, folder, name) => `${group}/${folder}/${name}`), false], ["field/group", made((_, group, folder, name) => `${folder}/${group}_${name}`), false],
      ] as const) {
        const reading = readExperiment(fields), {kind, count: units} = reading.units, right = reading.control === 0 && !reading.second.length && !reading.proposal && (several ? kind === "run" && units === 3 : kind === "single");
        const own = fields.every(({id}) => {const {group, unit} = reading.fields.get(id)!;return id.includes(reading.groups[group ?? -1] ?? "\u0000") && (!several || id.includes(unit?.label ?? "\u0000"));});
        if (!right || !own) wrong.push(`${maker} ${places[0][0]}, ${shape}, ${count} positions and ${groups.length} groups: ${reading.groups.join(" | ")}; ${units} ${kind}`);
      }
    }
    expect(wrong).toEqual([]);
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
      const other = readExperiment([...fields, {id: "odd", paths: [odd]}]);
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
  it("sentences are read as well, in no more time than one waits", () => {
    const words = ["siCtrl", "siCDK1", "dox", "24h", "10uM", "DAPI", "p-ERK", "HeLa", "liver", "KO", "rep", "x20", "MAX", "crop", "2026-01-02"];
    const names = Array.from({length: 400}, (_, at) => {let text = "";for (let state = at * 7919 + 1; text.length < 60;) {state = state * 48271 % 2147483647;text += `${words[state % words.length]}${["_", " ", "-", "", "."][state % 5]}`;}return `${text}${at}.tif`;}), started = process.cpuUsage();
    readExperiment(names.map(id => ({id, paths: [id]})));const {user, system} = process.cpuUsage(started);
    // 2 seconds on a free computer, plan and groups together; before that it was 7.
    expect((user + system) / 1000).toBeLessThan(5000);
  }, 60_000);
  it("thousands of names are read at once", () => {
    const many = fieldsOf(`Rep{1|2|3}/{HeLa|A549}_{DMSO|10nM|100nM|1uM}/{${Array.from({length: 200}, (_, at) => String(at + 1).padStart(3, "0")).join("|")}}.tif`), started = process.cpuUsage(), reading = readExperiment(many), {user, system} = process.cpuUsage(started);
    expect(many.length).toBe(4800);
    expect(reading).toMatchObject({groups: ["DMSO", "10nM", "100nM", "1uM"], control: 0, second: ["A549", "HeLa"], units: {kind: "run", matched: true, count: 3}});
    // Time of the processor: other work on the same machine does not count.
    expect((user + system) / 1000).toBeLessThan(4000);
  }, 60_000);
});
