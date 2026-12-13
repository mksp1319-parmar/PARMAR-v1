#!/usr/bin/env python3
"""Validate VOKKI fictional identity briefs against the existing generator configs."""
from __future__ import annotations
import argparse, json
from pathlib import Path

EXPECTED = {"RIVEN", "NYRA", "ALTHEA"}
DISTINCT_FIELDS = ("eyes", "hair")

def validate(root: Path) -> dict:
    profile_path = root / "identity_profiles.json"
    profiles = json.loads(profile_path.read_text(encoding="utf-8"))
    characters = profiles.get("characters", {})
    errors = []
    if set(characters) != EXPECTED:
        errors.append(f"Expected exactly {sorted(EXPECTED)}; found {sorted(characters)}")
    seen = {field: {} for field in DISTINCT_FIELDS}
    results = []
    for name in sorted(EXPECTED & set(characters)):
        spec = characters[name]
        config_path = root / "characters" / f"{name.lower()}.json"
        if not config_path.is_file():
            errors.append(f"{name}: generator config missing: {config_path}")
            continue
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if config.get("name") != name:
            errors.append(f"{name}: generator config name mismatch")
        if config.get("seed") != spec.get("seed"):
            errors.append(f"{name}: identity seed does not match generator config")
        for field in DISTINCT_FIELDS:
            value = str(spec.get(field, "")).strip().casefold()
            if not value:
                errors.append(f"{name}: missing distinct identity field '{field}'")
            elif value in seen[field]:
                errors.append(f"{name}: {field} duplicates {seen[field][value]}")
            else:
                seen[field][value] = name
        for field in ("face_design", "skin", "body", "wardrobe", "signature"):
            if not str(spec.get(field, "")).strip():
                errors.append(f"{name}: missing identity brief field '{field}'")
        results.append({"character": name, "seed": spec.get("seed"),
                        "generator_config": str(config_path),
                        "identity_brief_complete": all(str(spec.get(k, "")).strip()
                            for k in ("face_design", "eyes", "hair", "skin", "body", "wardrobe", "signature"))})
    return {"status": "PASS" if not errors else "FAIL",
            "quality_target": profiles.get("quality_target"),
            "character_count": len(results), "characters": results, "errors": errors,
            "note": "Identity brief validation only; it does not validate rendered visual realism."}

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
