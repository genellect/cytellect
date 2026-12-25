import {describe, expect, it} from "vitest";
import {surelyNoImage} from "./not-images";

/** Every ending that the general reader opens (Bio-Formats 8.5.0, `new ImageReader().getReaders()` and their `getSuffixes()`). */
const READ = ["1sc 2fl acff afi afm aiix aim aisf al3d ali am amiramesh ano apl aqproj arf atsf avi bif bin bip bmp btf c01 cfg ch5 cif",
  "companion.ome cr2 crw csv cxd czi dat db dcimg dcm df3 dib dic dicom dm2 dm3 dm4 dti dv dv.log env eps epsi ets exp fake fdf fff",
  "ffr fits flex fli frm fts gel gif grey h5 hdf hdr hed his htd htm html hx i2i ics ids im3 ima img ims inf inr ipl ipm ips ipw j2k",
  "j2ki j2kr jdce jp2 jpe jpeg jpf jpg jpk jpx klb l2d labels lei lif liff lim lms lof log lsm lut map mdb mea mnc mng mod mov mrc",
  "mrcs mrw msr mtb mvd2 naf nd nd2 ndpi ndpis nef nhdr nii nii.gz nrrd obf oib oif oir ome ome.btf ome.tf2 ome.tf8 ome.tif ome.tiff",
  "ome.xml omp2info par pattern pbm pcoraw pct pcx pgm pic pict png pnl ppm pr3 ps psd pst pty qptiff r3d r3d.log r3d_d3d raw rcpnl",
  "rec res scan scn sdt seq set sif sld sldy sldyz sm2 sm3 spc spe spi spl st stk stp svs sxm tf2 tf8 tfcyto tfr tga thm tif tiff tim",
  "tnb top txm txrm txt v vff vms vsi vws wat wav wpi xdce xlef xlog xml xqd xqf xv xys zfp zfr zip zpo zvi"].join(" ").split(" ");

describe("files that are not sent", () => {
  it("are documents, slides, tables, programs and what a system puts into every folder", () => {
    for (const path of ["day 1/memo.docx", "Protocol.PDF", "results.xlsx", "~$results.xlsx", "slides.pptx", "Fig1.pzfx", "analysis.ipynb", "count.m", "Image.lnk", "setup.exe", "day 1/Thumbs.db", "Desktop.ini", ".DS_Store"]) expect([path, surelyNoImage(path)]).toEqual([path, true]);
  });
  it("are none that a reader opens", () => {
    expect(READ.length).toBeGreaterThan(200);
    expect(READ.filter(ending => surelyNoImage(`a.${ending}`))).toEqual([]);
  });
  it("are none that a microscope may have saved beside its images, nor any that says nothing", () => {
    for (const path of ["Slide1/Slidedat.ini", "plate.db", "Image1.oif.files/s_C001.pty", "Experiment.xml", "metadata.txt", "MetaData/values.csv", "acqusition.json", "plate.HTD", "exp.nd", "a.inf", "Index.idx.xml", "a.xdce", "20260101", "images.zip", "images.7z",
      "movie.mp4", "folder.pdf/a.tif", ".docx", "a.docx.tif", "A01.key.czi"]) expect([path, surelyNoImage(path)]).toEqual([path, false]);
  });
});
