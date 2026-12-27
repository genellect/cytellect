/** The words about reading a pasted table with AI (docs/drafts/researcher-flow/table-reading.md §5, §10). */

/** Whether the pages that stand for themselves (the privacy policy, the scope of the AI) speak of it. The owner has to read these
 * sentences first; it becomes true with the release that opens the reading (CYTELLECT_TABLE_READING, TABLE_READINGS). */
export const TABLE_AI_PUBLISHED: boolean = false;

/** The description of what is sent. Whoever agreed to it is asked again only when more is sent: then the version goes up, here and in
 * table_reading_contracts.py. */
export const TABLE_SCOPE_VERSION = "1";
export const TABLE_OFFER = "AI で列の意味を読めます。見出し、値、画像の名前などを、Cytellect のサービスを通して Anthropic に送ります。";
export const TABLE_SCOPE = "表の読み取りでは、貼った表の見出し、値、題と、画像とフォルダーの名前を送ります。氏名などの値は番号に替え、測った値は範囲だけを送ります。";
/** Behind 「送るもの」. */
export const TABLE_SENT = [
  "列ごとの見出し、値、枚数。測った値は、最小と最大だけ",
  "表の題、凡例、列の外の文",
  "画像とフォルダーの名前",
  "前に貼った表の見出しと、列の使い方",
] as const;
export const TABLE_CHANGED = "見出しが氏名、生年月日、連絡先、カルテ番号、担当者を示す列は、値を番号に替えます。";
export const TABLE_MAY = "見出しのない列やメモに書かれた名前は、送ることがあります。";
export const TABLE_NOT_SENT = "画像、輪郭、Cytellect が測った値、パソコンの中の場所は送りません。";
export const TABLE_LATER = "次に貼る表からは、押さずに読みます。AI の設定で止められます。";

export const PRIVACY_TABLE = {
  title: "貼った表の読み取り",
  text: "「AI で読む」を押すと、その表と、次から貼る表の、見出し、値と枚数、題、画像とフォルダーの名前を、Cytellect サービスを経由して Anthropic の API に送り、列の意味を読みます。見出しが氏名、生年月日、連絡先、カルテ番号、担当者を示す列は、値を番号に替えます。測った値の列は、見出しと、最小、最大、種類の数だけを送ります。前に貼った表の見出しと、列の使い方も送ります。見出しのない列やメモに書かれた名前は、送ることがあります。AI の設定で止められます。",
} as const;
/** What stays on the computer, as the policy says it: a table that was pasted is no longer among it. */
export const privacyStays = (published: boolean) => `原画像、輪郭、${published ? "Cytellect が測った値の表" : "測定表"}と、PC 内のファイルの保存場所（フォルダーより上のパス）は PC に残ります。`;
