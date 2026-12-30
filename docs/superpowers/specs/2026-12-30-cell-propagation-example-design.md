# Propagation growth in `ihc_scoring.py` (roadmap 1.4, bindings follow-up) — short design

Date 2026-12-30. Bindings only. The library side is on main a196cce
(`docs/superpowers/specs/2026-12-30-cell-propagation-design.md` there, and
`docs/algorithms/cell-propagation.md`).

## Intent

Library main a196cce gives `segment.expand_cells` a second growth mode, `growth = Propagation`
with `intensityWeight`: each pixel goes to the nucleus with the cheapest 8-neighbour path over
plane 0, a step costing √(Δd² + (w·ΔI)²), capped at `radiusPx`. A cell therefore stops at a
dim gap instead of reaching its full radius, and two nuclei share their border where the
tissue is palest between them. The IHC example should offer the mode, so that a user can try
it on a slide, and the manual should say what it reads and how to choose the weight. The
roadmap row 1.4 names the options: `--cell-growth` and `--cell-intensity-weight`.

## Approaches considered

**Which plane the path reads.** The cells stage runs `pixel.stain_deconvolution` and then
`segment.expand_cells`, so plane 0 is the hematoxylin optical density and plane 1 the DAB.

1. **Hematoxylin, plane 0 as the stage stands (chosen).** No change to the stage's planes, so
   every measurement column keeps its meaning. In IHC the counterstain is faint outside the
   nuclei, so the weight needed is large and the gain is mainly that a cell stops at unstained
   tissue (gaps, lumina, the tissue edge) and shares a border at the palest line between two
   nuclei.
2. Hematoxylin plus DAB, as the nuclei stage uses. `pixel.math` adds plane 1 to every plane,
   so plane 1 would become twice the DAB and the cut-offs, which read `plane.1.mean`, would
   break. Rejected: it needs a rework of the stage for a signal whose gaps are the same.
3. The DAB plane. Negative cells hold no DAB, so their growth would be unconstrained; not a
   cytoplasm signal. Rejected.

**What `--cell-growth propagation` does without a weight.**

1. **Refuse: the weight is required with propagation (chosen).** The weight is the whole
   choice, and no measured default exists for real IHC tissue; an explicit value, documented,
   each time.
2. Default 0: a valid mode, but then the path length alone decides, an octagon that looks like
   a no-op next to distance growth. Rejected as a trap.
3. Derive it from the radius with an assumed contrast. Rejected: an unmeasured number
   presented as a default, the mistake the declumping work corrected.

## What is built

`examples/ihc_scoring.py`:

- `--cell-growth {distance,propagation}`, default `distance`. With `distance` the cells stage
  is byte-identical to today: no `growth` and no `intensityWeight` key reaches
  `segment.expand_cells`, so an existing workspace stays up to date.
- `--cell-intensity-weight FLOAT`, in pixels per unit of hematoxylin optical density; must be
  finite and not negative (the library's own rule). Required with `propagation`, refused with
  `distance`, both as argparse errors from the script, with the unit in the message. With
  `propagation` the stage gets `growth="Propagation"` and `intensityWeight=<value>`.
- Help text and the module docstring name the mode in one line each; the printed summary is
  unchanged.
- Changing either option changes the cells stage's parameters, so a workspace rerun re-runs
  `cells`, `classify` and `score` (existing behaviour, tested).

`examples/ihc_scoring.md`: the `cells` row of §3.2; a new §3.4 "Growth mode" with what the
path reads (hematoxylin), the rule w ≈ R / (2 · contrast) in the script's units (R in pixels,
contrast in hematoxylin optical density), that stopping a cell at its radius is the radius's
job, not the weight's, that a very large weight pins the cell to its nucleus where the plane
varies, and measured figures from the synthetic slides of the tests (areas or reaches in
distance and propagation mode at the weights run; synthetic, noise-free, no real slide); rows
in the rerun table (§6), the troubleshooting table (§7: a cell that reaches into white or
across a gap → propagation; a cell that does not grow → weight too large) and the option
reference (§8). `README.md`: the example's line names the mode.

Tests (`tests/test_example_ihc_scoring.py`): parser and definitions (default has no new keys;
propagation carries both; the three refusals); end to end on a synthetic slide where the two
modes differ by construction (a nucleus near the tissue edge, where distance growth reaches
into the white and propagation stops at the edge; two nuclei either side of a pale line, where
propagation puts the border on the line), with the pinned, measured values and the rerun of
the cells stage when the mode changes.

## Constraints

Submodule pin `extern/slideio-processor` 059d476 → a196cce, wheel rebuilt and installed in the
conda env `processor`. The default run stays byte-identical. No library change. All code is
AI-generated and human-reviewed before merge.

## Left to the builder

The synthetic slide's geometry and the weights run, chosen so that the difference is visible
and pinned from measurement; the exact words of the argparse errors.

## Amendment (2026-12-30, after library main 0b035b1): the intensity ceiling

Measured on the synthetic slides: a dark (hematoxylin 0.92) nucleus with a soft edge keeps its
cell at its outline at the rule's weight, because the stain that fades out beyond the detected
outline is charged (A's `cytoplasm.area` 60 against 665 for a brown nucleus). Library main
0b035b1 adds `intensityCeiling` to `segment.expand_cells` in propagation mode: for the path
cost only, a sample above the ceiling counts as the ceiling, so stain denser than the cytoplasm
never charges a step, while a paler gap still does. Options considered for the example: expose
the ceiling (chosen: it is the library's answer and the manual can say how to read it from a
distance run); a free collar around the outline (rejected in the library design); document the
limit and advise `distance` (what Task 3 wrote, now superseded).

Built: `--cell-intensity-ceiling FLOAT`, in hematoxylin optical density, optional with
`propagation` and refused with `distance`; finite (the library's rule); with it the stage gets
`intensityCeiling=<value>`. Without it the stage is as before. The manual's §3.4 says to set it
at the cytoplasm's typical hematoxylin, read from `cytoplasm.plane.0.mean` of a distance run,
and the soft-edge table shows the rescue. Submodule pin cb33890 → 0b035b1.
