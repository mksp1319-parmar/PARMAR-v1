# VOKKI facial morph inventory audit

This is a read-only inspection tool for existing VOKKI GLB assets. It inventories
named facial morph targets and checks exact matches against the 15 canonical
speech-viseme names already enforced by the VOKKI runtime.

## Run

From the repository root:

```bash
python riven_pipeline/mhr/inspect_voki_morphs.py PARMAR/interface/static/assets/voki/nyra/NYRA.glb --output /tmp/nyra-face-audit.json
python riven_pipeline/mhr/inspect_voki_morphs.py PARMAR/interface/static/assets/voki/althea/ALTHEA.glb --output /tmp/althea-face-audit.json
```

The report includes the complete named morph inventory, counts of unnamed
targets, and non-authoritative name-based candidates for blink, gaze, jaw,
smile, brow and mouth controls. Candidate lists are inspection hints only;
they are never automatically copied into a character manifest.

A viseme is reported as present only when its exact canonical GLB target name
exists. Similar-looking names are not treated as equivalent. This prevents
false lip-sync claims and avoids damaging existing face controls.

## Tests

```bash
python -m unittest discover -s riven_pipeline/mhr/tests -v
```

The tool does not modify GLBs, manifests, generated assets, the mobile VOKKI
screen, or desktop runtime behavior.
