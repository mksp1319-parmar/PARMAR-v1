# VOKKI Photorealistic Human Reconstruction

This directory owns the reconstruction briefs and candidate-generation gate for all 13 independent VOKKI characters.

## Target

Thirteen **fictional, visually distinct digital humans** at maximum photorealism. Every character is an equal peer; there are no fixed roles, job titles, ranks, permanent coordinator or hierarchy. The current GLBs are a technical starting point only; this plan does not describe them as photorealistic.

## Source of truth

- `identity_profiles.json`: approved fictional identity and appearance briefs.
- `characters/*.json`: existing ARA3D generator parameter files. Keep their stable seeds unless a reviewed identity change is approved.
- `validate_candidate.py`: structural candidate gate.
- `validate_identity_profiles.py`: consistency gate ensuring all 13 fictional identities are present, distinct and correctly paired with generator seeds. The validator rejects fixed-role fields.

## Production stages

1. **Identity lock** — preserve thirteen different face identities and silhouettes, eye colours, hair silhouettes, skin appearance and wardrobe directions in the profile.
2. **Head reconstruction** — high-resolution facial anatomy, ears, eyelids, lips, teeth and tongue; neutral likeness and expression review.
3. **Full body** — anatomically credible body, hands and feet; complete skeleton and skinning.
4. **Appearance** — high-resolution skin maps, physically based eye/teeth/hair materials, strand-based or groomed hair, physically based wardrobe.
5. **Facial performance** — bilateral blink, brow, cheek, jaw and lip controls; phoneme visemes; expression combinations and neutral reset.
6. **Motion** — eye tracking, gaze transitions, breathing, gestures, locomotion and retargeting.
7. **Runtime integration** — export GLB, map the established VOKKI runtime contract, preserve mobile UI and the existing waist-up desktop framing.
8. **Acceptance** — rendered front/three-quarter/profile close-ups, neutral and expression sheets, full-body turntable, speech-sync clip, rig diagnostics and browser performance test.

## Acceptance policy

- A workflow pass means only that its declared automated checks passed.
- A GLB structural pass is not a photorealism pass.
- GNM head-only candidates remain review-only until full-body geometry, materials, rigging, hair, clothing and runtime QA are complete.
- No candidate replaces the current runtime asset until visual review and all technical gates pass.
- Keep the underlying model full-body; VOKKI's UI crop must not delete lower-body geometry.

## Build

The `.github/workflows/voki-photorealism-benchmark.yml` is configured to create review candidates for all 13 identities and upload previews. The identity consistency check runs before candidate generation. Artifacts are review-only and do not auto-deploy or overwrite runtime GLBs.
