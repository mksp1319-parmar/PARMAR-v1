#!/usr/bin/env python3
"""Export deterministic GNM Head semantic expression samples for offline retargeting.

This is an authoring tool, not a production runtime dependency. It creates a
same-topology neutral mesh plus per-expression vertex deltas from GNM Head.
Those deltas are NOT directly compatible with NYRA/ALTHEA/RIVEN GLBs until a
separate, validated surface-registration/retargeting step is completed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np


def _as_float_array(value: Any, label: str) -> np.ndarray:
    array = np.asarray(value, dtype=np.float32)
    if not np.isfinite(array).all():
        raise ValueError(f"{label} contains non-finite values.")
    return array


def build_expression_bank(
    gnm: Any,
    sampler: Any,
    expression_enum: Any,
    expression_names: list[str] | tuple[str, ...],
    seed: int = 20261210,
) -> dict[str, np.ndarray]:
    """Builds a deterministic expression bank against one neutral GNM identity."""
    names = tuple(str(name).strip().lower() for name in expression_names)
    if not names or any(not name for name in names):
        raise ValueError("At least one non-empty expression name is required.")
    if len(set(names)) != len(names):
        raise ValueError("Expression names must be unique.")

    identity = np.zeros((gnm.identity_dim,), dtype=np.float32)
    neutral_expression = np.zeros((gnm.expression_dim,), dtype=np.float32)
    rotations = np.zeros((gnm.num_joints, 3), dtype=np.float32)
    translation = np.zeros((3,), dtype=np.float32)

    neutral_vertices = _as_float_array(
        gnm(
            identity=identity,
            expression=neutral_expression,
            rotations=rotations,
            translation=translation,
        ),
        "neutral vertices",
    )
    if neutral_vertices.ndim != 2 or neutral_vertices.shape[1] != 3:
        raise ValueError("GNM must return neutral vertices with shape (V, 3).")

    deltas: list[np.ndarray] = []
    vectors: list[np.ndarray] = []
    for index, name in enumerate(names):
        enum_key = name.upper()
        try:
            expression_label = expression_enum[enum_key]
        except (KeyError, TypeError) as error:
            raise ValueError(f"Unknown GNM expression label: {name}") from error

        sampled = _as_float_array(
            sampler.sample_expression(
                expression_label,
                num_samples=1,
                rng=np.random.default_rng(seed + index),
            ),
            f"{name} expression vector",
        )
        if sampled.shape != (1, gnm.expression_dim):
            raise ValueError(
                f"{name} sampler output must have shape "
                f"(1, {gnm.expression_dim}); received {sampled.shape}."
            )
        expression_vector = sampled[0]
        vertices = _as_float_array(
            gnm(
                identity=identity,
                expression=expression_vector,
                rotations=rotations,
                translation=translation,
            ),
            f"{name} vertices",
        )
        if vertices.shape != neutral_vertices.shape:
            raise ValueError(
                f"{name} vertices shape {vertices.shape} does not match "
                f"neutral shape {neutral_vertices.shape}."
            )
        delta = vertices - neutral_vertices
        if not np.any(np.abs(delta) > 1e-8):
            raise ValueError(
                f"{name} produced no measurable deformation; refusing to "
                "publish an empty expression target."
            )
        deltas.append(delta)
        vectors.append(expression_vector)

    triangles = np.asarray(gnm.triangles, dtype=np.int32)
    if triangles.ndim != 2 or triangles.shape[1] != 3:
        raise ValueError("GNM triangle topology must have shape (T, 3).")
    if triangles.size and (triangles.min() < 0 or triangles.max() >= len(neutral_vertices)):
        raise ValueError("GNM triangle topology references an invalid vertex.")

    vertex_uvs = _as_float_array(gnm.vertex_uvs, "vertex UVs")
    if vertex_uvs.shape != (len(neutral_vertices), 2):
        raise ValueError("GNM vertex UVs must have shape (V, 2).")

    return {
        "neutral_vertices": neutral_vertices,
        "triangles": triangles,
        "vertex_uvs": vertex_uvs,
        "expression_names": np.asarray(names, dtype=np.str_),
        "expression_vectors": np.stack(vectors).astype(np.float32),
        "expression_deltas": np.stack(deltas).astype(np.float32),
        "joint_positions": _as_float_array(gnm.template_joint_positions, "joint positions"),
        "skinning_weights": _as_float_array(gnm.skinning_weights, "skinning weights"),
        "joint_names": np.asarray(gnm.joint_names, dtype=np.str_),
        "joint_parent_indices": np.asarray(gnm.joint_parent_indices, dtype=np.int32),
        "vertex_group_names": np.asarray(gnm.vertex_group_names, dtype=np.str_),
        "vertex_groups": _as_float_array(gnm.vertex_groups, "vertex groups"),
        "mesh_component_names": np.asarray(gnm.mesh_component_names, dtype=np.str_),
        "metadata_json": np.asarray(
            json.dumps(
                {
                    "schema_version": 1,
                    "source": "Google GNM Head",
                    "source_license": "Apache-2.0",
                    "model_version": str(gnm.version),
                    "model_variant": str(gnm.variant),
                    "seed": int(seed),
                    "expression_count": len(names),
                    "vertex_count": int(len(neutral_vertices)),
                    "triangle_count": int(len(triangles)),
                    "expression_dimension": int(gnm.expression_dim),
                    "identity_policy": "zero identity coefficients; no personal image or identity fitting",
                    "retargeting_status": "NOT RETARGETED; GNM topology differs from PARMAR character GLBs",
                },
                sort_keys=True,
            ),
            dtype=np.str_,
        ),
    }


def export_expression_bank(
    output_path: str | Path,
    gnm: Any,
    sampler: Any,
    expression_enum: Any,
    expression_names: list[str] | tuple[str, ...],
    seed: int = 20261210,
) -> Path:
    """Builds and writes a compressed NPZ expression bank."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    bank = build_expression_bank(
        gnm=gnm,
        sampler=sampler,
        expression_enum=expression_enum,
        expression_names=expression_names,
        seed=seed,
    )
    np.savez_compressed(output, **bank)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="dist/voki_gnm_expression_bank.npz")
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument(
        "--expressions",
        default="surprise,disgust,suck,compress_face,stretch_face,happy,squint,"
        "platysma,blow,funneler,smile_wide,corners_down,pucker,wink_left,"
        "wink_right,mouth_left,mouth_right,lips_roll_in,snarl,tongue_center",
        help="Comma-separated GNM semantic expression labels.",
    )
    parser.add_argument(
        "--cache-dir",
        default=None,
        help="Optional GNM model cache directory; model data is fetched on first use.",
    )
    args = parser.parse_args()

    try:
        from gnm.shape import gnm_numpy
        from gnm.shape import semantic_sampler
        from gnm.shape.data.versions import gnm_specs
    except ImportError as error:
        raise SystemExit(
            "GNM dependencies are unavailable. Install the GNM repository in an "
            "isolated Python 3.13 environment before running this authoring tool."
        ) from error

    gnm = gnm_numpy.GNM.from_remote(
        version=gnm_specs.GNMMajorVersion.V3,
        variant=gnm_specs.GNMVariant.HEAD,
        cache_dir=args.cache_dir,
    )
    sampler = semantic_sampler.ExpressionSampler()
    names = [name.strip().lower() for name in args.expressions.split(",") if name.strip()]
    output = export_expression_bank(
        output_path=args.output,
        gnm=gnm,
        sampler=sampler,
        expression_enum=semantic_sampler.Expression,
        expression_names=names,
        seed=args.seed,
    )
    print(
        f"Exported {len(names)} expressions across "
        f"{gnm.num_vertices} GNM vertices to {output}"
    )
    print(
        "This bank is an isolated GNM head asset. It is not yet mapped to "
        "NYRA, ALTHEA, or RIVEN."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
