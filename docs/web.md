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
channels and metadata when uploading TIFFs. Confirm a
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
connection from where each stopped: on a PC to the API, in the Web service straight to its storage, at addresses that the API gives
(`lib/workspace/file-ways.ts`). A file that cannot be sent, because the browser cannot open it or the service cannot store it,
stays behind with its reason, and the others are read. Files of one colour, height or time each go with a plan that says
which of them are [one image](#which-files-are-one-field); it covers the files of one choice, so colours that are chosen one
after the other stay images of their own. Files that an earlier import still lacks go on there when they are chosen again, and
what was chosen with them is an import of its own: new names never change what was read from the names of images that are
there. That is so only where every chosen file that has the folder name and the file name of one of the import is the same: one that
has arrived holds the same (`lib/workspace/file-content.ts`), and one that is missing was changed at the same time. A file
chosen without its folder is the one of its name, size and time, where there is only one. Else the
whole choice is an import of its own, as the next day's experiment often has the same names. Only a file that is given to an import
from its line in the list can complete one of its images
(`lib/workspace/later-plan.ts`). The service finds the images inside
([imports](generic-regions.md#imports)), and each is shown as soon as it is read. The image on screen stays, a detection goes on
beside it, and any other operation under way ends first. The line beside the input counts the files that are sent (from 200 MB on
also their share), then those that are read (「画像を読み取り中：12 / 40」), with 「中止」: images that came stay, an import that gave
none is forgotten, and a change of how images are read is taken back at the service as well. Files chosen meanwhile are an import
of their own. A new workspace is called like the chosen folder. When another workspace is opened, the sending goes on, and the line
there says so (「別の解析へ取り込み中：3 / 12」).

Each import has one state, which `imports.ts` alone changes, and what the service says of it wins over what the page believed.
Another window shows what this one sends (「ほかの画面で取り込み中：3 / 12」) and offers nothing that would end it: windows of one
browser tell each other by a Web Lock, and another computer is known by what arrives. What a page sent before it was loaded again can arrive after that, and is not taken for
that of another one (`import-claims.ts`). When two windows change the plan or the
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
sends nothing later. Every image can be left out of the analysis (「この視野を除外」), also while it asks which stain shows the nuclei; that is saved at once, also while nuclei are detected. In
統計 and グラフ the images of which no region is measured are named, and one press leaves them out (「測定がないため、利用者が除外」), so that they do not
hold up the others; an image whose outlines are being looked for, or wait for it, is not among them, nor is one that only lacks the region on screen, because an exclusion holds for all regions, and
one whose saved result cannot be read is read again. 「除外 5」 opens the names of all that are left out, by their reasons, with the press that
takes them back. Up to 850 px of width the result comes first in 統計 and グラフ, on the screen and for the keyboard, below those names, and
the settings follow it in full; the settings button at the top (「設定パネル」) goes to them there. A press that finds no image left to leave out, as when
they were measured meanwhile, says so. A message does not wait for the nuclear detection after registration
([#347](https://github.com/genellect/cytellect/issues/347)): it reads the instruction, the saved conditions, the adopted
results and the registered images, never the candidates being detected. Until the answer arrives, adopting, changing
stains and applying wait as before, because an answer made for other adopted results could not be applied. An action
chosen while the detection runs follows it, and the header says so (「核の検出が終わりしだい実行します · 8/18 視野」);
実行を中止 then ends the detection and the analysis that waits. The experiment design does not wait for it either: one or two
screens, groups, runs and the places of added images are saved beside the detection, which does not read them and whose
outlines stay usable. Stains can be named meanwhile too; saving them ends the detection early, and it starts again under them. The text leaves the input once the conversation holds the message (a request that never reached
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
known as a nuclear stain (DAPI, Hoechst, DRAQ), the runs and groups that the names tell (「群と実験回：フォルダー名 変える」, or ファイル名, opens
実験; marks that can mean several things and tell images of one group and run apart are named there: 「名前にあり、群に使っていない印：P1、P2」) and a control named as one; 「対照にする」 on the other image changes it. The image is always shown at once. An only colour
is the one whose nuclei are looked for. Among several without a known stain name the pixels say it, and where they are in doubt
the colour most like nuclei is taken; 「核の色」 above the image names the one in use and changes it in one step. As long as no name says which colour that is and its outlines are not used, the merge shows all colours (four at
most), and the red, green and blue of a picture are drawn in their own. Only where nothing
gives a guess, such as `WT_c1.tif` and `KO_c2.tif` as images of their own, the colours stand in a row above the image (「核が写っている
画像を選ぶ」), once a detection or 「測定」 needs the answer; the list says which fields wait for it. Images that are measured
already are never given a guess. A guess is saved as one (`decided` of a group of channel assignments: `name` by the names in the file, `image`
by the pixels and the other images; absent, a person chose) and is no evidence for the next image: it is made anew with every image that
comes, for all images with the same colours together, so that the order and the number of additions do not matter. What a person has chosen,
adopted or measured stays, also when its result cannot be read at the moment, and nothing is saved until the saved roles were read. So does the role that an image took from one before it for which a person chose it or whose file says it:
leaving that one out, or changing it alone, changes no other. Taking back an answer of the assistant puts back the roles that applying it
recorded, unless somebody changed them since or adopted results that rest on them: adopted results never leave the screen for it. A person
who set a wrong name right goes before that name for the later images whose files say the same. A guess, and a stain that came with it, says
nothing to the reading of the next files and to the assistant; whoever applies an answer that names the same colour has chosen it. The colour
beside the image is the saved one until another one is saved, for the outlines, 測定 and 採用 belong to it. A guess is shown as one
(「Green（推測）」) until a person picks a colour, also the same one. The choice holds for all images like this one and says for how many (「ほか 2 枚も
変わる」). All of them are detected again as candidates (「核 164（候補）」), those too whose nuclei were in use, also while another region is worked on.
Nothing is measured or adopted by itself: what is in use stays saved with the corrections by hand and comes back with its colour, also after the
page was opened again, until the nuclei of another colour are taken into use: 測定 (全視野) or 「この輪郭を使う」 does that. A result records it as well:
`nuclear_role_source` is `recorded_stain` while the colour is called DAPI, Hoechst or DRAQ, else `user_selected_role`; `nuclear_roles` beside the
recipe names the images for which no person chose (`name` or `image`), and the Methods text says `automatic_role` for a guess. The recipe
itself, the record of the reading and the saved roles have no value that an earlier version does not know: it opens the workspace and its
results, and during a deployment the analysis computers of the version before go on. It changes no outline: outlines
corrected by hand stay when a person confirms the guess. The words 核 and 抗体 (nuclei, antibody) in the names of files are colours:
`対照1_核.tif` and `対照1_抗体.tif` are one image, and nothing is asked. One answer counts for the images that agree in their colours, in
what their names say of them and in how they were taken (「ほか 7 枚も同じ」), and no other image takes it. Every image keeps the stain names of its own file, DAPI beside Hoechst too. Below the images stand the pixel size with its source and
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

Without an analysis, the home of the Web service has one more line, 「見本の画像で試す」 (`entry/NewAnalysis.tsx`, `lib/sample-images.ts`). It
lists three sets of public images. Choosing one fetches its ZIP from `/samples/try`, checks its SHA-256, and hands the files over as
a chosen folder, so the same import, reading of names and detection follow. Nothing is fetched before. `scripts/sample_images.py` makes the ZIPs;
after that the hashes in `lib/sample-images.ts` have to follow. Cloudflare serves no file above 25 MiB. The credit beside the images goes by the
folder that the files came in, and so do the words of 「統計」 and the button that fetches the ZIP again when an import was cut off. The local release leaves the ZIPs out (`scripts/build_local_bundle.py`).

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
and applying stay available and start once it ends (measuring then adopts what it found). 「新しいワークスペース」 waits for
nothing: it shows a new, empty analysis at once, whatever is under way (in the Web service it leads to the list), and what is chosen next is
for that one. Each open analysis has a screen of its own (`LocalWorkspaces.tsx`, `CloudWorkspace.tsx`), so nothing of one can come into
another. The one that was left goes on behind until its work is done: files are sent, saves are made, a measurement is used as if the
researcher had stayed, an action that waits for the detection begins after it. An answer of the assistant waits there to be applied;
nothing is applied or started without the researcher. The page holds an answer that can be applied until somebody has seen it, and
calculates no statistics for an analysis that is not on the screen. In the local edition 「戻る」 and 「進む」 of the browser lead from one analysis to the
other. The page holds the analysis on the screen, the one that was left last, with its image, its zoom and its open settings, and every one
that still works, has an outline that is being drawn or an error that nobody has read; the others are closed and read anew. The keyboard goes
to the heading of the images then. While an analysis is read, neither a number of images nor 未測定 is said before they are known. An empty
new one stays empty, also when its page is loaded again. `/workspace` without a number opens the newest saved one; so does the name of the product,
without another start of the page. Saving another nuclear stain or stain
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
stain does not start and says so (「核の検出には、核の色の指定が必要です。」, and leads to 核の色); in a run of several
fields, a field without one fails as 「核の色の指定なし」.

Statistics display cells/fields/independent units separately. Confirm
the experimental units explicitly. Matplotlib figures and source CSVs are downloaded
through authenticated API requests. Export ZIPs exclude originals unless opted in.
The panel offers only analyses the API accepts: an association needs two different region
measurements (per-nucleus nucleolar summaries cannot be an axis). Regions whose brightness was cut off at the
highest value that the image or the detector can hold do not hold a comparison back: their number and share are said by
group beside the choice (「飽和した画素を含む核：DMSO 3 個（1%）、ActD 0 個」), and 「不明」 where the file does not say
where that value lies (with the number, where it is so for a part of the group: 「3 個（1%）と不明 150 個（50%）」). With a GFP nucleus filter the analysed nuclei are known only to the API, and the line is left out.
The chosen stain belongs to the analysis and not to the open image: chosen on an image or in 統計, it stays when another image is opened, and an
image without it shows another stain and changes no choice. The stain choice of 統計 and グラフ lists the colours of all images together, as the service tells them apart (`GET /v1/workspaces/{id}/colours`,
[one rule](methods.md)), and calls each as most of the images do. Images that have another stain there, or none, are left out of that figure and
counted in one line (「1 枚は NPM1 なので、この図に入らない」, 「4 枚は、どの色がこの染色か分からないので、この図に入らない」).
The public demo shows the distribution of a stain whose comparison it has not recorded.
Numeric CSV import handles already measured assays; no instrument-specific processing.

### Brightness at its limit

Where regions of an image have saturated pixels, which reach the largest brightness that it can hold
([saturation/1.0.0](methods.md#saturated-pixels-saturation100)), the image has a small mark at its corner with their share
(「核の 63% が飽和」), and the whole is read out (「飽和（明るさが上限）した画素を含む核：22 個（63%）」). It speaks of the stain shown; in a
colour merge it names the stain with the largest share (「w2：核の 13% が飽和」), and each is read out. It lies over the image, lets every
press through, and goes with the outlines when they are hidden. On a narrow image, and on a card of the list, the sign stands alone.

- **Below 1% of the regions there is no mark.** Images of 8 bits are often stretched until their brightest pixels reach 255: each of the six BBBC013
  images has one such nucleus among 215 to 282 by that alone. A mark on every image would say nothing. The number is not lost: it stands above
  the table of the nuclei and, for each group, at the comparison and in the legend.
- **No share where nobody can know of some regions**, as in calculated images: 「飽和した核あり」; what is read out and the line above the table say
  「3 個（30%）と不明 7 個（70%）」 and 「3（と不明 7）」.
- **Results saved before the regions were counted** show the mark once their image is on the screen. Those saved before
  `saturation/1.0.0` (2026-12-25) know only the end of their file: a 12-bit image in a file of 16 bits has no mark until it is measured again.

The mark asks nothing and holds nothing back.
The limit itself and where it was found stand below the image in the item of the acquisition, which takes no line more for it
(「撮影設定：明るさの上限 4,095（画素の値から）」, 「上限 4,095」 where that would make the row higher, and in the title alone where this does, too). A file of 16 bits that neither records the bits of its detector nor has a region at its limit shows none: the
end of the file, 65,535, need not be that of the detector. The counts for each group stand at the comparison and in the legend.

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
section 2.1). It decides nothing about whether a file is used: every file that may hold an image is sent and opened, one that
the plan does not name is read by itself, and the server takes a planned field apart when its files hold more than one colour
or have another size. A single file is in the plan when its name says a colour (`A01_DAPI`), for that colour and its stain.
The server uses it when the file holds one colour, or, for a stain with a known name (DAPI, GFP; not EdU), when one of red,
green and blue shows nearly all. A file of several colours keeps what it calls them itself, or c1, c2: its name may list
stains of which only one is known here, and in another order than the file has them. The stain still tells which files hold
the same colours (`called` in `colour_identity.py`): unnamed colours go together by their order only where the files name the
same one, also with those of an analysis read before 2026-12-30, which were called after the file. Where another stain keeps
them apart, the way in which the image was read says so. A file called DAPI and one called Hoechst stay apart in this way, too: nobody
knows which of their colours is the stain. Another light, another number of a detector or of colours keeps them apart as well.
An added image takes the roles of such colours from the images before it. A stain goes with the role only when a person entered it or the
record of a file says it, never when it came from the name of a file.

Names written alike are laid over each other (`name-parts.ts`). The part that changes while the rest stays the same is the
colour when it reads as one (`name-reading.ts`): a dye, a filter, a fluorescent protein or a kind of light, a number after a
channel's marker (`ch01`, `c1`, `w2`), or a word that stands in a dye's place (`A01_DAPI`, `A01_EdU`). Numbers after `z`, `t`,
`plane`, `time` or `ZStep` are heights and times (`name-axes.ts`). Conditions, wells and positions never join files, nor does a
number alone (`WT_1`, `WT_2`). Letters and digits of full width are read like the ordinary ones, and shown as they are written.

A field in two parts is seen at once. Two samples in one field are seen by nobody. So the files stay apart wherever these rules
do not decide. Some names can be read in two ways, as the colours of one place or as several places. They are joined, and the
field says `sure: false`: whether it is one place is left to the pixels. Such are a letter and a number (`WT_c1`, `WT_c2`), colours that samples are
called after as well with no dye among them (`GFP_1`, `RFP_1`), a word that nobody knows beside a dye (`KRAS`, also where it is all
that a file is called), folders or titles called `Channel 1` that may be chambers of a slide, numbers that go with the colour
(`1_DAPI`, `2_GFP`), and an identifier that no other file has.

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
  (`Actin/1_GFP` beside `Actin/1_merge`), unless it is called after a dye. Neither is one that holds a folder for each image,
  with a file there called by another colour alone (`GFP/1/DAPI`). One dye in the title of a folder is what its images show:
  `DAPI_HeLa/GFP_1` and `DAPI_HeLa/RFP_1` are two samples.
- **A folder for each image, with files called by nothing but what they show** (`WT_1/DAPI`, `WT_1/Iba1`): such names have
  nothing in common to be laid over each other, so they are compared as they are. Beside a dye or a kind of light that no
  sample is called after (`BF`), a word that nobody knows is another colour of the image, with `sure: false`, when it stands
  beside one wherever it is (one folder in twenty may lack it). It is none when it counts from the first (`cortex1`, `cortex2`),
  says what is counted or how a picture was made (`cells`, `mask`), is called like a folder above it, or holds the name of
  another file beside it (`XZ PAR3`, `PAR3`). Where a file beside a dye is called `WT` or `control`, no word is one, nor in a
  folder of more than 60 files, about as many stains as the largest panels have.
- **A sign on a stain names the cells that have it or not** (`RFP+`, `CD4-`, `GFPneg`), a dose or a time beside it what was done to
  them (`PI_100nM`): no channel is called so. Signs at the ends of a word belong to it, in the name of a field too (`Dox-`,
  `-_-_1`).
- **A letter and a number (`C1`, `w1`) may be a control, a well or a week.** They are channels only when the others of the
  selection make it plain: counted from the first, at the end of the name or as Fiji writes them in front of it, with the same
  partners in every field; `w1` only behind a well or a site (`A01_w1`). Six or more of them, or numbers of two digits, are a
  row of wells, clones or slices, unless they are counted from 0, as only programs do (`c0` to `c5`). `C01` in front of the counts
  of its fields, planes or times is a well (`C01_f02_z0`). At the end of a name `C01` to `C05` may be both (`BBBC007-a9-C01`): they
  are joined with `sure: false` where they count from 1 without a gap and nothing in the selection is called like another well
  (`B02`, or `C02` in another place), stands in a row (`r02-C01`) or says a colour.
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

### Groups, runs and the control

The groups, the independent runs or animals and the control are read from the folders and names of the fields chosen
together (`readExperiment` in `experiment-reading.ts`). It is one reading with that of the colours: a word is one thing, wherever
it stands. A field is one entry with the paths of all its files. What the plan reads in them as a colour, a height or a time is taken out as it cuts it
(`restOf` in `import-plan.ts`) and is neither a group nor a run. A stain in the place where another name says nothing but a control is
the sample (`control_1`, `NCL_1`) and names no channel; GFP is so only where nothing but controls and stains stands there. A word that the
plan knows for a colour and could not use (`A488`, `A647` in names that do not match) is said, and is a group only where the names tell no other.

Two forms come out of it, always from the names of all images of the workspace: one more image is told by what it has in common with the
others. Images go where those of the same group and run stand, whatever the researcher calls them now, and where some were moved to those of the same
mark; what was placed or taken out by hand stays so. Two groups of the names come into one group and run only where the researcher has put such
together: a design of the version before can have the runs as its groups, and then new images wait.

Images added in steps come where they come all at once, or wait; they never go into a group or a run whose name says something else. As long as the
design is what the names made of the images before, it is made anew of all of them (`madeAnew` in `automatic-setup.ts`: `N=1/WT` and `N=1/KO`, then
`N=2/WT`, then `N=2/KO` give two runs, and `WT`, then `KO` two groups), and groups and runs that keep their name keep their id. A design that the
researcher changed is only added to. When images that stood come elsewhere, one line says so (「群と実験回を作り直しました」).
Where all new images wait nothing is made anew, and one run keeps its name.
A design that somebody changed is only added to. When its runs are the parts of one run that the names tell now (`BR1` and `BR2` of `Rep1`), the next run (`Rep2`)
waits, as it would count one more than there are; a run that the researcher divided (`Rep1` and 「皿 B」) holds nothing back. On a PC and in the Web service this is the same: the screen reads the names
that each image has in its record (`image_info.reading.sources`), and waits until an import is over.

One condition holds for every design that the names make, all at once, made anew or added to (`admitted` in `assignment-suggestions.ts`): in one
group and one run all images agree in what the names of all images, also of those that wait, are read to differ in (the group, the further
difference, the run, an amount, an age, a line), and a group agrees over its runs. Of new images only those that keep it are placed; the others wait,
and the comparison that is there stays (`Rep1/KO1_DMSO`, `Rep1/KO1_ActD`, then `KO2`: the images of KO2 wait). A well or a position makes no
image wait, unless the run is called by it. What stands is never undone: where the researcher put images together, or names that came later tell them
apart, `unusedMarks` says what is not kept apart, from the same table (`matesOf`). What an earlier step read of few names can differ from
what all say where the design cannot hold it, with more than two groups.

The screens place the images added to a design of two groups by `suggestAssignments`
(`assignment-suggestions.ts`), and the design is saved without a question; until 2026-12-27 they took the folder above the file for the group and
the one above it for the run, whatever these were called. `layoutOf` (`experiment-layout.ts`) gives the experiment design 2.0.0, with
several groups, a further difference, animals, and null where the names are silent. No screen uses it yet.

A plus or a minus on one side of a word stays with it
(`-Dox`, `RFP+`), also at an end of the name. What is left is cut into what it says alone
(`experiment-marks.ts`: a run, an animal, a date, a dose or a time, the count of an image, a word), and the names are laid
over each other folder by folder (`experiment-columns.ts`). What can mean only one thing is used:

- Words, doses and times that differ are groups, called as they are written, the control first and amounts by their size.
  Those that vary beside the groups (cell lines, genotypes, days) are a further difference and are never put together
  with the first.
- The control is the one group whose name means one: `control`, `WT`, `DMSO`, `PBS`, `mock`, `healthy`, `normal`, `normoxia`,
  `naive`, what was not done to it (`untreated`, `non-irradiated`), 「対照」, 「陰性対照」, 「空ベクター」, 「健常」, 「未刺激」 and others (`channel-words.ts`).
  `NT`, `NC`, `Con` and `Ctr` count only as the whole name of a group. Where two groups mean one, none is chosen. Words that
  often mean something else are left out (`HC`, `basal`, `blank`), and so is `naive` beside primed or memory cells.
- A run is what the names call one (`Rep1`, `Exp3`, 「1 回目」, 「一回目」), an n that holds the same groups as the next (`N=1`; `n1` where it
  holds several images, as it may count them else; neither within a wild type and a knockout, where it may be an animal), a day on which several groups were taken, or a numbered
  folder that holds the same groups as the next (`1/WT`, `1/KO`, `2/WT`, …; `Pt1`, 「検体1」 by a list of such words). `BR1`, a biological replicate, is a run
  as `Rep1` is, also within a group; inside another run or an animal (`Rep1/BR1`, `mouse1/BR1`) it is only said. What the names state goes before a numbered folder: with `20250310/検体1` and `20250317/検体1` the runs are the two days, also
  where the second day is added later, and with `1/n1` the n. Steps of the work (`Tx1`, `IF1`, 「Stain1」) are runs only where the names hold no day, run, n or
  sample at all; a technical repeat (`TR1`) is none.
- A number behind any other word belongs to a name (`KO1` and `KO2`, `sg1`, `MKL1`, `Lot1`). Images with another number are not put into one group, at once as
  little as in steps: `Rep1/KO1_DMSO` and `Rep1/KO2_DMSO` are two lines, a further difference beside the groups. They wait, also in a folder around all of them (`Fig1`),
  which says nothing about the runs. A number behind the name of the group itself (`WT1`, `WT2`, `KO1`, `KO2`), and one behind an unknown word within the folder of a group
  (`exp/WT/WF1`, `exp/KO/WF1`) or in small letters beside its name (`WT_pl1`, `KO_pl1`), may count repeats, plates or images: these are put together, and the numbers are said.
- An animal is what the names call one (`mouse12`, `donor2`, 「患者A」, 「3 匹目」); it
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
- A number behind a word counts repeats only where something says so: every group has the same numbers or several, they go on from one group to
  the next (`WT1`, `WT2`, `KO3`, `KO4`), the word is there without a number too, or a control has several. Else it belongs to the name:
  `KO1` and `KO2` beside `WT`, `siCDK1` beside `siNIN`, `IL2` beside `IL6`.
- A mark that is not explained and parts every group in the same two to four values is a further difference (`P7`, `P14`, `P28`; `H1` to `H3`;
  1000 and 3000 cells), and so are times from `T0`. Letters that usually count are none (`s1`, `c1`, `P1`, `M1`).
- `R1`, `R2`, `R3` are runs. `P1`, `M1` and, beside a control that has several, `#11` are animals where each is in one group alone.
- A number is never cut. Digits, a point and digits are one number, whatever stands behind them (`1.5 uM`, `1·5 uM`, `Drug 1.5`), and the unit belongs to
  the whole (`1,5_uM`, `2.5-h`, `5 wt%`, `6 J/cm2`, `1,000 nM`, `1.5E-6 M`, `1.5x10-6 M`, `10-20 uM`). A single capital is a unit only behind different
  numbers that do not count (`0.1 M`, `1 M`, `5 U`, `50 U`, not `1M`, `2M`, `3F`). Two parts that both count (`1.1`, `1.2`, `2.1`) are two counts.
- Different numbers beside a word that nobody knows are amounts of it (`5 foo`, `10 foo`), and so are those at one place of which some have a point
  (`Drug 0.5`, `Drug 5`). Not where the numbers count (1, 2, 3), nor the numbers of samples: large ones (`13512_liver`), and those that differ within
  every group and are the same in no two (`WT_3 neuron`, `WT_7 neuron`, `KO_5 neuron`, `KO_9 neuron`). Nor where the words take turns there.
- A wild type is that of something: `NPM1 WT` and `MYO10WT` are the control of other forms of the same protein or line, for which at least half
  of the other groups have its name (`NPM1 WT`, `NPM1 mut`, `FBL mut`). `EWSR1_WT1` has a gene in it.
- The rows of a plate (`B - 02`, `C - 02`) are places and no groups.
- Upper and lower case, a blank, a hyphen and an underscore make no other word (`ZnO PEEK`, `ZnO-PEEK`). A misspelt word
  stays a group of its own. One character of a script without capitals is a whole word (「薬1」, 「右1」, 「3日」); a letter
  alone is an initial that can mean anything (`D1`, `P3`).
- A word that is written on to a number is read by itself where it takes turns with others behind the same numbers and
  these count (`1WT`, `1KO`, `2WT`, `2KO`), and always when it is a side (「1右」, 「①左」, `1R` beside `1L`). A number that
  is a part of the word or its amount stays with it (`12HD`, `4minCtrl`, `5PTX`). A word for a person or an animal that
  takes turns with another word in front of the same numbers is a group (「正常1」, 「患者1」).

Whatever differs among fields that are put together and was not used is returned as unread, with what every field has
there, so that a mean does not hide it: marks that can mean several things (`#1`, `P1`, `C1`, four digits, a number
between words, a minus sign that may be a hyphen), wells, slides and sections, sides, a second lens, runs or days that only
some names have, and the colour of pictures that the plan leaves alone, as no field tells it. Only the number at the end of a
name and a position go without saying. 「実験」 names these marks place by place, the
ones that may be a difference before those that count, with an example (`WT_□_1`) where the same mark stands at two places. A press on one picks its
images, and 「移す」 moves them together (`MoveFields.tsx`, `move-targets.ts`): to a run or a group that is there, or to a new one called like the
mark (「新しい実験回：0523」). Images of several runs are offered a new run for each of these first (「N=1 P2、N=2 P2」), then one together. Images that
only change their run keep their group, and an empty group that the researcher named keeps its name. 「画像」, 「統計」 and 「グラフ」 have the same line, with 「群と実験回を変える」. A mark
that has a run of its own is used, and no longer named. At most one reading of the marks is offered, with what it would do; it is never used
by itself.

A field has no group when its name has nothing in common with the others, or when it shows another picture again, which
would count one image twice: a `mask`, `crop`, `zoom` or `merge`, a picture saved in a second format (`ant.tif` beside
`ant.nd2`), and the one of all colours beside the colours (`4x.tif` beside `4x_ch00.tif`, as microscopes save them; the plan
leaves both alone). Of the same field the file that holds the most stays: that of the microscope, then colours in files of
their own, then one picture of all; a photograph last. None of this changes how the others are read, and neither does the
order of the files. More groups than an experiment can hold (100, and 50 levels of the further difference) are not read at
all.

The reading can be wrong, so what a researcher sets by hand has to go before it. Four times it was compared with answers that were
written by hand from the names and descriptions of public studies: twice by the author and twice by somebody else. Each time the rules were
fixed before, the studies had been looked at by nobody, and they were read once. "Seen" is a difference that the screen shows: one group is
split, or groups are together and the mark that tells them apart is among the unread.

| Selections that were read right / left unread / wrong but seen / wrong and not said | Groups | Runs and animals | Control (right / unread / wrong) |
|---|---|---|---|
| First evaluation, 75 of 54 studies | 36 / 9 / 28 / 2 | 64 / 5 / 5 / 1 | 63 / 11 / 1 |
| Second, 67 of 30 studies, with rules corrected on the first | 34 / 12 / 19 / 2 | 61 / 6 / 0 / 0 | 59 / 8 / 0 |
| Third, 116 of 63 studies, by somebody else, with rules corrected on both | 66 / 10 / 37 / 3 | 92 / 24 / 0 / 0 | 59 / 29 / 2 of 90 |
| Fourth, 58 of 19 studies, by somebody else, with rules corrected on all three | 34 / 1 / 23 / 0 | 52 / 2 / 4 / 0 | 50 / 2 / 6 |
| The 316 of these four with the code of today (75 + 67 + 116 + 58) | 191 / 41 / 83 / 1 | 277 / 33 / 5 / 1 | 240 / 45 / 5 of 290 |
| 36 made sets of names of Japanese laboratories, written before they were read | 32 / 1 / 3 / 0 | 27 / 8 / 1 / 0 | 28 / 8 / 0 |
| 32 other made sets, with rules corrected on the 36 | 30 / 0 / 2 / 0 | 31 / 1 / 0 / 0 | 27 / 5 / 0 |

About half of the groups of a new study are read right, and every correction helped the names on which it was made more than new ones: 48 %, 51 %,
57 % and 59 % in the four evaluations, and 51 % in the fourth when every study counts alike. Of names that nobody had seen, the fourth was the
first in which nothing was put together without a word. Made names say less than those of studies: they are regular. What a new study brings are other
ways of writing. The row of the code of today is no test of new
names: rules and the words for a control were completed on these studies as well. Examples of every kind stand in
`experiment-reading.test.ts` as they are read, and so do the two that put groups together without a word. Where every
image has a number of its own that is said (`Td066_0D`, `Td071_3D`), the mark beside it is not (0D and 3D, a side, a
slide). And a number that is a dose in some names and a slice in others (`MMF 1 1`, `MMF 1`) may be said as one and the
same: with all the names of that study the doses are read, and the slices without a dose stand among those of the dose 1 without a word.

## Data boundary

Research pixels go directly from browser to API. No Next.js server action, image
optimization, analytics, service worker, persistent Query cache, or localStorage is used
(the public demo stores only its guide dismissal and never handles research data; the
measured public pages store only the choice to leave a browser out of the count).
Blob URLs are revoked when preview/result components change or unmount. Logout clears
in-memory queries. All API fetches use `credentials: include` and `cache: no-store`;
mutation requests add `X-Cytellect-Request: 1`. The server validates Origin.
Save outputs before the workspace expires, where it does: 24 hours after the last explicit action, unless
[manual retention](security.md#explicit-manual-workspace-retention) is chosen. That section also covers the web service.

## Browser verification

Use the registered public images; never user research data. No registered image that may be kept here has the NCL stain:
where a test needs that channel, it is a plane of numbers (`apps/web/tests/well-corners.ts`). Set `CYTELLECT_TEST_INVITE_FILE` to a file outside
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
source/caption retrieval and reproducibility ZIP. It used generated images, which were removed on 2026-12-28; it was numerical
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
A correction says so in the header and at its field, where it can be withdrawn; a result says so in place of 「解析中…」.
Both are followed until they are done, for days if need be, and the rest of the workspace stays usable. A correction is
shown again when the analysis is opened. The reading of an import that waits (`waiting` of the import) says so in the same words, at the
start or above the work, and holds up nothing else: the images that are there can be detected, measured, described and read in another way. A changed reading
that was stopped before it began is taken back without another one (`stopped` of the request).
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
  `connect-src`, where the browser sends images directly. Nothing here marks a file `immutable`: Cloudflare puts these headers on
  a 404 too, and one from the seconds in which a release spreads would stay in a browser for a year. The entry marks those whose
  names change with their content (`/_next/static/`), and only when they are there. The pages and `version.json` are asked for again
  each time. `app/fonts.css` names the typefaces by their place in the repository, so the build gives them such a name too.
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
| Sign-in | `/login/?next=<path>` | One button for Google, the contact form for someone new, and the emission of four dyes on a scale of wavelengths ([sources](oss.md#website-components-and-media)) |
| No laboratory | the same, with `#unknown=<address>` | That the account is not registered. Nobody is created and nobody is told |
| Home | `/` and `/workspace/` | The analyses as cards under 「今日」, 「今週」 and the months, the last used first; in the bar the search over their names, a new analysis and the account. Without an analysis: one field with the two ways to choose images |
| Account | `/account/?next=<path>` | Address, laboratory, role, what goes to the AI, sign-out |

The screens know one thing about how people sign in: `signInAddress(next)` in `lib/web-account.ts`, the address that the button
opens. The service returns to `next`, if that is `/workspace/` or `/account/` with its query or `/login/?done`, and otherwise to `/`. Whoever does
not get in returns to `/login/` with the reason behind a `#`, which reaches no server and no log and which the screen takes out
of the address at once. The entry and the relay do the rest ([Web sign-in](proposal-deployment.md#web-sign-in)).

Someone without a session gets the sign-in in place of `/`, `/workspace/` and `/account/` from the entry itself (302), before a script has
loaded. The list opens in steps:

1. The exported page holds the bar, 「新しい解析」 and quiet places in the sizes of the cards (`HomeScreen` without `analyses`). It needs no
   script and no answer to be seen.
2. Its head asks for `me`, the list and the first 15 cards at once (`<link rel="preload">` in `app/page.cloud.tsx`). The scripts take these
   answers, so a request there has to be written exactly as in the head. Nothing of a laboratory shows before `me` has said who is there:
   the entry names the account of each answer, `request` holds one that was asked for earlier until then, and asks again when it is
   somebody else's.
3. The names take the places, then what each analysis holds, then its figure. Nothing moves. A menu that was opened, a search that was typed
   and images that were dropped meanwhile stay.

After five seconds without an answer one line says 「サービスに接続中…」; when it fails, the reason and 「再接続」 stand in the places.
Whoever acts meanwhile loses nothing when the answer comes: the page is one element from the exported file on, with what was typed; the file
inputs stand outside of what changes, because files that are chosen for an input that has gone are lost; an open menu stays; a page that was
scrolled stays there; and 「再接続」 keeps the focus while it asks again. In a laboratory without an analysis the bar keeps its height, and
whoever was in it goes on at 「フォルダーを選ぶ」. The entry
also wakes an API that is asleep as soon as one of the screens is asked for, the sign-in too.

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

A card (`entry/AnalysisCard.tsx`, `lib/analyses.ts`) shows the newest figure, or an empty axis with the names of the groups and, while
something runs, how far it is, else why there is no figure (「核の検出：未実行」, 「図：未作成」). It asks for its contents when it comes near the window, and again when they did not come: cards that come near at the same moment are one request (`GET /v1/workspace-cards?ids=…`, at most 24), and each figure one of its own. The order is
that of `updated` in `GET /v1/workspaces`, which the API works out from the newest image, job, result, run and AI answer, and from the
end of a workspace that expires; a setting saved alone in a workspace that is kept leaves no time yet. A dot marks a figure
that is newer than the one this person has seen: `lib/seen-figures.ts` remembers the newest finished figure that the analysis had while
it was open and in sight (`cytellect.seen`, in this browser, per person, forgotten at the sign-out); without a record there is no dot. The
search and the place in the list are kept for 「戻る」 and a reload: in the tab's storage, per person and cleared as the rest is, while the
entry of the browser's history has a number alone. An analysis that began with images dropped here has an
entry of its own: 「戻る」 shows the list, and the analysis stays open behind it until its images are sent and read and the detection of the
nuclei is in the queue of the service, or cannot start without the researcher (`onWork` in `ConnectedWorkspace.tsx`). Meanwhile the ways to the list, to analyses and to a new one do not leave the page. The bar has the same height as that of the analysis screen, which takes its name and its
account link from `entry/Parts.tsx`, so that nothing in it moves when an analysis opens (2026-12-30、オーナーの判断).

To work on these screens with everything behind them:

```sh
pnpm --filter @cytellect/web build:cloud
uv run --extra cloud python scripts/cloud_stack.py      # http://localhost:8970; a page on 8972 stands in for Google
pnpm --filter @cytellect/web test:cloud   # apps/web/cloud-tests; starts the stack itself when none runs
```

`cloud_stack.py` joins the screens, the entry, the relay, the API, an object store and what reads the chosen images, with three invented
laboratories. An image is measured in it whose outlines are drawn by hand, and a correction of outlines is one request; the other analyses wait, unless `--analyses <number of containers>` runs them on this computer; `--session-file <outside the
checkout>` keeps the session of the first of these made-up people there, for [the tools that take images through the service](varied-images.md#画像を取る動かすくじで選ぶ). It needs no account and no
network, and begins with empty data each time. Open it in Chromium at `localhost`, where the browser takes the session's `Secure`
cookie without HTTPS.
