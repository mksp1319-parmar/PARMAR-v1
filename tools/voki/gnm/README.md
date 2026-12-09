# GNM Head expression-bank authoring

This isolated authoring tool uses the user's previously supplied GNM repository
(Google GNM Head, Apache-2.0) to generate a deterministic neutral head mesh and
semantic expression deformation bank.

## Why GNM

GNM Head exposes a 383-dimensional expression space, a semantic expression
sampler, facial geometry, eye/teeth/tongue components, UVs, joints and skinning
data. The semantic sampler currently defines labels including happy, surprise,
disgust, squint, smile-wide, pucker, wink-left/right and tongue-center.

## Run in an isolated authoring environment

Use Python 3.13 as required by the supplied GNM package. Install the supplied
GNM repository and its core dependencies in a separate virtual environment;
do not add TensorFlow/GNM to PARMAR's web or Android runtime.

From the supplied GNM repository root:

    pip install -e .

Then from the PARMAR repository root:

    python tools/voki/gnm/export_gnm_expression_bank.py \
      --output dist/voki_gnm_expression_bank.npz \
      --seed 20261210

Optional expression subset:

    python tools/voki/gnm/export_gnm_expression_bank.py \
      --expressions happy,surprise,disgust,squint,smile_wide,pucker,wink_left,wink_right

The first run fetches the GNM Head v3 model weights from the upstream model
source and caches them locally. This step requires network access and can take
time. No personal photo or identity scan is used; the export starts from zero
identity coefficients and uses deterministic per-expression seeds.

## Output contract

The compressed NPZ contains:
- neutral vertices and triangle topology;
- per-expression vertex deltas and the 383-D sampled expression vectors;
- UV coordinates, joint positions/names/parents and skinning weights;
- vertex groups and mesh-component names;
- provenance and retargeting status metadata.

A separate automated test uses a fake GNM model and does not download model
weights:

    python -m unittest tools/voki/gnm/test_export_gnm_expression_bank.py

## Critical integration boundary

The generated expression deltas are tied to GNM's own vertex topology. They
must **not** be copied directly into NYRA, ALTHEA or RIVEN morph targets.
Those GLBs use different meshes and vertex ordering. A later retargeting stage
must establish identity/landmark alignment, register the GNM face surface to
the target face, transfer each expression deformation, preserve eyelid/eye/
teeth/tongue separation, and pass deformation plus visual QA before any
character manifest advertises an emotion.

This tool does not alter any character GLB, production runtime path, mobile
VOKKI screen, or existing character manifest.
