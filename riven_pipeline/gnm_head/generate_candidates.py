#!/usr/bin/env python3
"""Generate review-only GNM Head candidates; never promotes them to VOKKI runtime."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import numpy as np
from gnm.shape import gnm_numpy, semantic_sampler

CHARACTERS = {
    "RIVEN": {"gender": semantic_sampler.Gender.MALE, "seed": 731},
    "NYRA": {"gender": semantic_sampler.Gender.FEMALE, "seed": 732},
    "ALTHEA": {"gender": semantic_sampler.Gender.FEMALE, "seed": 733},
}

def build(name: str, out: Path, model, identities, expressions) -> dict:
    spec = CHARACTERS[name]
    rng = np.random.default_rng(spec["seed"])
    identity = identities.blend_identities(
        gender_weights={spec["gender"]: 1.0},
        ethnicity_weights={
            semantic_sampler.Ethnicity.MIDDLE_EASTERN: 0.25,
            semantic_sampler.Ethnicity.ASIAN: 0.25,
            semantic_sampler.Ethnicity.WHITE: 0.25,
            semantic_sampler.Ethnicity.BLACK: 0.25,
        },
        num_samples=1,
        rng=rng,
    )[0].astype(np.float32)
    neutral = np.asarray(model(identity=identity), dtype=np.float32)
    if neutral.ndim == 3:
        neutral = neutral[0]
    if neutral.shape != model.template_vertex_positions.shape:
        raise ValueError(f"{name}: unexpected vertex shape {neutral.shape}")

    expression_names = []
    expression_vertices = []
    for expression in semantic_sampler.Expression:
        vector = expressions.sample_expression(
            expression, num_samples=1,
            rng=np.random.default_rng(spec["seed"] + 1000 + int(expression)),
        )[0].astype(np.float32)
        vertices = np.asarray(model(identity=identity, expression=vector), dtype=np.float32)
        if vertices.ndim == 3:
            vertices = vertices[0]
        if vertices.shape != neutral.shape:
            raise ValueError(f"{name}: expression {expression.name} changed topology")
        expression_names.append(expression.name.lower())
        expression_vertices.append(vertices)

    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out / f"{name}.npz",
        neutral_vertices=neutral,
        expression_vertices=np.stack(expression_vertices),
        expression_names=np.asarray(expression_names),
        triangles=np.asarray(model.triangles, dtype=np.int32),
        triangle_uvs_udim=np.asarray(model.triangle_uvs_udim, dtype=np.float32),
        joint_positions=np.asarray(model.template_joint_positions, dtype=np.float32),
        joint_parent_indices=np.asarray(model.joint_parent_indices, dtype=np.int32),
        joint_names=np.asarray(model.joint_names),
        skinning_weights=np.asarray(model.skinning_weights, dtype=np.float32),
        identity=identity,
    )
    report = {
        "character": name,
        "source": "Google GNM Head v3",
        "source_commit": "905c9219a1c29387baea5319d95f6029fed44e8f",
        "license": "Apache-2.0 (source code; separately hosted model weights retain their own terms)",
        "vertices": int(len(neutral)),
        "triangles": int(len(model.triangles)),
        "joints": int(len(model.joint_names)),
        "expression_shapes": expression_names,
        "shape_key_count": len(expression_names),
        "body_mesh_included": False,
        "hair_or_clothing_included": False,
        "photorealistic_materials_included": False,
        "production_ready": False,
        "runtime_promotion": "PROHIBITED_PENDING_BODY_MATERIALS_RIG_AND_VISUAL_QA",
        "review_status": "TECHNICAL_HEAD_CANDIDATE_ONLY",
    }
    (out / f"{name}_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    model = gnm_numpy.GNM.from_remote(
        version=gnm_numpy.GNMMajorVersion.V3,
        variant=gnm_numpy.GNMVariant.HEAD,
    )
    identities = semantic_sampler.IdentitySampler()
    expressions = semantic_sampler.ExpressionSampler()
    reports = [build(name, args.out / name.lower(), model, identities, expressions)
               for name in CHARACTERS]
    (args.out / "GNM_HEAD_BENCHMARK.json").write_text(
        json.dumps({"status": "CANDIDATES_GENERATED", "production_ready": False,
                    "characters": reports}, indent=2) + "\n"
    )

if __name__ == "__main__":
    main()
