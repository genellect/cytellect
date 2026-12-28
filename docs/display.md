# Image display and stored pixel values

Display protocol 1.0.0 describes the preview that is currently shown. It does not change raw images, detection, background correction, masks, measurements, review state, statistical results or exported scientific provenance.

Each acquired image plane is auto-scaled separately. The current viewer requests the 0th and 100th percentiles of the entire stored plane. For percentile values `lo` and `hi`, the existing PNG transform is retained exactly:

`uint8(255 × clip((pixel − lo) / max(hi − lo, 1) × gain, 0, 1))`

The displayed black point is `lo`; the white point is `lo + max(hi − lo, 1) / gain`. The viewer labels these in stored pixel-value units. They are not the storage datatype limits, a background ROI, detector normalization limits, or measured region intensities. The details retain the actual source minimum/maximum, exact percentile values, normalization span, datatype and gain. A constant plane is identified separately from nonconstant data whose chosen percentiles coincide. Increasing display gain does not establish that the original data are saturated.

(2026-12-25) Planes of 8 and 16 bits up to 4,096 px a side are drawn as described above. For values of other types `max(hi − lo, 1)` is `hi − lo`: an image of fractions between 0 and 1 is not black. A pixel that holds no number is black and counts for none of these values. A plane beyond 4,096 px a side is drawn smaller by a whole number (`pixels_per_picture_pixel`), every pixel of the picture being the mean of a square of gray values; `lo` and `hi` still come from the whole plane (percentiles other than 0 and 100 from every second, third … row and column beyond 16.7 million pixels). Its outlines are sent with fewer corners, within one pixel of that picture. The outlines that are measured and exported are the saved labels.

The native composite independently scales acquired NCL (red), GFP (green) and nuclear-stain (blue) planes. An unacquired component remains black and has no fabricated range. Generic channel IDs are identifiers: even a channel named `merge` is shown as its own grayscale plane. The historical `dapi` role does not identify the actual nuclear dye.

Normal imported grayscale values use `native-grayscale` as the display basis. Compatibility imports use `legacy-imported`; this flag does not prove that the submitted TIFF was RGB. Where RGB was used, the stored plane is the existing maximum of its three RGB components, ignoring alpha. Such values do not establish camera-native intensities. Existing valid finite floating-point stored planes can be displayed; this does not broaden the accepted upload formats.

Both owned PNG endpoints return ASCII-escaped JSON in `X-Cytellect-Preview-Display`. Its `PreviewDisplayMetadata` schema is included in OpenAPI. The range and PNG are produced in one render, with field/channel identity and actual array dtype. The browser checks the identity and decodes that PNG before committing image and receipt together. A changed request immediately hides the old pair; late or cancelled responses cannot restore it. Failed requests offer a retry. Older APIs without the header can still show the image, with an explicit unavailable-range notice. Invalid metadata never supplies guessed ranges.

The header is exposed only through the existing restricted CORS policy. PNGs and metadata retain authentication, ownership, expiry and `no-store` behavior. Metadata contains no original filename, filesystem path, experiment condition or credential. Browser state is in memory only.

