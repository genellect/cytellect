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

Chosen files are sent as they are ([plan](drafts/open-any-image/plan.md)): the browser judges, groups and refuses no image, and
its file picker hides no file. Only what is surely none by the ending of its name stays on the computer (documents, presentations,
spreadsheets, programs; `lib/workspace/not-images.ts`); texts, tables of values, XML and the like can belong to an image and are
sent. The files of one choice are one import (`lib/workspace/imports.ts`). They go in pieces, four files at once, and after a lost
connection from where each stopped. A file that cannot be sent, because the browser cannot open it or the service cannot store it,
stays behind with its reason, and the others are read. Files of one colour, height or time each go with a plan that says
which of them are [one image](#which-files-are-one-field); it covers the files of one choice, so colours that are chosen one
after the other stay images of their own. Files that an earlier import still lacks go on there when they are chosen again, and
what was chosen with them is an import of its own: new names never change what was read from the names of images that are
there. Only a file that is given to an import from its line in the list can complete one of its images
(`lib/workspace/later-plan.ts`). The service finds the images inside
([imports](generic-regions.md#imports)), and each is shown as soon as it is read. The image on screen stays, a detection goes on
beside it, and any other operation under way ends first. The line beside the input counts the files that are sent (from 200 MB on
also their share), then those that are read (「画像を読み取り中：12 / 40」), with 「中止」: images that came stay, an import that gave
none is forgotten, and a change of how images are read is taken back at the service as well. Files chosen meanwhile are an import
of their own. A new workspace is called like the chosen folder. When another workspace is opened, the sending goes on, and the line
there says so (「別の解析へ取り込み中：3 / 12」).

Each import has one state, which `imports.ts` alone changes, and what the service says of it wins over what the page believed.
Another window shows what this one sends (「ほかの画面で取り込み中：3 / 12」) and offers nothing that would end it: windows of one
browser tell each other by a Web Lock, and another computer is known by what arrives. When two windows change the plan or the
pictures that are used, the second is told by the `version` of the import, looks again, and adds its own change to the other one. A page that is opened again follows
what the service still reads, asks for files that did not arrive whole, and looks for the nuclei of images that came while no page
was open.

An image that comes later changes nothing for those that are there. Stains are saved for the images that they are chosen for;
settings, undo and candidates that wait to be used go only when the stains of their own image change. For a new image the names in
its own file come first, and what was chosen for the images before it is taken only for a colour that has no name.

What gave no image holds nothing up. 「取込 n件」 opens a column beside the image, the experiment or the result and closes it
again (`components/workspace/imports/ImportReport.tsx`). A line belongs to files of one import, so an image of the same name
that comes later does not take it away, and no file is counted twice. It says why files gave no image and what helps, in the
service's words where the service has looked at them, which pictures were set aside, with 「この画像も使う」 (or 「こちらを使う」 for one that
takes the place of others which show the same), and which import stopped halfway, with 「続ける」. Files that are no images, and
images that lack a stain which others of their import have, are named without being counted. 「取り込みから外す」 beside files that
gave no image takes them out of the import, and the service deletes them; nothing is asked before, for the researcher's own files
are not touched. Another copy that is chosen beside a broken file takes its place. When a choice gave no image at
all, the column opens by itself, and in an empty workspace the start says it. 「この一覧を消す」 puts the list away, also for the next
time, and forgets an import that gave no image with its files. What an earlier version could not read is listed there by
name, and 「記録を消す」 forgets it. The researcher is never asked for a reason. A comparison that was saved with such rows still
counts them in its n breakdown, by group and reason.

Images that are added from a group's cell go to that group and run as they come. The tab keeps the cell of the import, so this
also holds when the page is read again meanwhile. An image that the researcher takes out stays out, also while others are still
on their way. In the local build a lost connection is shown by the connection notice, and the sending goes on once the service
answers ([Packaged local browser workspace](#packaged-local-browser-workspace)). A workspace that cannot be read is not shown as
an empty one: the image view says why, with 「もう一度読み込む」.

A colour is called by its stain, else as its file calls it (AF647, Cy3), else by its number. How an image was read stands below
the image, in the service's words (`reading_lines`: 「読み方：Z 14 枚：明るさは合計、輪郭は最大値」).
「変える」 reads all images of the same form in another way: one plane, another time, colours as one or as three. Their outlines
are found again. That the pixels decided which files are one image stands only in the list that 「見る」 or 「変える」 opens. Where the values of a brightness depend on it, the name of the table and of the result says so (`axis_note`:
「核の平均輝度（NPM1、Z 14 枚の合計）」). `GET /v1/region-fields/{id}/preview?plane=outline` gives the plane on which outlines are
detected; no screen shows it yet.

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
When the adding is stopped or breaks off, nothing is sent and the text stays; a file that gave no image holds no request. While anything else holds the sending, it says what it waits for and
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
one field are shown side by side (「核が写っている画像を選ぶ」) where that field is opened; the list says which fields wait for
it, and the others can be looked at and detected meanwhile. The words 核 and 抗体 (nuclei, antibody) in the names of files are colours:
`対照1_核.tif` and `対照1_抗体.tif` are one image, and nothing is asked. One answer counts for the images that agree in their colours, in
what their names say of them and in how they were taken; all of these are shown (small pictures, 「ほか 7 枚も同じ」), and no other image takes
it. Every image keeps the stain names of its own file, DAPI beside Hoechst too. Below the images stand the pixel size with its source and
「変える」, and whether the files record the same acquisition settings. 「この輪郭で 18 視野を比べる」 adopts the outlines
and opens the comparison. An answer that names one nuclear stain says so (「核染色：…（AI の案）」) and records it when it
is applied; an answer that names several offers the choice. From prompt `2026-12-22.1` the AI never asks about any of
this (requirement L01).

An empty workspace opens on adding images ([#284](https://github.com/genellect/cytellect/issues/284) W5): a panel on
the workspace's own light surface (never an empty dark image stage, which reads as an image that failed to load)
offers 画像を選択, フォルダーを選択 and a drop, says that files are chosen in any form as the microscope saved them, and shows two
pictures of one registered public field (BBBC007v1 A9, CC0 1.0; `apps/web/public/samples/NOTICE.json`): its DNA image as the
measured fluorescence image and its actin image as another stain of the same field. A window under 720 px high crops
the pictures to a band (from 841 px wide) and a width up to 840 px sets them one a row, so the two links stay in view
in a short window of a laptop's width. While files are sent and read, their count stands in place of the buttons, with 「中止」.
When none of them gave an image, the reasons stand in place of the pictures.

Once all images of a choice are there, their nuclei are detected as candidates in one run (requirement U03, 2026-12-21), on the
colour that shows them. Which one that is, is decided for each image, by the first of these that says it:

1. a name in its own file (DAPI, Hoechst, DRAQ),
2. what holds for the images before it with the same channels: for a colour of the same wavelength, or one without a name in an
   image that was taken alike (the same form of file and the same size of its pixels). A number alone (`c0`, `c1`) says nothing of
   an image from another microscope,
3. the pixels ([how often they are right](validation.md#which-colour-shows-the-nuclei)). All images of its kind are asked together, and answer
   where at least a quarter of them tells something and five of six of these say the same. Where they do not agree, or a folder says another
   colour than the others (two colours swapped on one day), each folder is asked, then each image,
4. the researcher, who picks the image that shows nuclei, for the images that are still open. The other images do not wait for it.

Images that come later get their stains in the same way, and nothing of the images before them changes. A name in a file is never
replaced: `dapi` and `DAPI` are compared as one ([one rule](methods.md)). DAPI in one image and Hoechst in another are one colour, the nuclei; the figure's legend then names both. One run covers
the new images together with the candidates that were not used yet. The image shows their outlines and the per-nucleus table as each field finishes, and
adopting them stays the researcher's action. The detection runs behind the researcher's work: measuring, asking the AI, adopting
and applying stay available and start once it ends (measuring then adopts what it found). Saving another nuclear stain or stain
names in 染色対応 or 設定 detects the fields without a result again, in one run: where only the stains changed, the same outlines
are measured again. No table takes the image's place while a field has no result.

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
on (read every 0.5 s, only the steps that changed since the last read), each finished field shows its count, and the
candidate outlines and values of the fields on screen at once (A2, [what the screen reads](#what-the-screen-reads)); a
field's result is one request (`region-result`, A4), and neither the end of the run nor the adoption reads it again. The run continues in the API, so a lost connection while following it is retried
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
measurements (per-nucleus nucleolar summaries cannot be an axis). Regions whose brightness was cut off at the
highest value that the image or the detector can hold do not hold a comparison back: their number and share are said by
group beside the choice (「明るさが上限に達した核：DMSO 3 個（1%）、ActD 0 個」), and 「不明」 where the file does not say
where that value lies (with the number, where it is so for a part of the group: 「3 個（1%）と不明 150 個（50%）」). With a GFP nucleus filter the analysed nuclei are known only to the API, and the line is left out.
The chosen stain belongs to the analysis and not to the open image: chosen on an image or in 統計, it stays when another image is opened, and an
image without it shows another stain and changes no choice. The stain choice of 統計 and グラフ lists the colours of all images together, as the service tells them apart (`GET /v1/workspaces/{id}/colours`,
[one rule](methods.md)), and calls each as most of the images do. Images that have another stain there, or none, are left out of that figure and
counted in one line (「1 枚は NPM1 なので、この図に入らない」, 「4 枚は、どの色がこの染色か分からないので、この図に入らない」).
The public demo shows the distribution of a stain whose comparison it has not recorded.
Numeric CSV import handles already measured assays; no instrument-specific processing.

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
another experiment. Each change is saved at once, one after the other (`use-actions.ts`), and can be taken back: every press of
`1 つ戻す` (or Ctrl+Z) takes back the last thing that the researcher did, an outline, a group or a name as well as the measure of the
figure or the way an image is read.

**Correcting outlines** (`outline-queue.ts`). A nucleus that is deleted, drawn, cut or joined is seen like that at once, in the open image and in
the small one, and the next can be done right away. The first correction is saved immediately; those that come while it is measured go together into
the next request (`then` of `region-edits`), as one revision. The numbers of new regions are told in advance by the rule of the service
(`outline-steps.ts`), so that what was just drawn can be cut or deleted before it is saved. The figure and its P values follow each revision and
say 「更新中」 as long as they do not know everything that is seen; 「図を保存」 waits for that. 「1 つ戻す」 takes back one correction at a time, saved or
not: the last saved revision before it is used again, with the corrections that came after that revision. If a request is refused, it is
divided until the correction that cannot be saved stands alone: this one goes back, with one sentence that says why, and the others are kept.
Without a connection the corrections wait, and a line says how many. Until they are saved, `sessionStorage` holds them (the number of the
image, numbers of regions, corners of drawings), so that a page that is loaded again goes on with them. Everything else that is done with the
results waits for the corrections before it.

**The points of the open image** stay where they are in the saved figure and have a dark edge, in the colour of their run; all others are paler,
and means and lines lie above (`opened` in `figure.ts`). This is only on the screen: the saved figure is drawn by the statistics job, which knows nothing of it.

**Closing the tab loses no correction.** The service uses a correction by itself once it is measured (`adopt_over` of `region-edits`), so nobody has
to wait for it; the last wish for an image counts, and a result that another window has chosen is never replaced. What still waits when the tab is
hidden or closed goes out at once, one request for each image (`leave`, `keepalive`). Each request carries the number of the revision that it makes
(`revision_id`): sent twice, it is one correction. The browser asks before it closes the page only while something cannot be saved: without a
connection, while the service refuses again and again, or when more waits than the 64 KB that browsers let outlive a page. A tab that ends without
a word (the browser crashes, the computer loses its power) loses what was not on its way yet.

**Open in two windows.** What was saved elsewhere is read before every action, when a save finds it, and when the researcher comes back to
the window (`rereads`, `use-workspace-runtime.ts`). The change made here is put on top of it (`keeper.ts`, `merge.ts`): the place of every
image, every name and each choice stands by itself. A line says 「別の画面で変わったので、読み直した」, and what became of a change that both
had made or whose image is gone. Outlines that were corrected elsewhere are not replaced; the correction made here is asked for again. A step
back takes back that step alone, whatever came since.

| What is on the screen | Where it comes from |
|---|---|
| Groups, a further difference, runs or animals, the control | `readExperiment` ([Groups, runs and the control](#groups-runs-and-the-control)), of all names together; in a file with several pictures the picture's own name counts like a file in a folder (`image-names.ts`) |
| The images that are chosen, and what can be done with them | In the place of the stains, so that no image moves when the first one is ticked. The pictures are one stop for the Tab key; the arrow keys go from one to the next (`next-picture.ts`), Space chooses, Enter opens |
| Images that are added later | The names of all images are read together again (`later-images.ts`): a run that only the second folder makes known is filled in for the first one. What the researcher has given stays (`merge.ts`) |
| One button such as 「0512、0519、0602 を、3 回の実験にする」 | The one thing that marks which can mean several things most probably mean, also when other images have a run already (`divisions.ts`). It is never done by itself |
| 「実験回を変える」 | First what the folders, the names and the days in the files say about the chosen images, then the runs that there are, and last 「1 枚が 1 匹・1 人」 (`divisions.ts`) |
| What an image is called, and where it stands | As its file is called. Images of one name have the nearest folder in front that tells them apart (「0512/DMSO_1」), everywhere: at the picture, in the open image, in the figure, among the images left out. They stand folder by folder, and by name as people count (`called.ts`) |
| The word below the name of a run | Where the name was read: 「フォルダー名」, 「ファイル名」, 「撮った日」, 「表」. A run that was called otherwise than the folder of its images says which one it is (「フォルダー：0519」): runs are paired in the comparison, and two that were mixed up are seen here |
| The button beside a line of the figure | It does what it says with the images that the line speaks of, and with no others (`Line.images`, `words.ts`). Images chosen like this are brought into view with what can be done with them |
| 「Excel の表を貼って分ける」, and the row that says what a table was understood to say | [Pasting a table](#pasting-a-table) |
| The picture of the plate, 「ウェルで選ぶ」 | Where the names of images hold wells and some of them have no group (`wells.ts`, `Plate.tsx`). It selects images and does nothing else: the groups are given with what stands above the images for every selection. Sweeping over wells, a click on a letter or a number, and the corner for the whole plate; with Ctrl or Shift beside what is chosen already. The plate is one stop for the Tab key: arrow keys, Home and End move, Space chooses, Shift with an arrow key goes on. A filled ring is a well whose images have a group. Plates of 6 to 1536 wells; several plates lie on top of each other until one of them is picked |
| Which files are one image | `planOf` ([Which files are one field](#which-files-are-one-field)) |
| Small pictures with their outlines | Reduced pictures, loaded when they come into view, four at a time (`pictures.ts`); the outlines are read for these images alone (`use-in-view.ts`), of the others the list knows the number of nuclei; every stain on [one scale of brightness](display.md#shared-display-range-120-all-images-side-by-side-2026-12-25) in all images |
| The order of the groups, and 「対照」 | As their names tell it: the control first, doses, times and degrees by their amount (`group-order.ts`). A group that is named or renamed by hand stands where its name belongs as well, unless the researcher put the groups in an order of their own (`settle.ts`). Where there is little room, the doses of a drug stand below its name, which is written once (`families.ts`) |
| The figure, its numbers and the lines beside it | `POST …/live-comparison`, which saves nothing. The API decides what is compared with what; `words.ts` holds the sentences. At most two lines are shown, the others behind 「ほか n 件」; a reason that the page does not know yet gets a neutral line, never its code. A group whose images hold different types of numbers has no mean (`mean` is null): its points are drawn, there is no line, and a sentence says why. With more than two groups the p value over all of them names the groups that it compares, unless these are all that are shown. Every wanted difference stands below with its size, also where a group has too few runs: the reason stands with them once (「DMSO は 2 回なので p 値なし」). The question always names the images that the researcher left out (`left_out`), so that the legend can say it. 「図の説明（論文用、英語）」 opens the sentences that the saved legend has about the test, the settings and what was left out or corrected. The measure of the figure is asked for first, those of the small figures with a second question (`use-live.ts`) |
| 「比べる組を選ぶ」, from three groups on | Two groups pressed one after the other in the figure are compared, and pressed once more no longer (`pairs.ts`). It begins with the pairs that the figure shows; 「対照との比較に戻す」 takes the choice away. The pairs are saved with the experiment (`contrasts`). The API corrects the p values for as many pairs as there are |
| 「あと 1 回で p 値が出る」 and 「いま出す」 | Two runs give no p value by themselves; asked for, it is given, and stays with the experiment (`p_from`) |
| 「背景を引いた値」, 「記録のままの値」 beside the title | How the API compared the brightness of all images alike |
| The measure to begin with | The brightness of the first stain; for a stain that one counts in the nucleus (Ki67, EdU, c-Fos …) the share of positive nuclei (`measures.ts`, `isCounted`). The others are chosen at the title of the figure, or among the small figures below it. **The title says where a stain is measured** (「核の中の Alexa 488 の明るさ」, 「Alexa 488 陽性の核の割合」): inside the nuclei, wherever the stain itself is (`Place`) |
| 「陽性の境目」 | The limit of the [positive nuclei](methods.md#positive-nuclei-100-2026-12-25) of every run over the histogram of its nuclei, all from the API. One slider moves all limits together (`PositiveLimit.tsx`). While it moves, the figure and the outlines follow, one question after the other (`useFollowing`); let go, its place is saved with the experiment (`shifts`) and can be taken back. On the images a positive nucleus is outlined in yellow and filled, the others are thin and pale. Around nuclei that are small on a picture every line is thinner, so that the image can be seen (`lineOf`) |
| A hollow point, 「外すと +8%」 and 「外す」 | A run whose groups were taken with other settings: the API names it and says what the difference would be without it. Nothing is left out by itself |
| 「図を保存」 | The comparison is calculated as every kept one is (cohort, review, common statistics) and its files are downloaded, with the values that the screen shows |

**While nuclei are still detected**, the analysis can be opened again or left: the images and what is measured so far are there at
once, and the detection goes on beside them (`followBeside`, `use-workspace-runtime.ts`).

**While one waits**, the line above the images says what is being done: 「1 枚目の核を探している」, then 「核を探している：3 / 12 枚」. After another
stain was chosen for the nuclei, the figure that is there stays with its own title until the first points of the new nuclei are there, and
a line says so; title and points change in the same moment (`HeldFigure.tsx`, `of` in `use-live.ts`).

**「解析の一覧」** holds all analyses, the open one included. Its pencil gives an analysis another name (`PATCH /v1/workspaces/{id}`, taken
back like every other step), and its bin deletes it. Because the original images go with it, the row says so and asks once.

**An import that stopped** goes on when the same files are chosen again, with the large buttons as well, and whether they are chosen alone
or with their folder (`asKnown`, `imports.ts`). One whose files had all arrived is read without a question. Other files chosen before
there is an image begin anew. Beside images, 「残りは読まない」 ends it.

**On a phone, and with the keyboard.** Below 1101 px the figure stands under the images, and an image that is opened comes into
view. Where nothing hovers there are no ticks on the pictures: a tap opens an image, and chooses it after 「画像を選ぶ」. The edge
of the images fades where more groups are hidden (`use-more.ts`). Every control is at least 44 px, but for the nuclei in an image.
When something that had the focus goes, the focus returns to the images.
In an open image the nuclei are one stop for the Tab key: an arrow key goes to the nearest nucleus in its direction and chooses it
(`next-region.ts`, `oneStop` of `ReviewImageCanvas`), Delete deletes it and goes on to the one beside it, and Escape leaves the image.

An image whose nuclei could not be found keeps its place, with the reason and a way to try again. It is not in the figure,
and one line says so; so does one for images that were detected with other settings than most, with a button that detects them
again. What the researcher takes out is told below the
figure, beside n (「外した画像 4 枚（0519）」), with a button to these images; they are listed below the others, run by run, and an image or a whole
run comes back with one click. Several images leave or come back in one step (`excludeFields`): no figure of a part of them is shown. A kept figure names the
design that it was shown with, so another window cannot change it on the way. A fault in one of the two panels stays in it
(`Guard.tsx`): the other can still be used, and the panel shows the next answer.

### Pasting a table

For images whose names do not say what they are. The researcher copies cells in Excel and presses Ctrl+V anywhere on the
screen but in a field, or uses the button beside the images without a group. The images are divided at once. One row says
what was understood (「表から分けた：27 枚すべて。群 3、実験回 3」), 「1 つ戻す」 takes it back, and the row goes with the next
change. A table that comes while images are still read divides them when all are here and what their names say is saved.

| Step | What is done |
|---|---|
| Cells (`cells.ts`) | Tabs as every program for tables copies them, or the commas or semicolons of a CSV file, with cells in quotes. Which cells were merged is read from the page that Excel puts beside the text; without it, empty cells get the text above them only where every text stands above empty cells of its own |
| The form (`table.ts`, `table-plate.ts`) | A list, with or without a header, titles above it or not; a list on its side; a column for every group; a plate with its letters and numbers, also several of them for the drug and the dose, turned, or without letters and numbers where it has the size of the plate |
| Which row is which image (`table-key.ts`) | What is certain goes first: the whole name of the file, then a part of it or a well in any spelling, then a number that stands at one place in all names, or a day. A less certain way counts only where it finds half as many images again, and a number alone has to find 60%. Up to four columns together. Where two numbers of the names fit as well, nothing is divided: two buttons show what each would mean for one image |
| What a column is (`table-words.ts`) | The words above it, in English and Japanese, and the form of its cells. Units go from the header to the names of the groups (`Dose (nM)`, 10 is 「10 nM」) |
| Groups and a further difference | Columns that go together are one difference (a drug and its dose), those that are crossed are two. A treatment comes before a genotype, a time last |
| What n counts | Animals and people before runs. The same number in two groups is another animal where the numbers begin anew, and the same one for two days, two tissues, or the cells of a donor. No run is made of a replicate on one plate, of the day on which the pictures were taken, or of a day on which only one group was done |

**What the table says and is not used is told, never dropped**: 「群の中で違う」 for a column that differs among the images of one
group (another stain, a place in the body, a word that is not known here), 「1 枚の中で違う」 for one that says several things of
single images, 「表にない画像」 and 「行が食い違う画像」 with a click that chooses them. 「列の使い方」 shows what every column was
taken for, and changes it in one step.

What a table says goes before what the names had said; images that it does not name stay where they are. Its groups are put in
order like all others (`by-table.ts`, `settle.ts`), and are kept with `read_from.place` `"table"`. Two things it does not do:
images that are added later are not placed by the earlier table, and a difference that only the names tell is offered under
「列の使い方」 where it is crossed with the groups, and not told otherwise.

**How well it reads** was tried on tables that laboratories have published beside their images (names and tables only). The studies to
look at once were drawn before anything was read, and their right answers were written down and committed before the reader saw them
([table-studies.json](../fixtures/public/flow/table-studies.json), with the studies that were opened and not used, and why).

| Studies | Right | Partly, and the screen says what is missing | Wrong, and to be seen | **Wrong without a word** |
|---|---|---|---|---|
| 43 that it was made with | 28 | 15 | 0 | 0 |
| First look: 100 opened, 34 usable | 12 | 12 | 3 | **7** |
| Second look, after the repair: 51 opened, 35 usable | 19 | 12 | 0 | **4** |

The causes of the errors were repaired after each look, and none of the 112 tables is read with a silent error now. That says nothing
about a table that nobody has seen: at the last honest measurement it was about one in nine. The commonest reason for 「partly」 is a stain,
a tissue or an antibody that differs within the groups, which is told and not used; then n that the table does not say. One table is still
read wrongly to everybody's eyes: S-BIAD1207 writes the numbers of samples where the name of the group belongs. `tables.test.ts` keeps 21
of these tables, cut down to a few images of each group, so that a change of the words or rules does not alter them unnoticed.

**Checked** by `tests/flow.spec.ts` and `tests/flow-table.spec.ts` against an imitated service, by the unit tests beside the code, and on public images with
`scripts/flow_yardsticks.py run --view flow` ([yardsticks](flow-yardsticks.md)).

### What the screen reads


An experiment can hold a thousand images (requirement I07), so the screen reads the images, outlines and values that are
on it, and for all others their counts (2026-12-25, F6 of the [cloud migration plan](drafts/cloud-migration/units-images.md#f6-枚数色の数容量の上限を見直す)).
Nothing about it shows, except that an image can appear a moment after its card.

| What | Read |
|---|---|
| The fields, their design and their stains | Whole, when the workspace opens and after a change |
| Each field's adopted results | Their counts, stains and conditions (`GET /v1/workspaces/{id}/adopted-results`), without outlines or values |
| The image, outlines and values of a field | When it is on the screen (one field, or the two side by side), and again when it comes back after 120 others |
| The image of a card in a list | A small one (`size=small`) of the nuclei, or, while they are not known, of the first stain that shows anything, when the card scrolls into view, four at a time |
| A run | The steps that changed since the last read (`?since=`), a finished one with its counts (`&results=true`) |
| A comparison | Its estimates, tests, counts and conditions (`GET /v1/jobs/{id}/result?observations=false`). The value of every nucleus is read when 図の元データ is opened, 1,000 rows at a time (`GET /v1/jobs/{id}/observations`) |
| A figure of more than 10,000 marks | The saved SVG, whose small marks the screen shows as a picture (`figure-marks.ts`): as elements, the nuclei of a thousand fields are more than a browser holds. A click still opens the nucleus under it, and the files saved are the vector figures |

The public demo replays recorded answers and keeps the requests it was recorded with (`recorded()` in `api-adapter.ts`).

### Which files are one field

A field may lie in several files: one for each colour, plane or time. `planOf` (`import-plan.ts`) reads from the names of the
chosen files which of them belong together, and the plan goes to the server with them ([plan](drafts/open-any-image/plan.md),
section 2.1). It decides nothing about whether a file is used: every file that may hold an image is sent and opened, one that the
plan does not name is read by itself, and the server takes a planned field apart when its files hold more than one colour or have
another size. A single file is in the plan when its name says a colour (`A01_DAPI`), for that colour and its stain.

Names written alike are laid over each other (`name-parts.ts`). The part that changes while the rest stays the same is the
colour when it reads as one (`name-reading.ts`): a dye, a filter, a fluorescent protein or a kind of light, a number after a
channel's marker (`ch01`, `c1`, `w2`), or a word that stands in a dye's place (`A01_DAPI`, `A01_EdU`). Numbers after `z`, `t`,
`plane`, `time` or `ZStep` are heights and times (`name-axes.ts`). Conditions, wells and positions never join files, nor does a
number alone (`WT_1`, `WT_2`). Letters and digits of full width are read like the ordinary ones, and shown as they are written.

A field in two parts is seen at once. Two samples in one field are seen by nobody. So the files stay apart wherever these rules
do not decide. Some names can be read in two ways, as the colours of one place or as several places. They are joined, and the
field says `sure: false`: whether it is one place is left to the pixels. Such are a letter and a number (`WT_c1`, `WT_c2`), colours that samples are
called after as well with no dye among them (`GFP_1`, `RFP_1`), a word that nobody knows beside a dye (`KRAS`), folders or titles
called `Channel 1` that may be chambers of a slide, numbers that go with the colour (`1_DAPI`, `2_GFP`), and an identifier that no
other file has.

- **A name says its colour once.** A sample may be called like a stain: GFP cells, an NCL knock-out, control 1 as `C1`. Where
  two parts of a name could each be the colour, the files stay apart, whatever the parts are written with, unless one of
  them is plainly the channel (`ch00`, `A01_s1_w1`): it is the colour, and the other stays in the name of the field. A dye
  says more than what samples are called after too, which is a protein, a structure, a plain colour (red cells), a letter with a
  number; and where some files have a dye or `brightfield`, any other text in its place may be a colour (`S6` beside `DAPI`),
  when it is one in the whole selection and not in one pair: it stands beside a known colour in every field that has it, and is
  set apart in the name like the dye. What is the sample in one name is so in all of them: beside `GFP_DAPI`, `GFP_H3K4me1` is
  no image of GFP. Two stains of the title (`DAPI-GFP_A01_GFP`) name no image.
- **Row C of a plate is no row of channels.** `C01-DAPI` to `C12-DAPI` are twelve fields, and with `C01-GFP` to `C12-GFP` still
  twelve, of two colours each. Only Fiji puts a channel in front of a name (`C1-exp1`): without a zero, before the name of an
  image, which is not that of one stain.
- **A folder may be the sample too.** It is a colour when it changes with the colour that its files say
  (`20585-Hoechst/A01_s1_w1`), or when they say none. One that holds several colours or a merged picture is none
  (`Actin/1_GFP` beside `Actin/1_merge`), unless it is called after a dye. One dye in the title of a folder is what its images
  show: `DAPI_HeLa/GFP_1` and `DAPI_HeLa/RFP_1` are two samples.
- **A sign on a stain names the cells that have it or not** (`RFP+`, `CD4-`, `GFPneg`), a dose or a time beside it what was done to
  them (`PI_100nM`): no channel is called so. Signs at the ends of a word belong to it, in the name of a field too (`Dox-`,
  `-_-_1`).
- **A letter and a number (`C1`, `w1`) may be a control, a well or a week.** They are channels only when the others of the
  selection make it plain: counted from the first, at the end of the name or as Fiji writes them in front of it, with the same
  partners in every field; `w1` only behind a well or a site (`A01_w1`). Five or more of them, or numbers of two digits, are a
  row of wells, clones or slices, unless they are counted from 0, as only programs do (`c0` to `c5`). `C01` in front of the counts
  of its fields, planes or times is a well (`C01_f02_z0`).
- **A number belongs to the word it counts** (`slide 1 GFP`, `exp 5`, `Ex1`), and a folder is a colour only with its whole name
  (`GFP`, `1_DAPI`). `HeLa GFP`, `WT_DAPI`, `DAPI 2` and `GFP+` are samples, and `300nm`, `350nm`, `400nm` are sizes.
- **A height or a time is read from its form** (`z001`, `T0001_XY01`, `t01z01`, `Z[00001]`), or where the other names leave no
  doubt: `z0` to `z4`, `time_1` to `time_3`, `t1` behind the count of a site. `T1` and `HE_T01` may be tumours: a capital `T` with
  up to three digits is a time only behind a position or a height (`XY01_T01`). `t0` and `t24` may be dishes fixed at different
  hours, `Z1` to `Z3` zones of a tissue, `T0003` a tomogram. An amount (`24h`, `z5um`) counts nothing. A picture without a height
  is no plane of those that have one: a projection may lie beside its planes.
- **A picture lays the others over each other** when its name says so in the place of the colour (`merge`, `Overlay`, `RGB`), or
  lists the colours that are there (`c1-3`, `DAPI-GFP`), beside two or more of them. The server sets it aside. Channel 4 of a
  Keyence microscope is a channel like the others.
- **Two files that say the same colour, height and time** are not joined, nor is anything with either of them: which one is
  right stays open.

A few programs write what no comparison can tell; their forms are written out in `import-plan.ts` (Harmony, Columbus, CellVoyager,
Micro-Manager 1.4). A colour is given as the name writes it, and as a stain only when that text names one: a filter (Cy5) says
nothing about what was stained, and a picture in transmitted light is called so, not after the filter that was in the way
(`TL-Brightfield - dsRed`). The order in which files were chosen changes nothing.

## Data boundary

Research pixels go directly from browser to API. No Next.js server action, image
optimization, analytics, service worker, persistent Query cache, or localStorage is used
(the public demo stores only its guide dismissal and never handles research data; the
measured public pages store only the choice to leave a browser out of the count).
The flow view keeps corrections of outlines in the tab's sessionStorage for the seconds until they are saved ([the flow view](#the-flow-view-2026-12-25)).
Blob URLs are revoked when preview/result components change or unmount. Logout clears
in-memory queries. All API fetches use `credentials: include` and `cache: no-store`;
mutation requests add `X-Cytellect-Request: 1`. The server validates Origin.
Save outputs before the workspace expires, where it does: 24 hours after the last explicit action, unless
[manual retention](security.md#explicit-manual-workspace-retention) is chosen. That section also covers the web service.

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
  to a design without a comparison), an analysis the measure
  or design cannot have is changed with its reason in one line under 解析 (SR-04), and a comparison
  opens 視野ごとの分布 (the fields behind it, group → run → field) as a check inside the result
  (owner decisions 15 and 19, 2026-11-21); a measure is named the same way on the side panel, the saved
  comparisons and the result (「核小体の平均輝度（NPM1）」, by the recorded stain); the settings panel starts
  closed and opens with 設定. In production a drop of files or folders adds images as the 画像 and
  フォルダー buttons do.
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
- Production only, a result belongs to the images it was calculated from. Once an image is added or left out, a group, run or
  pair changes, or an outline or a measurement does, the earlier result stays in view, marked
  「変更する前の結果です」 (「変更する前の図です」 in グラフ), and that of the present images is calculated and
  takes its place as soon as every image is measured. Nothing is asked, and no earlier result is deleted: it stays under
  保存した図 and 保存した比較 and is drawn, copied and saved from its own record, with its own images and groups. The same
  holds when an analysis is opened again. A tab that the researcher comes back to reads the workspace again when another tab
  changed it.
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
rows and fields again, and an import that broke off goes on from what the service
has of each file. A new workspace with nothing saved yet has nothing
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

`build:cloud` exports the screens of the Web service only: the analyses at `/`, the analysis screen at `/workspace/`, and the
sign-in and the account ([below](#entry-screens-of-the-web-service)). The landing page, the demo, the planner, the download
page, the privacy policy and `/legacy` are not in it. The screens call `/v1`
on the address that serves them and none of the PC edition's own routes (`/v1/local/*`); they show no PC account,
update or connection notice, no demo and no download of the PC edition. A ZIP that a job has made is saved from the
object storage: the screen asks for its address (`/v1/jobs/{jid}/files/{name}/link`) and opens it, and where a file cannot
be saved it says why (the 14 days of an export are over, the storage does not answer now). A run is read once a second (the other builds: every half
second), `cytellect` at the top left opens `/`, and `robots.txt` refuses every crawler.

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

### Entry screens of the Web service

`components/workspace/entry/` holds what someone sees before an analysis is open:

| Screen | Address | Shows |
|---|---|---|
| Sign-in | `/login/?next=<path>` | One button for Google, the contact form for someone new, and the emission of four dyes ([sources](oss.md#website-components-and-media)) |
| No laboratory | the same, with `#unknown=<address>` | That the account is not registered. Nobody is created and nobody is told |
| Start | `/` while there is no analysis, and `/workspace/` | The whole page takes a folder or images and hands them to the analysis screen |
| Analyses | `/` | A card for each, the newest first, with its figure or, before there is one, its first image. A figure more than twice as wide as high takes two columns. A card that could not be read stays blank and is read again |
| Account | `/account/?next=<path>` | Address, laboratory, role, what goes to the AI, sign-out |

The screens know one thing about how people sign in: `signInAddress(next)` in `lib/web-account.ts`, the address that the button
opens. The service returns to `next`, if that is `/workspace/` or `/account/` with its query or `/login/?done`, and otherwise to `/`. Whoever does
not get in returns to `/login/` with the reason behind a `#`, which reaches no server and no log and which the screen takes out
of the address at once. The entry and the relay do the rest ([Web sign-in](proposal-deployment.md#web-sign-in)).

A browser has one session for all its tabs, and laboratories share computers. `lib/web-session.ts` keeps a tab to the person it
was opened for:

- A sign-in or sign-out in one tab reaches the others, and a tab that comes into view asks who is signed in. When it is somebody
  else, what the tab shows is dropped before the new person's screen opens. After 「戻る」, too, a page comes back empty first.
- Each request names the tab's person and laboratory in `X-Cytellect-Account`. The entry answers 409 `account_changed` when the
  session is another one's, and asks the API nothing.
- What the browser kept of the work, such as the names of chosen images, is deleted at a sign-out and before somebody else's
  screen opens. Whether previews go to the AI is each person's own choice and stays.

When a session ends during the work, the screen stays as it is, with chosen images and unsaved outlines, below one line with the
button 「ログイン」. The sign-in opens in a tab of its own and ends at `/login/?done`, which closes the tab, or says so where the
browser does not allow it. Once the same person is in again, the line goes and the work continues.

While images wait to be taken, the screen says how many it has (「受け取り」). An analysis whose run is still under way is open as
soon as that is known: images are chosen and the run is stopped meanwhile. This holds for the other builds too. What did not come
while the session was over is read after the sign-in.

Images may be dropped on every screen but the sign-in and the account, also while it still waits for an answer or for the
analysis screen: `entry/dropped.ts` keeps them until the analysis screen takes them. Dropped on the analyses, they begin a new
one. When the analysis screen cannot be fetched, they stay, and 「再接続」 fetches it again.

To work on these screens with everything behind them:

```sh
pnpm --filter @cytellect/web build:cloud
uv run python scripts/cloud_stack.py      # http://localhost:8970; a page on 8972 stands in for Google
pnpm --filter @cytellect/web test:cloud   # apps/web/cloud-tests; starts the stack itself when none runs
```

`cloud_stack.py` joins the screens, the entry, the relay and the API, with two invented laboratories. It needs no account and no
network, and begins with empty data each time. Open it in Chromium at `localhost`, where the browser takes the session's `Secure`
cookie without HTTPS.
