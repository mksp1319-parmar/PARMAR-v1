#!/usr/bin/env python3
"""Render isolated facial-expression evidence from a generated VOKKI GLB candidate.

This creates diagnostic PNGs only. It never edits or re-exports the source GLB.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import bpy
from mathutils import Vector

EXPRESSIONS = (
    "browInnerUp", "eyeBlinkLeft", "eyeBlinkRight", "jawOpen",
    "mouthFrown", "mouthPucker", "mouthSmile",
)

def args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--outdir", required=True, type=Path)
    parser.add_argument("--name", required=True)
    return parser.parse_args(bpy.context.preferences is not None and
                              __import__("sys").argv[__import__("sys").argv.index("--") + 1:]
                              if "--" in __import__("sys").argv else [])

def main():
    a = args()
    name = a.name.upper()
    a.outdir.mkdir(parents=True, exist_ok=True)
    if not a.input.is_file():
        raise SystemExit(f"Candidate GLB missing: {a.input}")
    bpy.ops.preferences.addon_enable(module="io_scene_gltf2")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(a.input))
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        raise SystemExit("Candidate contains no mesh objects")

    key_blocks = {}
    for obj in meshes:
        shape_keys = getattr(obj.data, "shape_keys", None)
        if shape_keys:
            for block in shape_keys.key_blocks:
                key_blocks.setdefault(block.name, []).append(block)
    missing = sorted(set(EXPRESSIONS) - set(key_blocks))
    if missing:
        raise SystemExit("Missing expression shape keys: " + ", ".join(missing))

    corners = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    mins = Vector((min(v[i] for v in corners) for i in range(3)))
    maxs = Vector((max(v[i] for v in corners) for i in range(3)))
    center = (mins + maxs) * 0.5
    height = max(maxs.z - mins.z, 1.0)
    target = center + Vector((0, 0, height * 0.43))

    camera_data = bpy.data.cameras.new(f"{name}_ExpressionReviewCamera")
    camera = bpy.data.objects.new(f"{name}_ExpressionReviewCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = target + Vector((height * 0.035, -height * 0.78, height * 0.025))
    camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = height * 0.29
    scene.camera = camera

    for light_name, loc, power, size in (
        ("ExpressionKey", (-height * 0.32, -height * 0.55, height * 0.58), 420, height * 0.42),
        ("ExpressionFill", (height * 0.42, -height * 0.35, height * 0.22), 180, height * 0.48),
        ("ExpressionRim", (0, height * 0.42, height * 0.45), 260, height * 0.38),
    ):
        data = bpy.data.lights.new(light_name, "AREA")
        data.energy = power
        data.shape = "DISK"
        data.size = size
        obj = bpy.data.objects.new(light_name, data)
        scene.collection.objects.link(obj)
        obj.location = target + Vector(loc)
        obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()

    engine_ids = {item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engine_ids else "BLENDER_EEVEE"
    transforms = {item.name for item in scene.view_settings.bl_rna.properties["view_transform"].enum_items}
    scene.view_settings.view_transform = "AgX" if "AgX" in transforms else "Standard"
    scene.view_settings.look = "Medium High Contrast"
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.film_transparent = False
    scene.world.color = (0.025, 0.025, 0.03)
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 96

    rendered = []
    for expression in EXPRESSIONS:
        for blocks in key_blocks.values():
            for block in blocks:
                block.value = 0.0
        for block in key_blocks[expression]:
            block.value = 1.0
        scene.render.filepath = str(a.outdir / f"{name}_expression_{expression}.png")
        bpy.ops.render.render(write_still=True)
        rendered.append({"expression": expression, "file": scene.render.filepath, "weight": 1.0})

    report = {
        "character": name,
        "source_candidate": str(a.input),
        "source_glb_modified": False,
        "rendered_expression_count": len(rendered),
        "required_expression_count": len(EXPRESSIONS),
        "expressions": rendered,
        "status": "PASS" if len(rendered) == len(EXPRESSIONS) else "FAIL",
        "review_note": "Diagnostic renders only; human visual review is required.",
    }
    (a.outdir / f"{name}_expression_review.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)

if __name__ == "__main__":
    main()
