#!/usr/bin/env python3
"""Validate all 13 independent, role-free VOKKI fictional identity briefs."""
from __future__ import annotations
import argparse, json
from pathlib import Path

EXPECTED = {
    "RIVEN", "NYRA", "ALTHEA", "JAVIAN", "NIKUSH", "AVIKA", "SPARK",
    "ARVIAN", "ELARA", "PRAM", "SIENA", "NEXRA", "KIARA",
}
DISTINCT_FIELDS = ("eyes", "hair")
# Ara3D generator convention confirmed by the approved ARVIAN/NEXRA configs:
# 1 = masculine, 0 = feminine.
PRESENTATION_TO_GENERATOR_GENDER = {"masculine": 1, "feminine": 0}

def validate(root: Path) -> dict:
    profiles = json.loads((root / "identity_profiles.json").read_text(encoding="utf-8"))
    characters = profiles.get("characters", {})
    errors = []
    if set(characters) != EXPECTED:
        errors.append(f"Expected exactly {sorted(EXPECTED)}; found {sorted(characters)}")
    seen = {field: {} for field in DISTINCT_FIELDS}
    results = []
    for name in sorted(EXPECTED & set(characters)):
        spec = characters[name]
        forbidden = {"role", "designation", "rank", "authority", "permanent_role"} & set(spec)
        if forbidden:
            errors.append(f"{name}: fixed-role fields are forbidden: {sorted(forbidden)}")
        config_path = root / "characters" / f"{name.lower()}.json"
        if not config_path.is_file():
            errors.append(f"{name}: generator config missing: {config_path}")
            continue
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if config.get("name") != name:
            errors.append(f"{name}: generator config name mismatch")
        if config.get("seed") != spec.get("seed"):
            errors.append(f"{name}: identity seed does not match generator config")
        presentation = str(spec.get("presentation", "")).strip().casefold()
        expected_gender = PRESENTATION_TO_GENERATOR_GENDER.get(presentation)
        if expected_gender is None:
            errors.append(f"{name}: unsupported or missing presentation value '{presentation}'")
        elif config.get("gender") != expected_gender:
            errors.append(
                f"{name}: presentation '{presentation}' requires generator gender "
                f"{expected_gender}; found {config.get('gender')!r}"
            )
        for field in DISTINCT_FIELDS:
            value = str(spec.get(field, "")).strip().casefold()
            if not value:
                errors.append(f"{name}: missing distinct identity field '{field}'")
            elif value in seen[field]:
                errors.append(f"{name}: {field} duplicates {seen[field][value]}")
            else:
                seen[field][value] = name
        required = ("face_design", "eyes", "hair", "skin", "body", "wardrobe", "signature")
        for field in required:
            if not str(spec.get(field, "")).strip():
                errors.append(f"{name}: missing identity brief field '{field}'")
        if config.get("rig") != "game" or not config.get("animations"):
            errors.append(f"{name}: humanoid rig and animation generation must be enabled")
        if not config.get("faceShapes") or not config.get("speechShapes") or not config.get("faceBones"):
            errors.append(f"{name}: facial and speech deformation features must be enabled")
        results.append({
            "character": name,
            "seed": spec.get("seed"),
            "presentation": presentation,
            "generator_gender": config.get("gender"),
            "generator_config": str(config_path),
            "identity_brief_complete": all(str(spec.get(k, "")).strip() for k in required),
            "fixed_role": False,
        })
    return {
        "status": "PASS" if not errors else "FAIL",
        "quality_target": profiles.get("quality_target"),
        "character_count": len(results),
        "expected_character_count": len(EXPECTED),
        "characters": results,
        "errors": errors,
        "note": "Identity/config consistency only; it does not validate rendered realism, full-body geometry, rig deformation or live runtime behavior.",
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = validate(args.root)
    rendered = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    if report["status"] != "PASS":
        raise SystemExit(2)

if __name__ == "__main__":
    main()
