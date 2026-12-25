"use client";
import {useEffect, useRef} from "react";
import styles from "./intake.module.css";

/**
 * How to save an image that cannot be used as it is: one way for every reason, in Fiji. Tried on real files of the makers
 * and on stacks: the saved file is accepted, keeps the channel names and has the pixels of the original
 * (docs/generic-regions.md). The names of menus are those of the ImageJ User Guide, the Bio-Formats documentation and,
 * for the makers' programs, their own manuals; a program whose manual was not found is not named.
 */
export function ImageSavingGuide({onClose}: {onClose: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {dialog.current?.showModal();}, []);
  // The dialog closes itself, by the button or Esc, while it is still on the page: that returns the focus to its opener.
  return <dialog ref={dialog} className={styles.guide} aria-labelledby="image-saving-guide" onClose={onClose}>
    <h2 id="image-saving-guide">画像の保存のしかた</h2>
    <p>Fiji で OME-TIFF に保存します。画素の値とチャンネル名は、そのまま残ります。</p>
    <ol>
      <li><strong>撮影した時のファイルを開く</strong>
        <kbd>Plugins ▸ Bio-Formats ▸ Bio-Formats Importer</kbd>
        <span>CZI、ND2、LIF、OIB、OIR、VSI、LSM、IMS も開けます。複数の視野が入ったファイルでは、使う視野を選びます。</span></li>
      <li><strong>使う 1 枚を取り出す</strong>
        <kbd>Image ▸ Duplicate…</kbd>
        <span>Slices に Z の番号、Frames に時刻の番号、Channels に使うチャンネルの番号を入れます。大きい画像は、先に範囲を四角で囲みます。</span></li>
      <li><strong>保存する</strong>
        <kbd>Plugins ▸ Bio-Formats ▸ Bio-Formats Exporter</kbd>
        <span>名前の終わりを .ome.tif にします。保存できない時は、Image ▸ Color ▸ Split Channels で分け、File ▸ Save As ▸ Tiff… で 1 枚ずつ保存します。</span></li>
    </ol>
    <p>NIS-Elements と cellSens では、File ▸ Save As でも TIFF に保存できます。明るさを変えた画像、色を重ねた画像、JPEG は、画素の値が元と違います。</p>
    <p className={styles.guideActions}><a href="https://imagej.net/software/fiji/downloads" target="_blank" rel="noopener noreferrer">Fiji を入手</a>
      <button type="button" className={styles.primary} autoFocus onClick={() => dialog.current?.close()}>閉じる</button></p>
  </dialog>;
}