The picture of a generic channel is also given smaller (`size=reduced`: the longest side is at most 1024 pixels, `size=small`: at most 256). Each of its pixels is the mean of a square of `k` × `k` pixels of the full-size PNG, rounded; at the edge, of those that exist. `k` is the longest side divided by 1024 or 256, rounded up. A smaller picture of `w` × `h` pixels therefore stands for `w·k` × `h·k` pixels from the upper left corner, which can reach up to `k − 1` pixels beyond the right and the lower edge of the image. A screen that lays outlines or masks over it has to draw it at that size, not stretched to the size of the image. The lists of fields show the small one, without outlines ([what the screen reads](web.md#what-the-screen-reads)); no other screen asks for these pictures yet. The black and white points follow from the whole plane. In the reduced picture they are those of the full one. The small one has a range of its own, from the 0.2nd to the 99.8th percentile, so that a scale bar or a few very bright pixels do not leave the picture of a list black. An original RGB picture is always given in full size. Nothing is measured on any of them.

Display protocol 1.0.0 adds no manual image range, saved display recipe or quantitative pipeline; the two-group view's shared range (below) is a separate display-only step. The current gain control retains its behavior across views. Public precomputed samples have a separate display pipeline and are not assigned invented original-value ranges. Use measurement tables, with appropriate acquisition checks, for comparisons between images.

## Shared display range 1.2.0 (all images side by side, 2026-12-25)

The [flow view](web.md#the-flow-view-2026-12-25) shows all images of an analysis at once, by group. There every stain has
one scale of brightness for all images, so that what is brighter on the screen is brighter in the file and groups can be
compared by eye (`apps/web/src/lib/flow/brightness.ts`). On a scale of its own, an image without cells would show its noise as
brightly as others show their nuclei.

The server still draws each picture from the lowest to the highest value of its own plane and names both in the receipt. The
browser reads from the 256 steps of the small picture between which values the image is seen well (its 0.5th and 99.8th
percentile), and puts all pictures of the stain on one scale: black is the median of the images' dark values, white the 95th
percentile (nearest rank) of their bright ones. A few images in a hundred that are far brighter do not make the others dark;
what lies above white is white. Images whose numbers have another type (a photo of 8 bits beside images of 16) have a scale of
their own. The scale follows the pictures as they are loaded, and is drawn anew only when an end moves by 2 % or more. A photo
in its own colours is shown as it is.

The image that is open has the same scale. 「この画像だけを見やすい明るさにする」 shows it between its own two values, to judge the
outlines of a dim image; no value depends on either.

## Shared display range 1.1.0 (two groups side by side, 2026-10-26)

When a two-group experiment design is shown side by side (the 2-screen view), both
previews of the selected channel are redrawn in the browser on one shared scale.
Each preview's 8-bit values are mapped back to stored values with its own verified
receipt (`display_black_value`, `display_white_value`) and then to the shared scale
(`apps/web/src/lib/shared-display.ts`), so equal screen brightness means equal
stored values within 8-bit quantization.

The shared black and white points are the 0.5th and 99.5th percentiles of the two
previews' stored values together, kept inside the union of their own ranges
(`percentileRange`). The brightest and darkest 0.5 % of pixels show at the limits.
1.0.0 used the union itself; one image with a few very bright objects then made
the other nearly black (a UX review found the JUMP pair hard to read, 2026-10-26).
When the percentiles are degenerate the union is used. The view states the shared
range in one line, with the rule on demand. It refuses to guess: if either preview
lacks a verified receipt or is a composite, both keep their own ranges and the
view says that brightness must not be compared. Values a preview had already
clipped stay at its own limit. While the shared redraw is being prepared, each
image is shown in its own range and the view says so (no blank pane); the same
images, when the runtime only re-creates their preview URLs, stay on screen until
they are redrawn. Another field, channel or range is never shown under the
previous label.

Each pane opens with its image filling the pane (the smallest zoom that leaves no
empty margin), centred. In the public demo, the nucleolar and nucleoplasm views draw the
adopted nuclei faintly as context; only the shown region's outlines can be selected. In the nucleolar
view (production and the demo, one field or side by side) a click inside a nucleus and outside its nucleoli
selects the nucleolus of that nucleus nearest to the click, because nucleoli cover little of a nucleus and
many are only a few screen pixels wide. A nucleolus belongs to the clicked nucleus when the centroid of
its outline lies inside the nucleus outline; where nucleus outlines overlap, the smaller one containing
the click is taken. The clicked nucleus is marked and stated as a value, 「核 12：核小体 3」, with the number of
nucleoli it encloses by that rule; a nucleus that encloses none is marked the same way, 「核 12：核小体 0」, and
no nucleolus stays selected, so a missed nucleolus can be drawn with the outline tools. A nucleolus selected
directly or from the table marks and states its nucleus the same way (the nucleus holding the nucleolus's
centroid). The count is of the nucleolus outlines drawn, each region once by its outer ring, as the pane heading
counts outlines; the measured nucleoli per nucleus (`nucleolar_count`) come from the analysis package and can
differ for a nucleolus across the nucleus border. Side by side, only the images of the field that holds the
selection mark a cell; a saved view's own nucleus stays marked beside it. A click outside every nucleus does nothing. This is
screen-side geometry for choosing what to select; the nucleoplasm view is unchanged, since the nucleoplasm
itself fills the nucleus.

This is display only. Original pixels, detection, masks, measurements, review
state and statistics are unchanged, and the shared scale does not correct
differences in exposure, gain or illumination between acquisitions (see the
acquisition review in S10). The two fields are different cells; zoom and position
are linked only when the researcher keeps "拡大を連動" on, and that link
implies no spatial correspondence. Zoom is matched in pixels, because the
workspace images carry no confirmed calibration.
