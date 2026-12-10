#!/usr/bin/env python3
"""Render one diagnostic frame for every required VOKKI speech viseme."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
import bpy
from mathutils import Vector

VISEMES = ["viseme_CH","viseme_DD","viseme_E","viseme_FF","viseme_I","viseme_O","viseme_PP","viseme_RR","viseme_SS","viseme_TH","viseme_U","viseme_aa","viseme_kk","viseme_nn"]

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--outdir", required=True, type=Path)
    parser.add_argument("--name", required=True)
    cli = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return parser.parse_args(cli)

def main():
    args = parse_args()
    name = args.name.upper()
    args.outdir.mkdir(parents=True, exist_ok=True)
    if not args.input.is_file():
        raise SystemExit(f"Candidate GLB missing: {args.input}")
    bpy.ops.preferences.addon_enable(module="io_scene_gltf2")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(args.input))
    scene = bpy.context.scene
    meshes = [obj for obj in scene.objects if obj.type == "MESH"]
    if not meshes:
        raise SystemExit("Candidate contains no mesh objects")
    keys = {}
    for obj in meshes:
        shape_keys = getattr(obj.data, "shape_keys", None)
        if shape_keys:
            for block in shape_keys.key_blocks:
                keys.setdefault(block.name, []).append(block)
    missing = sorted(set(VISEMES) - set(keys))
    if missing:
        raise SystemExit("Missing speech viseme shape keys: " + ", ".join(missing))
    corners = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    mins = Vector((min(v[i] for v in corners) for i in range(3)))
    maxs = Vector((max(v[i] for v in corners) for i in range(3)))
    center = (mins + maxs) * 0.5
    height = max(maxs.z - mins.z, 1.0)
    target = center + Vector((0, 0, height * 0.43))
    cam_data = bpy.data.cameras.new(f"{name}_VisemeCamera")
    camera = bpy.data.objects.new(f"{name}_VisemeCamera", cam_data)
    scene.collection.objects.link(camera)
    camera.location = target + Vector((height * 0.035, -height * 0.78, height * 0.025))
    camera.rotation_euler = (target-camera.location).to_track_quat("-Z","Y").to_euler()
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = height * 0.29
    scene.camera = camera
    for light_name, offset, energy, size in (
        ("VisemeKey",(-.32,-.55,.58),420,.42),
        ("VisemeFill",(.42,-.35,.22),180,.48),
        ("VisemeRim",(0,.42,.45),260,.38),
    ):
        data=bpy.data.lights.new(light_name,"AREA")
        data.energy=energy
        data.shape="DISK"
        data.size=height*size
        obj=bpy.data.objects.new(light_name,data)
        scene.collection.objects.link(obj)
        obj.location=target+Vector(tuple(height*x for x in offset))
        obj.rotation_euler=(target-obj.location).to_track_quat("-Z","Y").to_euler()
    engine_ids={item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    scene.render.engine="BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engine_ids else "BLENDER_EEVEE"
    transforms={item.name for item in scene.view_settings.bl_rna.properties["view_transform"].enum_items}
    scene.view_settings.view_transform="AgX" if "AgX" in transforms else "Standard"
    scene.view_settings.look="Medium High Contrast"
    scene.render.resolution_x=1024
    scene.render.resolution_y=1024
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    scene.render.image_settings.color_depth="8"
    scene.world.color=(.025,.025,.03)
    if hasattr(scene,"eevee") and hasattr(scene.eevee,"taa_render_samples"):
        scene.eevee.taa_render_samples=96
    rendered=[]
    for viseme in VISEMES:
        for group in keys.values():
            for block in group:
                block.value=0.0
        for block in keys[viseme]:
            block.value=1.0
        output=args.outdir/f"{name}_viseme_{viseme}.png"
        scene.render.filepath=str(output)
        bpy.ops.render.render(write_still=True)
        rendered.append({"viseme":viseme,"file":str(output),"weight":1.0})
    report={
      "character":name,"source_candidate":str(args.input),
      "source_glb_modified":False,"rendered_viseme_count":len(rendered),
      "required_viseme_count":len(VISEMES),"visemes":rendered,
      "neutral_silence":"all speech viseme weights zero",
      "status":"PASS" if len(rendered)==len(VISEMES) else "FAIL",
      "review_note":"Diagnostic stills only; audio-synchronised human review remains required."
    }
    (args.outdir/f"{name}_viseme_review.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    if report["status"]!="PASS":
        raise SystemExit(1)

if __name__=="__main__":
    main()
