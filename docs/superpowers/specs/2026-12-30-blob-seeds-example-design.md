# Blob seeding in the nucleus example — design (short)

Date 2026-12-30. Bindings half of roadmap 1.2; the library half is
`docs/superpowers/specs/2026-12-29-blob-seeding-design.md` (library main 059d476), whose §5
fixes the example's shape and sizing rules and whose §4.3 fixes the chain.

## Intent

`examples/nucleus_segmentation.py` gains `--seeds {distance,blob}`, default `distance`, so
nothing a user runs today changes. With `blob` the nuclei are seeded by the maxima of the
scale-normalised blob response instead of the distance peaks, and the cut between two
touching nuclei falls in the intensity valley between them. Dense, touching nuclei are where
the distance seeding merges or mis-splits; that is the gain, and it is only there (the
library premise, confirmed by the user).

## Goals, non-goals

- G1 `--seeds blob` in both modes, brightfield and fluorescence; `--seed-floor` exposed.
- G2 Byte-identical stage definitions in `distance` mode.
- G3 The printed lines name the seed count and the dropped-pixel count.
- G4 The README names the mode and the manual documents it as it documents `--refine`.
- Non-goals: changing `ihc_scoring.py` (keeps distance seeding); any library change; a
  post-merge of over-split nuclei; a fallback that keeps an unseeded object whole.

## Approaches

1. **Three stages reusing the chain head (chosen).** `nuclei_mask` (today's head through
   large-area removal, ending in `segment.connected_components`), `nuclei_seeds` (the head
   through the blur, then `pixel.blob_response` and `segment.local_maxima`), `nuclei` (the head
   through the blur, `pixel.math` Multiply by the mask's Membership raster, `segment.watershed`
   from the seeds' ObjectAnchor raster, `unreachedForeground = "Drop"`). The object union is
   the mask; only the cuts move. No library change.
2. Flood the response itself without a mask: every outline changes to the response's zero
   crossing. Declined in the library design and by the user.
3. Keep the distance transform as the surface with external seeds: measured in the library to
   split a convex clump 604 to 9. Not viable.

## The design

Options. `--seeds {distance,blob}` (default `distance`); `--seed-floor FLOAT` (default 0,
not negative, refused without `--seeds blob` as the `--refine` options are refused without
`--refine`): `segment.local_maxima`'s `minimumValue` in the plane's units (optical density in
brightfield, counts in fluorescence).

Sizes, from the library §5, with r the nucleus radius in level pixels (`max(2, d / px / 2)`
as today) and L the largest nucleus size in level pixels (`max(2 r, D / px)`):

| Parameter | Value |
|---|---|
| `sigmaMinPx` | 0.42 r (= 0.35 × 0.6 × 2r) |
| `sigmaMaxPx` | 0.35 × 2 r = 0.7 r (the typical nucleus's own scale; **amended 2026-12-30** from 0.35 L, which merged every measured pair: see Measurements) |
| `scales` | 3 (the two sigmas never meet: see Measurements) |
| `polarity` | `"Bright"` (hematoxylin OD and nuclear channels are bright at nuclei) |
| `minimumDistancePx` | today's marker distance, `max(1, int(0.6 r))` |
| `minimumValue` | `--seed-floor` |
| watershed `maximumMarkerSpacingPx`, `minimumMarkerDistancePx`, `minimumAreaPx`, `measurements` | as today |

Stages. All three are restricted to the tissue layer as today. Layers `nuclei_mask` and
`nuclei_seeds` are plain layers; `nuclei` (or `nuclei_raw` with `--refine`) as today.
`--refine` stays allowed with `blob`: it is an independent later stage over whatever the
nuclei stage wrote.

Halos. Mask: blur + adaptive window + holes + 2 × opening + large-area spacing. Seeds: blur +
⌈3 sigmaMax⌉ + marker distance. Nuclei: blur + 4 × spacing + 1 (`pixel.math` adds none). The
workspace has one tile size: the smallest the three halos allow, printed with all three.

Printed lines. `run_if_needed` appends `, N pixels dropped` when a stage dropped pixels; the
seeds stage's `objects written` is the seed count.

Pipeline file. The exported `nuclei_pipeline.json` holds the stages this run declared: a
workspace that earlier ran the other mode keeps the other stages, and the export drops them,
as it drops `nuclei_raw` today.

Tests. Unit: parsing and refusals; the size rules; the four definitions in blob mode and the
two unchanged ones in distance mode; the halos against the library. End to end: a synthetic
slide with pairs of overlapping nuclei whose intensity dips between them, which `distance`
merges and `blob` splits; a floor that suppresses every seed drops and counts the area; the
pipeline file carries the run's stages; a rerun is up to date.

## Measurements (2026-12-30, sizing spikes)

Synthetic H&E at 0.25 µm, `--nucleus-diameter-um 5` (r = 10 px), `--hematoxylin-threshold
0.3`. Pairs of discs of radius 12 with Gaussian stain domes, centres 14 and 16 px apart: the
design's sigmaMax = 0.35 L = 21 px merged every pair; 14 px (0.35 × 2d) and 7 px (0.35 × d)
split them as the distance seeding does. On the feature's own geometry, one convex disc of
radius 16 in plateau purple (150, 110, 180), OD 0.36 after the blur, with two domes of width
4 px at ±7 px peaking at (70, 40, 120), OD 0.83, valley OD 0.48: distance seeding gives one
object; sigmaMax 21 and 14 merge; sigmaMax 7 splits it 374 to 345. At 14 px and above the
whole area's response at its own scale outranks the two centres' and the max over scales keeps
one peak. Hence the amended rule: the largest scale is the single nucleus's own,
sigmaMax = 0.35 d; `--nucleus-diameter-um` therefore means the typical nucleus in blob mode,
and a nucleus well above it can be cut into several (flat discs of 8 µm at 3 µm: 48 nuclei for
16; at 4 µm and above: 16). No `--seed-floor` tried corrected this; set the diameter to the
typical nucleus. The user approved the amendment.

Blob seeding loses where the staining has no clear dip between two nuclei: at centres 10 px
apart (domes of width 8 px, a shallow dip) distance seeding splits the pair at the mask's neck
and every blob rule tried merges it.

The blob-mode nuclei halo is blur + 4 × spacing + 1 (the library's Drop-mode watershed halo),
not 2 × spacing + 1 as first written; the one-scale case (sigmas rounding equal) is unreachable
since sigmaMax − sigmaMin ≥ 0.28 r ≥ 0.56.

## Left to the builder

The synthetic slide's colours (the pair must be one mask object at the test's threshold);
the test oracle for the library halos; where in `main` the three definitions are built.

Follow-up: a padded mask and seeds region (restriction grown by the spacing) so the edge
behaves as in distance mode, with the threshold still computed over the user's region; and a
fluorescence end-to-end run of blob mode.
