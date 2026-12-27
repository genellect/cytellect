# Web interface

Japanese Next.js 16 / React 19 client, CSS Modules, Konva label editing, and TanStack Query memory-only queries.

## Development

`pnpm install --frozen-lockfile`, then `pnpm dev`. Open http://localhost:3000.
The API must allow that exact origin and run at http://localhost:8000; set
`NEXT_PUBLIC_API_ORIGIN` before building if it differs. Production must use HTTPS,
same-site controlled domains and secure cookies. No credentials belong in this variable.

`pnpm check`, `pnpm test`, `pnpm build` validate the frontend.
`pnpm contracts` regenerates Pydantic/OpenAPI-derived input types from
`packages/contracts/openapi.json`. `pnpm --filter @cytellect/web exec node scripts/contracts.mjs --check`
checks for contract drift. Server-produced measurement/result responses are currently
described by TypeScript response interfaces; scientific input schemas are generated.

## Research workflow

An administrator issues an invitation through the Python CLI. The UI exchanges it for
an HttpOnly session without persisting its token. Create an experiment, explicitly map
channels and metadata when uploading TIFFs, or generate synthetic fixtures. Confirm a
background polygon in each field, select a recipe and start a job. The viewer supports
click-defined polygons and exact coordinate entry; numerical inputs remain accessible
without relying on canvas interaction. Nucleus/nucleolus/manual ROI edits create new
immutable revisions. Undo/Redo selects earlier/later revisions through the API.
Nucleus edits require nucleolar resegmentation/review. Exclusions and background/gating
updates are remeasured on current masks. Old statistics remain visibly labelled old.
Images are added item by item ([#284](https://github.com/genellect/cytellect/issues/284) W1):
one image's failure never stops the others, their placement in a group, their measurement or the
comparison. The order is fixed: files that are not TIFF are 対象外; a file with the same bytes as
another image of the addition or as a registered field's input is a copy (同一内容) and becomes a
field only through 「別の撮影として追加」; the rest are grouped into fields; and only a field in which two
different images name the same channel waits (要確認), unsent, while the other fields are registered.
Before its images are sent, each field gets a row in the workspace record with its file names and,
when it was added from a group's cell, that run and group. A refused image keeps its row with the
API's reason code (a 32-bit integer label image is shown as a mask candidate, not as missing data); an
image whose answer never arrived stays 「登録未完了」. Rows keep their names after a reload.
A row is resolved by 「差し替え」 (choosing all of its files again, sent under the same row key, so no
second row or field is made) or removed with 「記録から削除」. A row whose upload was interrupted (登録未完了) is also
resolved by adding images of the same names again to where it was going (the same run and group, or none for
both); a refused row, or a row going elsewhere, is another image's record and stays. An addition that ends early
(no answer before or while sending, a changed workspace, 実行を中止) keeps nothing unsent: a later addition never
sends its images on its own, and they stay in the list of chosen files. 実行を中止 is reported in the status line
(「登録：1 視野 · 追加：中止」), not as an error, and also ends a 追加 that covers several cells. Registered fields are placed in the run
and group of their row when the addition ends and when the workspace opens again, never from the
caller's returned IDs. The researcher is never asked for a reason: the comparison counts rows without
a field in its n breakdown, by group and reason, from the selection saved with it. Every choice shows
its result in one line beside 取込, including an empty folder, a choice without TIFF and a closed dialog
(the earlier choice stays). Only an addition that cannot go on (no answer, ended session, changed
workspace) is shown as an error; what it registered stays. Images chosen before the experiment form
is chosen accumulate until they are registered. In the local build, a lost connection is shown by the
connection notice instead of that error and its 「再読み込み」, and the rows are read again once the
service answers ([Packaged local browser workspace](#packaged-local-browser-workspace)).

Beside 実験, 統計 and グラフ the AI panel is a column of its own and covers neither the figure nor the settings
([#347](https://github.com/genellect/cytellect/issues/347)). From 1,700 px the settings and the AI stand side by side; below
that they share the right column, switched by 「設定」 and 「AI」 at its top. Up to 1,050 px the panel lies over the work.

The AI panel ([#284](https://github.com/genellect/cytellect/issues/284) W2) first shows the selected field as the
workspace records it, folded into one line that opens on a click (#317 B4), without a model call and also while the AI is not enabled: its name and size, each channel with
the origin of its name and its role, and the nuclear channel. Below are the workspace's messages, each with its state
(送信中, 回答, 失敗, 設定を適用済み, 実行済み), its answer and, when its settings cannot be used, the reasons: a place the
researcher changes (画像, 染色対応, 実験デザイン, 解析設定) or a service-side failure with its code and 「再送」. The
panel shows the newest message from its first line (the request, its state and the start of the answer) when the panel
opens and when a new answer arrives, also while an earlier answer is being read: an answer of several paragraphs does
not leave the next request below the visible part. A message sent again is shown the same way when its state changes
(its answer or its failure arrives), the last message or an earlier one, though its confirmation had moved the panel
to its top; fetching a recorded answer again changes no state and does not move the panel. A confirmation above the
conversation comes into view and takes the focus when it opens; cancelling it gives the focus back to what opened it. Sending
changes nothing: Enter or the send button sends, Shift+Enter starts a new line, and the Enter that confirms a Japanese
conversion belongs to the conversion. The public demo sends the same way and answers from its recording: no model is
called. Pressed while the workspace is still opening, Enter keeps the text and sends it once the opening ends
(「読み込みが終わりしだい送ります」), and pressed while images are being added it sends it once they are all in
(「画像の追加が終わりしだい送ります」, [#317](https://github.com/genellect/cytellect/issues/317)); writing on takes it back.
When the adding stops, or a file is refused or left in the list, nothing is sent: the text stays, and the line says that
images are missing and that sending again sends it without them. The same holds for images that are chosen and only
listed: nothing is registered before 追加, so the first press opens the list and says so. 「追加して AI に質問」 with a
request already written adds them and then sends it. While anything else holds the sending, it says what it waits for and
sends nothing later. A message does not wait for the nuclear detection after registration
([#347](https://github.com/genellect/cytellect/issues/347)): it reads the instruction, the saved conditions, the adopted
results and the registered images, never the candidates being detected. Until the answer arrives, adopting, changing
stains and applying wait as before, because an answer made for other adopted results could not be applied. An action
chosen while the detection runs follows it, and the header says so (「核の検出が終わりしだい実行します · 8/18 視野」);
実行を中止 then ends the detection and the analysis that waits. The text leaves the input once the conversation holds the message (a request that never reached
the API keeps what was typed). 「設定を適用」 and 「適用して試行」 under an answer are the only ways an answer changes
settings or runs a preview, followed by 「解析設定を表示」 and 「AIによる設定変更を戻す」; when some fields fail, the
message still records what was applied and run, and the failed fields are reported. An answer that proposes a nuclear
stain the workspace has not recorded shows 「設定の適用には、核染色の指定が必要です。」 with 「核染色に … を指定」
instead: that records that channel's role as 染色対応 does (the other channels keep theirs; what the answer
proposed for them is not recorded), applies nothing, and then offers the actions. An answer is judged against the
field its message was sent for, also while a field with other channels is selected. 「再送」 is
offered for a failed message, for one left 送信中 by a session that ended, for a refusal on the service's side and,
after a reload, for an answer this session no longer holds: one with settings or with run and group suggestions
from any message, one with items to confirm as the latest message (where they are offered). It asks first, since it
may call the model, and shows what is sent when this browser has not confirmed the scope. An answer without an
analysis (only a stain's role, say) has nothing to apply and is recorded so (`applicable: null`): 「核染色に … を指定」
records what it settles, and it offers no resend after a reload. From prompt
`2026-11-26.1` (W7) the answer declares the kind of request, which only chooses these actions: a question shows its
answer and the items to confirm as buttons (a choice is sent as the next message), a settings request 「設定を適用」, and a
run request its target fields (「対象：選択した視野 · …」 or 「対象：全視野 · n 視野」, excluded fields left out) and
「適用して実行」, which applies the settings and makes detection candidates on those fields; adopting them stays with
「測定」. An answer with run and group suggestions says 「割付の案：n 視野」 with 「実験」; the suggestions appear, marked
「AI」, in the table of unassigned fields and are saved only by 「案を適用」. Applying never renames a group that has
fields or decides the control: when both groups would take a suggested name, or the only group left to name is the
control group, 「案の対照の群」 is chosen first, and what changes besides the fields is stated above the table
(「群の名前の変更：対照 → 未処理、処理 → ActD · 実験回の名前の変更：2026-11-26 → Rep1」). An empty instruction is
not sent; 「解析案を作る」 asks for a proposal from the images alone. A new workspace starts with an empty conversation and
input, and reopening a workspace shows its messages again.

Each answer reads conclusion first ([#317](https://github.com/genellect/cytellect/issues/317) B4): the request, its
state, the answer's first paragraph (the conclusion; prompts `2026-12-18.1` and later write it in one or two sentences), the target
fields, the actions, and the other paragraphs folded under 「詳細」. Only paragraphs (lines)
decide the order; the text is never interpreted. The selected field's facts above the conversation are folded into one
line (「視野：A01 · 核染色：Hoechst」). While a request is sent, it is listed with 「状態：送信中 · n 秒」, counted on this
screen (A6; no streaming). The discussion and the statistics count theirs the same way. The progress line of the header
says how long a step has run; where it says no seconds and has not changed for three, the seconds since its last change
stand beside it (above 1050 px). The public demo shows none of these. The input grows with the text from one to six lines, then scrolls (B5).

Nothing is confirmed ([genellect/cytellect#337](https://github.com/genellect/cytellect/issues/337); it replaces the confirmation card
of #317). Right after images are added, what their names settle is saved and nuclei are detected: a recorded stain name
known as a nuclear stain (DAPI, Hoechst, DRAQ), the runs and groups of the folders (「群と実験回：フォルダー名 変える」 opens
実験) and a control named as one; 「対照にする」 on the other image changes it. Without a known stain name the images of
one field are shown side by side (「核が写っている画像を選ぶ」). Below the images stand the pixel size with its source and
「変える」, and whether the files record the same acquisition settings. 「この輪郭で 18 視野を比べる」 adopts the outlines
and opens the comparison. An answer that names one nuclear stain says so (「核染色：…（AI の案）」) and records it when it
is applied; an answer that names several offers the choice. From prompt `2026-12-22.1` the AI never asks about any of
this (requirement L01).

The service also takes any files as they are and finds the images in them ([imports](generic-regions.md#imports)). The
screens described here do not use it yet: they judge each file and register it as below, until unit R4 of the
[design](drafts/open-any-image/plan.md) changes them. For an imported field the list of fields says in words how it was
read (`reading_lines`) and what of that belongs on the axis of a figure (`axis_note`), and
`GET /v1/region-fields/{id}/preview?plane=outline` shows the plane on which its outlines are detected.

An empty workspace opens on adding images ([#284](https://github.com/genellect/cytellect/issues/284) W5): a panel on
the workspace's own light surface (never an empty dark image stage, which reads as an image that failed to load)
offers 画像を選択, フォルダーを選択 and a drop, the accepted formats in one line, and three pictures of one registered
public field (BBBC007v1 A9, CC0 1.0; `apps/web/public/samples/NOTICE.json`): its DNA image as the measured
fluorescence image, its actin image as another stain of the same field, and its hand-drawn nuclear outlines, filled,
as a mask with the list's own words for one (マスクの候補 · 32-bit 整数ラベル). A window under 720 px high crops
the pictures to a band (from 841 px wide) and a width up to 840 px sets them one a row, so the two links stay in view
in a short window of a laptop's width. Chosen files go to
the list first.
Each file is judged by `POST /v1/intake/inspect` (one at a time; nothing is stored; the Web service judges it
[in the browser](#web-service-build)) and listed with its thumbnail and role: images grouped into the fields they
will make with their channels (追加待ち, 読み込み中 while judged), a mask candidate with the fields of its size
(寸法の一致) and a copy with what it copies (同一内容, 別の撮影として追加). Above them, the files that cannot be used as
they are stand by reason, one line each (「Z スタック・タイムラプス：4 件」) with what to do next, a limit with its
value, and the names with the file's own numbers and the cell it goes to (差し替え, for every image that can be used once it is saved in another way): unreadable files (読み取れない) and files that are not a TIFF
(対象外), which the file picker offers too, so that a maker's format is answered and not hidden. 「画像の保存のしかた」
opens how to save them ([the steps and what was tried](generic-regions.md#inspection-before-registration)) in a window
of the same page: leaving it would lose the chosen files. One line adds up the parts
(「受け取り：8 · 画像：4（2 視野） · マスクの候補：1 · …」). Choices accumulate across selections, so another stain chosen
later joins its field; 直前の選択を取り消し takes back the last choice only, and × removes one row. The list groups
the images as registration will: file names chosen again in a later selection with other content (the same names in
another condition's folder) are their own field with their stains together (「同じ名前 · 別の視野として追加」), and two
files of different content for one channel of a field are shown in that field's row (要確認, both names) with
「… を使用」 to keep one; that field waits in the list while the others are added. A field goes to one run and
group: a stain chosen without a cell joins the cell its field was chosen in, and stains of one field chosen in two
cells are two fields. An OME-TIFF with its own metadata is a field of its own, and the stains of a copy kept as a
separate acquisition stay one field. A 32-bit float or signed 16-bit
image is 読み取れない (「8/16-bit 以外の画像」), not a mask candidate, and counts as a missing image. 追加 registers
the fields (W1) and records the unreadable files as rows with stage `inspect` (at the record's limit of 100 rows the
rest gets no row, and is listed with its own reason; an image that could be read is then listed as beyond the record's limit or,
without a row that can be removed, as beyond the workspace's); with a field registered the image
shows next and what was not added waits behind 取込 n件 (the chosen files and the saved rows), so nothing that was
read stands behind a clean-up. The line beside 取込 counts the whole 追加 (「登録：3 視野 · 読み取れない：2 件」),
however many fields and cells it covered. The fields just registered then have their nuclei detected as candidates (requirement U03, 2026-12-21): right away on their nuclear stain, which a stain name the file records settles; without one, once the researcher picks the image that shows nuclei. The image shows their outlines and the per-nucleus table as each field finishes, and adopting them stays the researcher's action. The detection runs behind the researcher's work: measuring, asking the AI, adopting and applying stay available and start once it ends (measuring then adopts what it found). Saving another nuclear stain or stain names in 染色対応 or 設定 detects the fields without a result again, in one run: where only the stains changed, the same outlines are measured again. No table takes the image's place while a field has no result. 閉じる hides the list and keeps the chosen files. 追加して AI に質問 then opens the AI
input. The names of files not yet added are kept for this tab, with the cell each was chosen in and the file's size
and last-modified time, and come back after a reload as 「再選択」 rows (each with its cell), on which the list opens
by itself (the browser cannot keep the files). A file chosen again, by the row's 選択, by 画像を追加 or in the same
cell, takes its row's place, cell and path, so it goes where it was going and resolves the row its interrupted upload
left. With 画像を追加 or a cell the row is recognised by the file's size and time as well as its name (condition
folders hold the same file names), and rows the file cannot tell apart, going to different cells, are left to their
own 選択: a cell is never guessed from a name. Images added from a group's cell are listed with
that run and group, also in 実験. Notes on registered fields (a stain one field has and another lacks) are listed
apart (チャンネルの構成の違い) and not counted. Choosing and judging go on while images register or an analysis runs;
追加 waits for them. Development builds log the counts a choice delivered (no names or paths).

The field list is ordered by group (the control first), run and name, comparing the numbers in names as numbers;
fields without a run and group follow by name ([#317](https://github.com/genellect/cytellect/issues/317) B10). The order
in which files were chosen or registered does not decide it.

Analysis progress is shown per field ([#284](https://github.com/genellect/cytellect/issues/284) W8,
[#317](https://github.com/genellect/cytellect/issues/317) A3). Each field in the run has one state, shown the same way in
the field list, beside the image and in each pane side by side: 準備中 (from a settings change or 測定 until the run is
accepted), 検出待ち (with the stages already done, 「待機 · 核 済」), the stage a worker is executing (「核小体を検出中」),
検出候補 (candidates to review), 採用中 and 失敗; once adopted the field shows its saved count. A step only queued is
waiting, not detecting. The header counts the finished steps of each stage and names the step that is running:
「核 12/18 · 核小体 11/18 · 核質 11/18 · A01：核小体」 (検出を開始中 before the first step ends, then 開始待ち, while none
runs); a run of one stage is said in words: 「核を検出中 · 3/18 視野 · 5 秒」, 「核を再測定中 · 0/18 視野」. Fields are named
here, in the list, in the panes and in 実験 by the part of the name that differs between them; the title keeps the whole
name, as saved results and exports do. Nothing is estimated. While the run goes
on (read every 0.5 s), the result of each step that finished is read once, the fields on screen first and four at a time,
and its candidate outlines and values show at once (A2); a field's result is one request (`region-result`, A4), and
neither the end of the run nor the adoption reads it again. The run continues in the API, so a lost connection while following it is retried
(「接続：確認中」) and never starts the same run again. When one field fails, the same run without it is requested
again (its finished steps are reused, not recomputed) and the fields that succeeded are adopted; the failed field keeps
「失敗」, its reason and 「再試行」. A nuclear detection asked for while no chosen field has a nuclear
stain does not start and says so (「核の検出には、核染色の指定が必要です。」, with 設定); in a run of several
fields, a field without one fails as 「核染色の指定なし」.

Statistics display cells/fields/independent units separately. The paired option is
initially selected because synthetic controls and treatments share pair IDs. Confirm
the experimental units explicitly. Matplotlib figures and source CSVs are downloaded
through authenticated API requests. Export ZIPs exclude originals unless opted in.
The panel offers only analyses the API accepts: an association needs two different region
measurements (per-nucleus nucleolar summaries cannot be an axis), and brightness of a group whose
adopted regions hold saturated or storage-limit pixels in that channel is not analysed (the API
refuses it as `region_comparison_saturated_signal`): pairs with such a group are not offered for a
comparison, and an association, which analyses every group, is withheld, each with its reason.
With a GFP nucleus filter the analysed nuclei are known only to the API, which then decides.
Numeric CSV import handles already measured assays; no instrument-specific processing.

### Which files are one field

A field may lie in several files: one for each colour, plane or time. `planOf` (`import-plan.ts`) reads from the names of the
chosen files which of them belong together, and the plan goes to the server with them
([plan](drafts/open-any-image/plan.md), section 2.1). It decides nothing about whether a file is used: every file is sent and
opened, one that the plan does not name is read by itself, and the server takes a planned field apart when its files hold more
than one colour or have another size.

Names written alike are laid over each other (`name-parts.ts`). The part that changes while the rest stays the same is the
colour when it reads as one (`name-reading.ts`): a dye, a filter, a fluorescent protein or a kind of light, a number after a
channel's marker (`ch01`, `c1`, `w2`), or a word that stands in a dye's place (`A01_DAPI`, `A01_EdU`). Numbers after `z`, `t`,
`plane`, `time` or `ZStep` are heights and times (`name-axes.ts`). Conditions, wells and positions never join files, nor does a
number alone (`WT_1`, `WT_2`).

A field in two parts is seen at once. Two samples in one field are seen by nobody. So the files stay apart wherever these rules
do not decide:

- **A name says its colour once.** A sample may be called like a stain: GFP cells, an NCL knock-out, control 1 as `C1`. Where
  two parts of a name could each be the colour, the files stay apart, whatever the parts are written with, unless one of
  them is plainly the channel (`ch00`, `A01_s1_w1`): it is the colour, and the other stays in the name of the field. A dye
  says more than what samples are called after too, which is a protein, a structure, a plain colour, a letter with a number;
  and where some files have a dye or `brightfield`, any other text in its place may be a colour (`S6` beside `DAPI`). What is
  the sample in one name is so in all of them: beside `GFP_DAPI`, `GFP_H3K4me1` is no image of GFP. Two stains of the title
  (`DAPI-GFP_A01_GFP`) name no image.
- **A letter and a number (`C1`, `w1`) may be a control or a well.** They are channels only when the others of the selection make
  it plain: counted from the first, at the end of the name or as Fiji writes them in front of it, with the same partners in
  every field.
- **A number belongs to the word it counts** (`slide 1 GFP`, `exp 5`), and a folder is a colour only with its whole name
  (`GFP`, `1_DAPI`). `HeLa GFP`, `WT_DAPI`, `DAPI 2` and `GFP+` are samples, and `300nm`, `350nm`, `400nm` are sizes.
- **A height or a time is read from its form** (`z001`, `T0001_XY01`, `t01z01`, `Z[00001]`), or where the other names leave no
  doubt: `z0` to `z4`, `time_1` to `time_3`, `t1` behind the count of a site. `T1` and `T2` may be tumours, `t0` and `t24` dishes
  fixed at different hours, `Z1` to `Z3` zones of a tissue, `T0003` a tomogram. An amount (`24h`, `z5um`) counts nothing. A
  picture without a height is no plane of those that have one: a projection may lie beside its planes.
- **A picture lays the others over each other** when its name says so in the place of the colour (`merge`, `Overlay`, `RGB`), or
  lists the colours that are there (`c1-3`, `DAPI-GFP`), beside two or more of them. The server sets it aside. Channel 4 of a
  Keyence microscope is a channel like the others.
- **Two files that say the same colour, height and time** are not joined, nor is anything with either of them: which one is
  right stays open.

A few programs write what no comparison can tell; their forms are written out in `import-plan.ts` (Harmony, Columbus, CellVoyager,
Micro-Manager 1.4). A colour is given as the name writes it, and as a stain only when that text names one: a filter (Cy5) says
nothing about what was stained.

### Groups, runs and the control

The groups, the independent runs or animals and the control are read from the folders and names of the fields chosen
together (`experiment-reading.ts`, called `readExperiment`; no screen and no saved design uses it yet). A field is one entry
with the paths of all its files. What the plan reads in them as a colour, a height or a time is taken out as it cuts it
(`restOf` in `import-plan.ts`) and is neither a group nor a run. A plus or a minus on one side of a word stays with it
(`-Dox`, `RFP+`), also at an end of the name. What is left is cut into what it says alone
(`experiment-marks.ts`: a run, an animal, a date, a dose or a time, the count of an image, a word), and the names are laid
over each other folder by folder (`experiment-columns.ts`). What can mean only one thing is used:

- Words, doses and times that differ are groups, called as they are written, the control first and amounts by their size.
  Those that vary beside the groups (cell lines, genotypes, days) are a further difference and are never put together
  with the first.
- A run is what the names call one (`Rep1`, `Exp3`, 「1 回目」), a day on which several groups were taken, or a numbered
  folder that holds the same groups as the next. An animal is what the names call one (`mouse12`, `donor2`, 「3 匹目」); it
  holds several groups only where they are written inside it, and the same number in two groups is two animals.
- A number at the end of a name counts images. So does a folder whose name is only a position with a number, as
  microscopes make them (`XY01`, `Position001`, `Series003`, `Scene-01`, `Point0001`, `Image_0001`, 「視野1」), wherever it
  stands and however many there are.
- Right and left, before and after are groups only where nothing else gives groups, and then two groups of one body. What
  a person calls the body by is the animal: a number in a circle in front of both sides (「①右」, 「①左」), or a folder for
  each (`1/left`, `1/right`). Any other mark that has both for nearly every value, as many images of the one as of the
  other, is only offered as the animal, because a number beside a side may count its pictures (`4KI1B1L` to `4KI1B4L` and
  `4KI1B1R` to `4KI1B6R` in zenodo.3985099), and one beside before and after the places in a dish. A number at the end is
  offered only where both sides have the same ones and no other number is there.
- Upper and lower case, a blank, a hyphen and an underscore make no other word (`ZnO PEEK`, `ZnO-PEEK`). A misspelt word
  stays a group of its own. One character of a script without capitals is a whole word (「薬1」, 「右1」, 「3日」); a letter
  alone is an initial that can mean anything (`D1`, `P3`).
- A word that is written on to a number is read by itself where it takes turns with others behind the same numbers and
  these count (`1WT`, `1KO`, `2WT`, `2KO`), and always when it is a side (「1右」, 「①左」, `1R` beside `1L`). A number that
  is a part of the word or its amount stays with it (`12HD`, `4minCtrl`, `5PTX`). A word for a person or an animal that
  takes turns with another word in front of the same numbers is a group (「正常1」, 「患者1」).
- Two words that stand the other way round in a few names (`dsRNA_ADAR` beside `ADAR_dsRNA`) are the same, and that is told.
  They are two groups where turning them would give an order that no other name has: in `gfp A, rfp B` and `gfp B, rfp A`
  each word belongs to the one before it. A word that has two numbers in one name (`gfp PATZ1-rfp PATZ2`) is two things.

Whatever differs among fields that are put together and was not used is returned as unread, with what every field has
there, so that a mean does not hide it: marks that can mean several things (`#1`, `P3`, `C1`, `n2`, four digits, a number
between words, a minus sign that may be a hyphen), wells, slides and sections, sides, a second lens, runs or days that only
some names have, and the colour of pictures that the plan leaves alone, as no field tells it. Only the number at the end of a
name and a position go without saying. At most one reading of the marks is offered, with what it would do; it is never used
by itself. Pictures that the plan leaves apart although their names differ in a colour (`w1GFP`, `A647`) are kept apart as a
further difference, and are not the groups where anything else is.

A field has no group when its name has nothing in common with the others, or when it shows another picture again, which
would count one image twice: a `mask`, `crop`, `zoom` or `merge`, a picture saved in a second format (`ant.tif` beside
`ant.nd2`), and the one of all colours beside the colours (`4x.tif` beside `4x_ch00.tif`, as microscopes save them; the plan
leaves both alone). Of the same field the file that holds the most stays: that of the microscope, then colours in files of
their own, then one picture of all; a photograph last. None of this changes how the others are read, and neither does the
order of the files. More groups than an experiment can hold (100, and 50 levels of the further difference) are not read at
all.

The reading can be wrong, so what a researcher sets by hand has to go before it. It was compared twice with answers that
were written by hand from the names and descriptions of public studies, each time once, after the rules were fixed and on
studies that nobody had looked at before. "Seen" is a difference that the screen shows: one group is split, or groups are
together and the mark that tells them apart is among the unread.

| Selections that were read right / left unread / wrong but seen / wrong and not said | Groups | Runs and animals | Control |
|---|---|---|---|
| First evaluation, 75 of 54 studies | 36 / 9 / 28 / 2 | 64 / 5 / 5 / 1 | 63 / 11 / 1 / 0 |
| Second evaluation, 67 of 30 other studies, with rules corrected on the first | 34 / 12 / 19 / 2 | 61 / 6 / 0 / 0 | 59 / 8 / 0 / 0 |
| All 142 with the code of today, on the fields of the plan | 72 / 25 / 43 / 2 | 132 / 9 / 1 / 0 | 122 / 19 / 1 / 0 |

The corrections helped the names on which they were made and not the new ones: the rules of the first evaluation read 36
of the 67 right, the corrected ones 34. What a new study brings are other ways of writing. Examples of every kind stand in
`experiment-reading.test.ts` as they are read, and so do the two that put groups together without a word: where every
image has a number of its own that is said (`Td066_0D`, `Td071_3D`), the mark beside it is not (0D and 3D, a side, a
slide), and a number that is a dose in some names and a slice in others (`MMF 1 1`, `MMF 1`) is said as one and the same.

## The flow view (2026-12-25)

`/workspace?view=flow` goes from the images to the figure on one screen ([design](drafts/researcher-flow/plan.md)): the images
on the left by group and run, the figure on the right. It uses the runtime, the API and the calculations of the other
screens. Nothing links to it until it can do what they do. Code: `components/flow` and `lib/flow`.

**What happens by itself.** Choosing files makes the workspace, called like the chosen folder. Every file is sent and read
([imports](generic-regions.md)), and the images stand where their names put them from the first one on. The stain that
shows the nuclei is read from its name; where no name says it, the screen shows one image in each colour and the researcher
picks one. The nuclei of every image are then detected, their outlines are used as they are, and the figure follows with
every image that is ready; P values appear when all are.

**What is saved, and when.** The groups, runs and names are the experiment design 2.0.0 of the analysis settings. What the
names tell is saved once every image is there (`FlowWorkspace.tsx`, `arriving`): the names of a part of the images can tell
another experiment. Each change is saved at once, one after the other (`use-actions.ts`), and can be taken back (`1 つ戻す`,
Ctrl+Z).

| What is on the screen | Where it comes from |
|---|---|
| Groups, a further difference, runs or animals, the control | `readExperiment` ([Groups, runs and the control](#groups-runs-and-the-control)), of all names together; in a file with several pictures the picture's own name counts like a file in a folder (`image-names.ts`) |
| The images that are chosen, and what can be done with them | In the place of the stains, so that no image moves when the first one is ticked. The pictures are one stop for the Tab key; the arrow keys go from one to the next (`next-picture.ts`), Space chooses, Enter opens |
| One button such as 「0512、0519、0602 を、3 回の実験にする」 | The one thing that marks which can mean several things most probably mean. It is never done by itself |
| 「Excel の表を貼って分ける」, and the row that says what a table was understood to say | [Pasting a table](#pasting-a-table) |
| The picture of the plate, 「ウェルで選ぶ」 | Where the names of images hold wells and some of them have no group (`wells.ts`, `Plate.tsx`). It selects images and does nothing else: the groups are given with what stands above the images for every selection. Sweeping over wells, a click on a letter or a number, and the corner for the whole plate; with Ctrl or Shift beside what is chosen already. The plate is one stop for the Tab key: arrow keys, Home and End move, Space chooses, Shift with an arrow key goes on. A filled ring is a well whose images have a group. Plates of 6 to 1536 wells; several plates lie on top of each other until one of them is picked |
| Which files are one image | `planOf` ([Which files are one field](#which-files-are-one-field)) |
| Small pictures with their outlines | Reduced pictures, loaded when they come into view, four at a time (`pictures.ts`), every stain on [one scale of brightness](display.md#shared-display-range-120-all-images-side-by-side-2026-12-25) in all images |
| The order of the groups, and 「対照」 | As their names tell it: the control first, doses, times and degrees by their amount (`group-order.ts`). A group that is named or renamed by hand stands where its name belongs as well, unless the researcher put the groups in an order of their own (`settle.ts`). Where there is little room, the doses of a drug stand below its name, which is written once (`families.ts`) |
| The figure, its numbers and the lines beside it | `POST …/live-comparison`, which saves nothing. The API decides what is compared with what; `words.ts` holds the sentences. At most two lines are shown, the others behind 「ほか n 件」. The measure of the figure is asked for first, those of the small figures with a second question (`use-live.ts`) |
| 「比べる組を選ぶ」, from three groups on | Two groups pressed one after the other in the figure are compared, and pressed once more no longer (`pairs.ts`). It begins with the pairs that the figure shows; 「対照との比較に戻す」 takes the choice away. The pairs are saved with the experiment (`contrasts`). The API corrects the p values for as many pairs as there are |
| 「あと 1 回で p 値が出る」 and 「いま出す」 | Two runs give no p value by themselves; asked for, it is given, and stays with the experiment (`p_from`) |
| 「背景を引いた値」, 「記録のままの値」 beside the title | How the API compared the brightness of all images alike |
| The measure to begin with | The brightness of the first stain; for a stain that one counts in the nucleus (Ki67, EdU, c-Fos …) the share of positive nuclei (`measures.ts`, `isCounted`). The others are chosen at the title of the figure, or among the small figures below it |
| 「陽性の境目」 | The limit of the [positive nuclei](methods.md#positive-nuclei-100-2026-12-25-no-analysis-uses-it-yet) of every run over the histogram of its nuclei, all from the API. One slider moves all limits together (`PositiveLimit.tsx`). While it moves, the figure and the outlines follow, one question after the other (`useFollowing`); let go, its place is saved with the experiment (`shifts`) and can be taken back. On the images a positive nucleus is outlined in yellow and filled, the others are thin and pale. Around nuclei that are small on a picture every line is thinner, so that the image can be seen (`lineOf`) |
| A hollow point, 「外すと +8%」 and 「外す」 | A run whose groups were taken with other settings: the API names it and says what the difference would be without it. Nothing is left out by itself |
| 「図を保存」 | The comparison is calculated as every kept one is (cohort, review, common statistics) and its files are downloaded, with the values that the screen shows |

An image whose nuclei could not be found keeps its place, with the reason and a way to try again. It is not in the figure,
and one line says so; so does one for images that were detected with other settings than most, with a button that detects them
again. An image that the researcher takes out is listed below the others and comes back with one click. A kept figure names the
design that it was shown with, so another window cannot change it on the way. A fault in one of the two panels stays in it
(`Guard.tsx`): the other can still be used, and the panel shows the next answer.

### Pasting a table

For images whose names do not say what they are. The researcher copies cells in Excel and presses Ctrl+V anywhere on the
screen but in a field, or uses the button beside the images without a group. The images are divided at once. One row says
what was understood (「表から分けた。群：Line（CRISPR、DMD、Healthy）、n：Experiment（3 回）」), 「1 つ戻す」 takes it back, and the row goes with the next
change. A table that comes while images are still read divides them when all are here and what their names say is saved.

| Step | What is done |
|---|---|
| Cells (`cells.ts`) | Tabs as every program for tables copies them, or the commas or semicolons of a CSV file, with cells in quotes. Which cells were merged is read from the page that Excel puts beside the text; without it, empty cells get the text above them only where every text stands above empty cells of its own |
| The form (`table.ts`, `table-forms.ts`, `table-plate.ts`) | A list, with or without a header, titles above it or not; a list on its side; blocks side by side, or below each other with a title above each; several animals in one cell (`m1, m2`, `1-4`); a column for every group; a plate with its letters and numbers, also several of them for the drug and the dose, turned, or without letters and numbers where it has the size of the plate |
| Which row is which image (`table-key.ts`) | What is certain goes first: the whole name of the file, then a part of it or a well in any spelling, then a number that stands at one place in all names, or a day. A less certain way counts only where it finds half as many images again, and a number alone has to find 60%. Up to four columns together. Where two numbers of the names fit as well, nothing is divided: two buttons show what each would mean for one image. Where the groups are the same either way, or where some names go on behind the number with a point (`HUVEC1.2` beside `HUVEC2`), only n is open: the column is offered for it (「Sample を個体にする」). What stands behind a point is a part of the number before it, so `HUVEC1.2` is never sample 2 |
| What a column is (`table-words.ts`) | The words above it, in English and Japanese, and the form of its cells. Units go from the header to the names of the groups (`Dose (nM)`, 10 is 「10 nM」) |
| Groups and a further difference | Columns that go together are one difference (a drug and its dose), those that are crossed are two. A treatment comes before a genotype, a time last |
| Cells that say there is nothing to say (`N/A`, `NA`, `null`, 「不明」) | In the column of the groups or of the further difference they are a value like any other, under the name that the table gives them: `NA` may be sodium, and no image loses its group for it. Where another column of the condition has a word, that word is the name. In all other columns (animals, runs, measurements) they say nothing. An empty cell gives no group, and the images are told |
| What n counts | Animals and people before runs. Numbers that begin anew (1, 2, 3 under one day, cage or group and again under the next) are other animals; those that have a name (m101), stand in rows below each other, or are two tissues or sides of one body or the cells of a donor are the same. No run is made of a replicate on one plate, of the day on which the pictures were taken, or of a day on which only one group was done |

What the names, or the words of a cell, surely say divides beside the columns (`conditionsIn` in `by-table.ts`): one of their values is a
wild type or a control, or they are times or doses; nearly every image has one, every value has several images, and it differs within most
of the groups. What only repeats the name of the group divides nothing. A column that says how a picture was made or saved (`Z-stack, tif`,
`FRAP`, `Screenshot`) is never the group. n is counted from numbers of samples as well, anew in every group, and from what names or cells call
an animal (`mouse718`); a column with another value for every image is never offered for it.

**Reading a table with AI is closed** ([design](drafts/researcher-flow/table-reading.md)). While `GET /v1/ai/table-reading` answers `enabled: false`, nothing of it stands on the screen, nothing is asked and no table is kept. Once open:

| Part | What it does |
|---|---|
| `table-asked.ts` | What is sent, with people and long numbers replaced, in 24,576 bytes at most; the key by which a table that comes again is known |
| `use-table-reading.ts` | The first table of an account offers 「AI で読む」 once; the division by the rules and its p value do not wait for it. From then on every table is read as it is pasted: groups and points stand at once, and the p value waits for at most 15 seconds. An answer in time divides the images anew. An answer that comes later, one that finds the researcher's own change, or a hand on a button or within a second of the last press, is offered in the first row, in the place of what stood there, with 「この分け方にする」. A failure is not told: the rules count |
| `table-answer.ts` | Holds the answer against the table, field by field, and hands it to the same functions as the presses. n stays open where the answer does not say it, and animals begin anew only where it says so, or between a wild type and a knockout |
| `table-division.ts` | What the columns were used for, in tokens: kept with the analysis, there again when it is opened, and used for the same table elsewhere when the researcher corrected it |
| `TableAi.tsx`, `table-ai.ts` | What the first row says of it, the offer with 「送るもの」, the AI settings, and every sentence about it. `TABLE_AI_PUBLISHED` puts the sentences into the privacy policy and the scope of the AI |

Nothing in the figure's column moves when a p value comes: its words stand there from the beginning, with an empty place for each p value.

**Whatever was put together is said by its values** (`table-mixed.ts`). A mean hides what it unites, and a wrong division without a word is
the worst fault. So every difference among the images of one group that the table or the names know either divides them or is told below
the first row. It is left out only when **one** difference that is told, with all its values, says the same; never because several of them together
would. Names and sentences are taken apart place by place (`placesOf` in `experiment-reading.ts`): `mel_Erastin_conc_5` is a drug and a
dose, each told with its own values.

The note is two rows. The first says by which columns the images are divided and what n counts (`columnsSaid` in `table-said.ts`). The second
says the differences by their values, in one line: 「同じ群にある違い：WT・hir2、rig 1・rig 2」. First stands what may change n. Then come the
differences that look like a condition (under a word for a treatment, a genotype, a dose or a time, or by few values that say one), and then
words that nearly every image has, numbers, remarks, words of a few images, and what has more values than can be read. Only where the line is
full does it end with 「ほか N 件」: the width of the values is measured on the screen, and measured again when the window changes (`fold.ts`).

A single difference has its button beside it. All others, and what divides the images already, are changed behind 「列の使い方」. Every button
says by itself what it does: 「WT と hir2 でも分ける」, 「Mouse を n として数える」, 「d1・d2・d3 を別の実験回として数える」, 「Group で分けない」.

**n is said in one way everywhere** (`unit-words.ts`): 「n：マウス（各群 3 匹）」 above the images and beside the figure, 「マウス 1 匹の平均（n = 3）」
for the points. The word comes from the heading of the column or the names of the animals; where nothing says it, it is 「個体」. Animals that
several groups hold are said to be the same: 「どの群も同じ 3 匹」, 「各群 4 匹、計 6 匹」. The count, the lines, the colours and the p value
go by the ids of the animals in the design: the API matches groups only through an animal that several of them hold, and names every one of them
in its answer (`units`). Mouse 1 of the wild types and mouse 1 of the knockouts are two, without a line, without a shared colour, and compared as
independent. `matched-cases.json` holds the calculation and the stand-in of the browser tests to the same cases.

| The row says | When |
|---|---|
| 「同じ群にある違い：DMSO・Wort・BrefA」 | A column, or a place in the names or in the words of a cell, differs within a group. Six values are written out, of more the first three and how many there are |
| 「同じ番号は同じ個体：HSF2BP・BRME1」 | Nothing but its number says that two images show one animal (or one run), the numbers are counted from 1 under both values, and it is told nowhere else |
| 「n の候補：Sample」 | A column, or a place in the names, may say what n counts, and nothing else does |
| 「n：名前の日付（3 回）」 | The table does not say the runs, and the names do |
| 「（9 枚のうち 8 枚）」 | The table names only some of the images |
| 「1 枚の中で違う：…」 | The table says several things of single images, so that it can divide none of them |
| 「表にない画像」, 「群が空の画像」, 「行が食い違う画像」 | With a click that chooses them |

A difference goes without a word for five reasons alone, and `silentOf` is the only place that gives one: the column names the image, the
animal or the run, says a place (a well, a section), or was measured. Numbers of the names that only count (1, 2, 3; s1, s2) are those of the
pictures. `invariant.test.ts` tests the rule and not the code that follows it: it compares the cells and the names themselves with what
the screen says, for 33 headings with 13 kinds of values each, for folders and names, and for the public tables below, whose silent columns
were looked at and written down by hand with their reasons (`silent` in `tables.json`). It has one case for every kind of error that the
measurements below found, in words of its own. 「列の使い方」 shows what every column was taken for,
and changes it in one step.

What a table says goes before what the names had said; images that it does not name stay where they are. Its groups are put in
order like all others (`by-table.ts`, `settle.ts`), and are kept with `read_from.place` `"table"`. Images that are added later are
not placed by the earlier table.

**How well it reads** was tried on tables that laboratories have published beside their images (names and tables only). The studies to
look at once were drawn before anything was read, and their right answers were written down and committed before the reader saw them
([table-studies.json](../fixtures/public/flow/table-studies.json), with the studies that were opened and not used, and why).

| Studies | Right | Partly, and the screen says what is missing | Wrong, and to be seen | **Wrong without a word** |
|---|---|---|---|---|
| 43 that it was made with | 28 | 15 | 0 | 0 |
| First look: 100 opened, 34 usable | 12 | 12 | 3 | **7** |
| Second look, after the repair: 51 opened, 35 usable | 19 | 12 | 0 | **4** |
| Third look, by somebody who had not written the reader: 57 usable | 17 | 25 | 8 | **7** |
| Fourth look, by somebody else again, with stricter rules fixed before: 33 usable | 9 | 18 together, and 1 table not found | | **5** |

The causes of the errors were repaired after each look. After the third the rule above took the place of single repairs; after the fourth, names
and sentences are taken apart, and a difference is left out only when one other says the same. All 202 studies have been seen now, so what
follows says nothing about a table that nobody has seen: at the last honest measurement about one in seven was wrong without a word. By the rules of the
fourth look, judged by a program alike before and after that repair, 98 of the 202 were right and 107 are. What matters to a researcher
is the way from there to the right division: it takes at most two presses in 154 studies. In a third of the others the table lacks
images, whose groups are given by hand. Of about 1,350 differences that are told, one in five is a condition. Until something is pressed, a
mistake in 10 of the 202 is not told by its values, and in 12 before the folded line had names; where the headings in that line (at a
width of 1440) are taken as told, it is 2: S-BIAD570, whose line has no room for two targets and where one person too few is counted, and S-BIAD130, where a
difference of the names is not told at all. The commonest reason for 「partly」 is a stain,
a tissue or an antibody that differs within the groups, which is told and not used; then n that the table does not say. One table is still
read wrongly to everybody's eyes: S-BIAD1207 writes the numbers of samples where the name of the group belongs. `tables.test.ts` keeps 24
of these tables, cut down to a few images of each group, so that a change of the words or rules does not alter them unnoticed.

**Checked** by `tests/flow.spec.ts` and `tests/flow-table.spec.ts` against an imitated service, by the unit tests beside the code, and on public images with
`scripts/flow_yardsticks.py run --view flow` ([yardsticks](flow-yardsticks.md)).

## Data boundary

Research pixels go directly from browser to API. No Next.js server action, image
optimization, analytics, service worker, persistent Query cache, or localStorage is used
(the public demo stores only its guide dismissal and never handles research data).
Blob URLs are revoked when preview/result components change or unmount. Logout clears
in-memory queries. All API fetches use `credentials: include` and `cache: no-store`;
mutation requests add `X-Cytellect-Request: 1`. The server validates Origin.
Save outputs before the 24-hour activity-based retention expires.

## Browser verification

Use synthetic fixtures or the explicitly licensed public sample assets; never user research data. Set `CYTELLECT_TEST_INVITE_FILE` to a file outside
the checkout containing a fresh development-only invite, and
`CYTELLECT_TEST_DATA_DIR` to the same local test API data directory so the test can
issue later fresh invites through the operator CLI if configured.
Run API and worker, start the Web server, then `pnpm test:e2e`.
No invitation, cookie, or private research content is printed or recorded in test artifacts.
Browser tests cannot establish real-image scientific validity or production-host security.

## Public demo (/demo)

The public build (no `NEXT_PUBLIC_API_ORIGIN`) serves `/demo`: the production workspace
(`ConnectedWorkspace` in showcase mode) on registered public images that are already detected
and measured, with saved statistics and figures. Everything except adding images works as in
production and is computed by the same API and analysis package, serverless. The architecture,
the shared contracts and the demo files are described in [the showcase document](showcase.md).
`/workspace` on the public build redirects to `/demo`; installations with an API (local package,
Docker, development) keep their workspace at `/` and `/workspace` and have no `/demo`. The former
review route `/workspace-review` (the workspace without its session gate) redirects to `/workspace`.

- Transport: `lib/showcase` answers visitors from recordings only, on every device and without
  waiting: the recorded GET responses (`/showcase/snapshot/`, every field, region and channel)
  paint the view, and the recorded tour (`snapshot/journal.json`) answers changes. The in-browser
  API (Pyodide) is never fetched or started for visitors; it runs only for the build-time recorder.
  No request reaches `/v1` on any server or a local service.
- An operation the recording does not hold (a hand-drawn outline correction, a measurement under
  unrecorded settings) shows an information notice at once ("公開デモに記録していません"), never
  the error banner. Unrecorded detection conditions, unrecorded AI instructions and uploads are
  notices too.
- The same as in production: several stains open as a colour merge (重ねて表示: the nuclear stain blue,
  each other used stain the colour of its channel position, so assigning the nuclear stain recolours only that channel; choosing one stain shows it alone;
  side by side too, each stain on the range the two images share, #317 B7); nucleoli and nucleoplasm
  open on the nucleolar marker with the adopted nuclei outlined faintly (in the nucleolar view a click
  inside a nucleus, outside its nucleoli, selects the nucleolus of that nucleus nearest to the click and
  marks the nucleus with 「核 12：核小体 3」; a nucleus without one is marked 「核 12：核小体 0」 and leaves no
  nucleolus selected; a selected nucleolus states its nucleus the same way); side by side (2 画面) each
  pane has the outline tools of one field; focusing the AI composer opens the AI panel;
  `?step=image|statistics|figure` opens that tab; statistics and figures open on the latest saved
  result, and saved comparisons switch with one click (保存した比較); a condition chosen in the side
  panel opens its own saved result at once, and without one the demo replays its recorded calculation
  (production describes it; a test runs only on 計算), never showing another condition's
  result (genellect/cytellect#257 D-1), and グラフ follows the same choice both ways (a saved figure chosen
  there sets the side panel; SR-04); a design of two or more groups is compared (分布 is offered only
  to a design without a comparison, or when every pair holds saturated pixels), an analysis the measure
  or design cannot have is changed with its reason in one line under 解析 (SR-04), and a comparison
  opens 視野ごとの分布 (the fields behind it, group → run → field) as a check inside the result
  (owner decisions 15 and 19, 2026-11-21); a measure is named the same way on the side panel, the saved
  comparisons and the result (「核小体の平均輝度（NPM1）」, by the recorded stain); the settings panel starts
  closed and opens with 設定. In production a drop of files or folders adds images as the 画像 and
  フォルダー buttons do: the files go to the list of chosen files, and nothing is registered or placed in a
  group before the researcher adds them there (the list of chosen files, above).
- Production only, 統計 asks one question ([genellect/cytellect#337](https://github.com/genellect/cytellect/issues/337)): how the cells of the runs were prepared
  (「Rep1〜3 の細胞」: 別々に用意した, 同じ細胞を分けた, 分からない), beside the dates the files record. Nothing is
  chosen at first, and only the p value and the confidence interval depend on it; means, differences, each run's values
  and the figure show without it (E-05). Where no answer could give a p value (the records or the dates withhold the
  test, or there are too few runs), the reason stands in place of the choice. Before a test the heading says what each run
  showed (「…は、3 回とも縮小（5.2〜20%）」), so it never reads as more than the tested one. The regions and fields are those adopted in 画像, pairing follows the layout,
  the acquisition is compared from the files' records ([Acquisition records](methods.md#acquisition-records-100)) and its
  differences are said above the result, and nuclei without an established nucleolus are kept as missing under
  `unresolved-as-missing/1.0.0` and counted in the result's n. Outlines not yet adopted are offered in the result's
  place (「検出した輪郭：3 視野」 with the action that adopts them, or the reason it cannot and the next step), apart from
  fields not yet measured (「画像：未測定 3 視野 →」, requirement U05). For nucleoli not yet measured, the line beside
  「必要な測定値を計算」 says what they will be detected from (「NPM1 の陽性領域」 when the files record NPM1, UBF or FBL,
  else 「Hoechst の暗い部分」; requirement A02); the image says it beside their count. 「必要な測定値を計算」 measures only the fields with
  neither, never adopting; while outlines can be adopted it waits for them, as measuring other fields first would change
  what their run was made from. Groups and runs typed in 統計 without a design are compared the same way. The demo keeps
  the screen and the requests of its recording.
- Demo only: the AI composer also offers the recorded instructions (`snapshot/proposal-examples.json`)
  as examples. The header shows a デモ badge with the image source and limits (`snapshot/dataset.json`)
  and a ダウンロード link. Image, folder, drag-and-drop and CSV intake open a dialog that points to the
  Windows/Docker versions. A four-step guide (画像と輪郭 → 測定値 → 統計 → グラフと書き出し) opens from
  「使い方」; it never opens by itself, so the image and results show at once.
- Controls whose results cannot be recorded are fixed to the recorded values with a short note and
  shown as locked (statistics method and design, experiment information, figure labels, axes,
  colours and sizes). The detection conditions, nuclear stain and background correction are shown
  as the recorded settings of the adopted result (text, not controls), so the demo offers no
  detection inputs; cell ROIs and GFP, absent from the dataset, are not offered. Missing optional
  demo files leave the matching controls as in production.
- Development without the demo build: `scripts/dev_showcase_backend.py` serves the same
  boot/handle contract from a local CPython API with a threshold stand-in for detection, for
  builds made with `NEXT_PUBLIC_SHOWCASE_DEV_BACKEND=http://127.0.0.1:8000` (loopback only; never
  for a published build). Its numbers are not results. `tests/showcase.spec.ts` walks the
  features against either backend (`CYTELLECT_SHOWCASE_DEV_BACKEND` for the development one) and
  skips with a message when neither is available.

The demo numbers illustrate the software on public images; they establish neither detection
accuracy nor scientific validity on laboratory images. The former explorer
(`apps/web/public/demo/bbbc013`, `bbbc039`, `4dn-ncl`) and the recorded-output prototype were
removed. The landing page shows images and figures recorded from this demo (`apps/web/public/marketing/lp-*`).

UI reference: [QuPath first steps](https://qupath.readthedocs.io/en/stable/docs/starting/first_steps.html)
object selection, annotations and measurement inspection; [OMERO](https://www.openmicroscopy.org/omero/)
for image-centred browser organization. No upstream UI code or assets were copied.

## Search engines

Only the landing page (`/`) and, on the public demo build, `/demo` are offered to search
engines; every other page is `noindex` (`app/layout.tsx`). `robots.txt` allows crawling so
that crawlers can read those `noindex` tags, and `sitemap.xml` lists the indexed pages with
canonical links (`src/lib/site.ts`).

| Build variable (hosting project) | Effect |
|---|---|
| `VERCEL_PROJECT_PRODUCTION_URL` | Set by Vercel; the public origin, e.g. `https://cytellect.app` |
| `CYTELLECT_SITE_URL` | Overrides the origin (bare `https://` origin, e.g. after moving to a custom domain) |
| `CYTELLECT_GOOGLE_SITE_VERIFICATION` | Google Search Console HTML-tag token (`google-site-verification`) on `/` |
| `CYTELLECT_BING_SITE_VERIFICATION` | Bing Webmaster Tools HTML-tag token (`msvalidate.01`) on `/` |

The tokens are public by design but belong to whoever owns the Search Console property, so
they live in the hosting project's environment, not the repository. A build without a public
origin (local package, an analysis API on this computer, other hosts without the variables)
serves `Disallow: /` and an empty sitemap.

Registration (owner): add a URL-prefix property for the origin in Google Search Console, set
the HTML-tag token, redeploy production and verify, then submit `sitemap.xml`. In Bing
Webmaster Tools, import the property from Search Console (or set the Bing token the same way).
Keep the tokens set afterwards; removing them revokes verification.

### Custom domain

The public site is served at `https://cytellect.app` (Cloudflare Registrar and DNS; the
records point to Vercel with the Cloudflare proxy off). The former address
`cytellect.vercel.app` answers every path with a permanent (308) redirect to the same path
and query on `cytellect.app` (`next.config.ts`); preview deployments are not redirected.
The redirect is kept indefinitely so links in papers, released packages and documents keep
working. `www.cytellect.app` redirects to the apex in the Vercel domain settings.

Page measurement accepts only `https://cytellect.app` (`LandingAnalytics.tsx`,
`public/lp-metrics.js`), so previews and the former address are never counted. Indexed pages
also carry Open Graph and X card metadata built from the public origin (`sharePreview` in
`src/lib/site.ts`). The domain sends no mail yet: its SPF (`v=spf1 -all`) and DMARC
(`p=reject`) records reject spoofed senders until a sending service is configured.

## Accessible editing and browser boundary

The image viewer offers pointer polygon placement and equivalent numeric coordinate input.
Native labelled controls expose mask layer, selected IDs and parent nucleus ID.
The public demo uses the same workspace controls at desktop/mobile widths.
Public previews are display transforms; their pixel values never replace raw measurements.

## Verified checkpoint (2026-10-02)

- TypeScript and ESLint: passed without errors or warnings.
- Vitest private transport checks: 2 passed.
- Optimized Next production build: / and /demo generated successfully.
- Private Playwright workflow: 2 passed. Real Fiji processed six artificial fields;
  browser verified manual ROI editing, remeasurement, Undo/Redo, QC review, paired
  statistics, figure/ZIP retrieval, separate-session image denial, and TIFF registration.
- Public production browser checks: 2 passed. Licensed 4DN/BBBC039 object selection,
  source table download, desktop 1440 and mobile 390 layouts, no horizontal overflow
  or page errors. With no API configured, the build made no /v1 or localhost:8000 request.
- Browser localStorage and sessionStorage remained empty in the private workflow.

These checks establish the tested interactions and local integration. They do not
establish hosted private-backend operation, private-experiment scientific validity,
or successful researcher PoC evaluation.


## Optional channels and public GFP sample (2026-10-03)

The upload form distinguishes NCL analysis (nuclear stain + NCL, optional GFP)
from nuclear GFP analysis (nuclear stain + GFP). OME mappings declare both ordered
roles and channel indices. Missing channels are never replaced with another stain.
Viewer tabs, manual-ROI tables and statistical options follow stored channel roles.
GFP-only analysis omits nucleolar controls and NCL measurements; GFP cannot be
regressed on itself. Native NCL fields without GFP have no GFP selection controls.

The third public sample is BBBC013 A01, DRAQ nuclear stain and FKHR-EGFP, with no
NCL. Images are attributed to Ilya Ravkin under CC BY 3.0. Published 8-bit BMP
samples were preserved in TIFF containers; this is not a claim of validated
camera-native FRM intensities. The public page shows precomputed raw measurements
and actual Fiji contours, with the precise ImageJ comparison scope in its notes.
Its former derived assets (`apps/web/public/demo/bbbc013/manifest.json`) remain in Git history.

Figure controls offer Nature single-column (89 mm), double-column (183 mm) and
custom widths. Nature presets constrain type to 5–7 pt and height to 170 mm;
editable height remains explicit. Selecting an unpaired test disables the paired
plot. Figure data, source caption and model predictions have authenticated downloads.
A journal-size preset is a formatting option, not scientific or submission approval.

Verification at this checkpoint: three additional private browser checks passed,
including real BBBC013 two-channel upload and Fiji field trial, two-channel native
NCL OME registration, and the three-channel upload/access-isolation regression.
The production public viewer passed desktop/mobile selection, channel switching,
350-row GFP table/CSV, zero page/console errors and zero unconfigured API requests.
The first published checkpoint (f172afb) was separately tested at
https://cytellect.vercel.app on desktop/mobile; this does not establish deployment
of subsequent changes or a hosted private analysis server.

The updated full private workflow also passed (4.1 minutes): six-field actual Fiji,
manual ROI/revision navigation, review, paired statistics, Nature 89 mm figure
source/caption retrieval and reproducibility ZIP. This remains synthetic numerical
integration evidence, separate from the BBBC013 real-image field trial.


## The three builds

| Build | Command | Result | API it calls |
|---|---|---|---|
| Public site, Docker, `dev.py serve` | `pnpm build` | a Next.js server | `NEXT_PUBLIC_API_ORIGIN`, fixed at build time; without it, none: the public site with its demo |
| PC edition | `pnpm --filter @cytellect/web build:local` (`CYTELLECT_WEB_MODE=local`) | static files in `apps/web/out` | `/v1` on the same loopback address |
| Web service | `pnpm --filter @cytellect/web build:cloud` (`CYTELLECT_WEB_MODE=cloud`) | static files in `apps/web/out` | `/v1` on the same address |

The file name of a page says which builds hold it (`pageExtensions` in `next.config.ts`): `page.tsx` all three,
`page.site.tsx` the first two, `page.cloud.tsx` only the Web service. `robots.ts` and `sitemap.ts` keep their plain
names: as `robots.site.ts` and `sitemap.site.ts` Next.js drops them from the public site.

## Packaged local browser workspace

`pnpm --filter @cytellect/web build:local` builds a static browser bundle in
`apps/web/out`. It uses relative `/v1` URLs and ignores `NEXT_PUBLIC_API_ORIGIN`.
It refuses API requests when opened on a non-loopback hostname. No public page
probes localhost or creates a local session.

The local API wrapper serves the static files and `/v1` on the same origin,
normally `http://127.0.0.1:8765`. The browser reads `/v1/local/setup`, displays
workspace/Fiji configuration status and, only after clicking `解析を開始`, posts
`/v1/local/session` with the CSRF header. The server issues an HttpOnly cookie;
no invitation token, URL credential, localStorage or sessionStorage is used.
Fiji configured status is not a claim of validated image-analysis accuracy.

`/workspace` first asks `GET /v1/local/session`. It gives the same answer as
`GET /v1/session`, but as 200 with `authenticated: false` before the start and
after a relaunch revokes the cookie, instead of a 401 that the browser logs as an
error; a GET never issues a session. The cloud sign-in routes (`/v1/account*`)
accept only this PC's own session, not an invitation's, so local browser tests
open the workspace with `POST /v1/local/session`, as `解析を開始` does.

Connection failures (genellect/cytellect#284) are told apart in the API client
(`apps/web/src/lib/api.ts`, state in `lib/local-connection.ts`) and shown by
`ConnectionNotice` above the workspace, which then hides the general error line
and its 「再読み込み」:

| Failure | Detected as | Workspace |
|---|---|---|
| No answer (not sent, or the answer lost) | `fetch` throws; the client raises `api_unreachable` with status 0 instead of the browser's `Failed to fetch` | 「ローカルのサービス：接続なし」, 「再接続」, 「再開には、デスクトップの「Cytellect」の起動が必要です。」; `/v1/local/setup` is checked every 5 seconds |
| Ended session | 401 `session_required` on a page that has used a session | `POST /v1/local/session`, then the same request once more (one shared renewal for concurrent requests). A second 401 shows 「作業画面のセッション：終了」 and 「再接続」 |
| Wrong origin | 403 `local_origin_required`, or a non-loopback page | 「ローカルのサービス：接続の拒否」 and 「作業画面には、デスクトップの「Cytellect」から開いた画面が必要です。」 |

A request without an answer is never repeated, because the API may have
accepted it; a 401 is answered before the route runs, so its single repeat
writes nothing twice. Session routes, an explicit `DELETE /v1/session` and a
page that has not used a session yet (it starts from 「解析を開始」) are never
renewed. When the service answers again, the runtime's `reconnected` reads the
rows and fields again: a row whose upload reached the API shows as registered,
a `pending` row keeps its names for 「差し替え」 under the same row ID, and
recorded targets are placed. A new workspace with nothing saved yet has nothing
to re-read and is never replaced by the workspace that was open before it. The notice also shows the previous launcher run's
abnormal stop from `GET /v1/local/previous-stop`
(「前回の停止：計算処理の停止 · 11月23日 18:28」; codes in
[local delivery](local.md#stop-and-restart-停止と再開)) until the researcher closes it; the browser
remembers the closed stop's reason and time, so a reload does not show it again. The hosted build keeps
its session rules (no renewal, no notice); its no-answer error reads
「APIに接続できません。…」. `tests/local-connection.spec.ts` checks the notice
against the local static build with mocked routes (`CYTELLECT_LOCAL_UI_URL`).

Onboarding and the upload form state that images are saved locally. The retention
period is 24 hours after explicit activity. Data that expires while the application
is closed is deleted on the next launch; browser copy does not imply a background
service continues while the application or computer is stopped.

The real local wrapper and worker were tested with the exported bundle: session
bootstrap, forbidden external-origin bootstrap, DRAQ/FKHR-EGFP TIFF registration,
actual Fiji processing, review, ZIP download and retained work after reload passed.
No external-origin request or page exception occurred; desktop/mobile onboarding
had no horizontal overflow. Run this integration with `CYTELLECT_TEST_LOCAL=1`,
`CYTELLECT_WEB_URL=http://127.0.0.1:8765` and Playwright
`tests/local-workspace.spec.ts`. It uses the registered BBBC013 public data.
`tests/local-workspace-start.spec.ts` checks, without images or Fiji, that opening
`/workspace` and starting it give no 401 and no console error.
Installer distribution is separate from this browser bundle; the public UI does
not advertise a download until a concrete release artifact is available.

## Web service build

`build:cloud` exports the screens of the Web service only: the analysis screen, at `/` and `/workspace/`. The landing
page, the demo, the planner, the download page, the privacy policy and `/legacy` are not in it. The screens call `/v1`
on the address that serves them and none of the PC edition's own routes (`/v1/local/*`); they show no PC account,
update or connection notice, no demo and no download. A run is read once a second (the other builds: every half
second), `cytellect` at the top left opens `/`, and `robots.txt` refuses every crawler.

Chosen images are judged in the browser (`apps/web/src/lib/workspace/tiff-header.ts`), four at once and together up to
256 MiB, instead of by `POST /v1/intake/inspect`: no byte of an image is sent before 追加. The role, reason, shape and
channel names are the ones registration would give, and the thumbnail is the same to within 1 per pixel
([inspection before registration](generic-regions.md#inspection-before-registration)). It is left out for tiles, packed
bits and compressions other than LZW and Deflate. Two things only registration finds: what is broken behind a sound
header, such as compressed pixels, and what is wrong with a file this reader cannot tell about, such as a maker's own
format, pages of different kinds or a description over 2 MiB. Such a file waits as 追加待ち, and a refusal then shows
in its row. The other builds never load this file.

The Web service has its own texts where those of the other builds speak of the PC, its administrator, an invitation
or the installation: `apps/web/src/lib/cloud-messages.ts`, read before the table in `lib/api.ts`. A failure that only
the Web service has gets its text there, one that the PC edition has too in `api.ts`. The screens say that the AI is
usable, stopped or cannot be read, and offer no set-up and no check of its service. A run's step that the service
holds back (`waiting`) says why for its field, and in the header unless a chosen action waits behind the detection.
`cloud-messages.test.ts` reads every code of both tables and of the
[contract](drafts/cloud-migration/contracts.md#83-失敗のコード); it fails on a word of the PC edition, and on a
sentence that differs from the contract's.

The files hold no address, so one build serves every environment. Its version is `CYTELLECT_BUILD_ID`: the full commit
(40 characters) that the API of the same release reports as `CYTELLECT_CODE_REVISION`, or `development` when it is not
set. The version is Next.js's build id, `NEXT_PUBLIC_CYTELLECT_BUILD` in the screens, and `{"commit": "<version>"}` in
`version.json`. Values that other builds take from the environment (`NEXT_PUBLIC_*`) are ignored.

`apps/web/scripts/build-cloud.mjs` then reduces `out/` to a fixed list of names. It removes what `public/` holds for the
public site (`showcase`, `marketing`, `lp-metrics.*`) and stops at a name on neither list
(`cloud_export_unexpected: <name>`) or at a file over 25 MiB, the most Cloudflare Workers serve. To add a screen, write its
`page.cloud.tsx` and put its folder in that list; for a new folder in `public/`, put it in one of the two lists.

The entry Worker (`services/app-worker`, not deployed yet) puts these files and `/v1` on one address: it checks the
sign-in at the relay and passes the requests on to the API. A release places its folder `dist`, made of a finished `out/`
by this command:

```sh
pnpm --filter @cytellect/app-worker assets --out "$PWD/apps/web/out" --dist dist \
  --object-origin https://objects.example.com --live https://app.example.com
```

`--object-origin` is the address of the object store, `--live` that of the screens: `https://` and a host, nothing else.
The command prints neither, but pnpm prints the command line. A release whose log is public therefore runs
`node scripts/assets.mjs` in `services/app-worker` instead. The command adds two things to the export:

- `_headers`, because a static export carries none: the security headers of `next.config.ts`, with the object store in
  `connect-src`, where the browser sends images directly. No file is marked `immutable`. Cloudflare puts these headers on
  a 404 too, and one from the seconds in which a release spreads would stay in a browser for a year.
- The scripts and styles (`/_next/static/`) of earlier versions, for 14 days (UTC) after the release that no longer uses
  them. A page opened before that release can still load what it has not needed yet, such as the reader of chosen images.
  They are fetched from the live version, whose `/_next/static/kept.json` lists every file with its SHA-256 and, for those
  of earlier versions, the last day. The command writes this list anew for the next release.

It prints how many files the folder has. `"first":true` means that nothing of an earlier version is in it: the live address
has no such list (a 404), so nothing has been released there yet. The command asks for each file up to three times. Any
other failure stops it, so that a release never drops a file in use unnoticed. When the live version cannot be read, or is
not to be trusted, `--live none` takes nothing over from it. A page that is open then has to be loaded again.

`dist` exists only when it is complete. A run that stops leaves none, and removes that of an earlier run. Only the last two
reasons in this table stop it before it touches anything.

| Message | Reason |
|---|---|
| `previous_list_unavailable_<status or cause>`, `previous_list_invalid` | The list of the live version does not come, or is none |
| `previous_file_unavailable_<status or cause>_<name>`, `previous_file_changed_<name>` | A file of an earlier version does not come, or is not the one in the list |
| `file_too_large_<name>`, `too_many_files_<number>` | Over Cloudflare's limits for one version of a Worker: 25 MiB a file, 20,000 files |
| `export_unfinished`, `part_name_unsupported_<name>` | `out/` is not the result of a finished build, or has a file name that the next release would refuse in the list |
| `object_origin_invalid`, `live_address_invalid` | An address is not `https://` and a host |
| `dist_is_another_folder` | `dist` holds something other than screens (no `index.html`), or is the export itself, a folder in it or one above it. Or the export is in `dist.partial`, where the command works |
| `arguments_invalid` | An option is missing, has no value or does not exist |

Screens of the Web service link to each other with a plain `<a>`, not `next/link`. A page that stays open while a new
version is placed then loads the next screen whole, and needs files of its own version only for what it shows.
