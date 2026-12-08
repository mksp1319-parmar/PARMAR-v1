# MHR intake contract for PARMAR VOKKI

This folder defines how an exported MetaHuman Reconstruction (MHR) GLB enters
the VOKKI character pipeline. It does not generate a character by itself.

## Source of truth and current state

The Android-friendly Colab notebooks are stored in the user's ChatGPT Library:

- `PARMAR_VOKKI_MHR_Character01_Phase26.ipynb`
- `PARMAR_VOKKI_MHR_Characters02-03_Phase27.ipynb`

The notebooks describe an MHR technical-base workflow. They explicitly state
that the generated GLB is not a finished VOKKI character. The workflow has not
been evidenced as executed and no MHR GLB is currently present in this branch.
Do not replace the existing runtime assets until real exported files are
available and independently inspected.

## Intake command

After exporting a candidate from the MHR viewer, run:

```bash
python riven_pipeline/mhr/inspect_mhr_glb.py path/to/candidate.glb
```

The script writes a `.mhr-intake.json` report beside the GLB. It checks GLB
2.0 structure, mesh primitives, POSITION accessors, node references, skinning,
morph targets and embedded animation metadata.

A `STRUCTURAL_BASE_PASS` means only that the file is a structurally usable
geometry base. It does **not** mean the character is production-ready.

## Mandatory production gates

Every character must independently pass:

1. GLB geometry and node/accessor integrity.
2. Body skinning with valid joint hierarchy and JOINTS_0/WEIGHTS_0.
3. Facial morph targets, including blink and gaze controls.
4. A complete speech-viseme set (15 canonical `viseme_*` targets).
5. At least 12 authored, named character animation clips.
6. Human visual QA from front, side and three-quarter views.
7. Reviewed skin, eyes, hair, teeth, clothing and material quality.
8. Desktop VOKKI runtime QA, character switching and performance checks.

The intake script intentionally leaves human visual QA, material review and
runtime QA false. Those gates cannot be inferred from a GLB header.

## Character identity and asset routing

Keep the existing identities and runtime paths:

- RIVEN: `/static/assets/voki/riven/RIVEN.glb`
- NYRA: `/static/assets/voki/nyra/NYRA.glb`
- ALTHEA: `/static/assets/voki/althea/ALTHEA.glb`

Do not overwrite these paths with an MHR technical base. First preserve the
candidate under a review-only name, inspect it, complete the missing authoring
work, and then perform a separately reviewed runtime asset promotion.

## Licensing and provenance

Record the exact upstream MHR commit, model-weight asset source, model/asset
terms, and any downstream conversion tools for every exported character.
Do not assume the generator's source-code licence automatically determines
the licence of separately distributed model weights or generated assets.
