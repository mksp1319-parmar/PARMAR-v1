#!/usr/bin/env python3
"""Turn a GNM head NPZ into a review-only GLB with semantic facial shape keys."""
import argparse, json, math, sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector

PALETTES = {
    "RIVEN": (0.42, 0.29, 0.23, 1.0),
    "NYRA": (0.58, 0.39, 0.31, 1.0),
    "ALTHEA": (0.48, 0.35, 0.31, 1.0),
}

def reset_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for item in list(datablocks):
            if item.users == 0:
                datablocks.remove(item)

def add_camera_and_lights(scene, target):
    # GNM uses +Y as up and +Z as the facial-forward axis.
    # Aim at the generated head bounds rather than the world origin.
    target = Vector(target)
    camera_data = bpy.data.cameras.new("ReviewCamera")
    camera = bpy.data.objects.new("ReviewCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = target + Vector((0.0, 0.0, 2.4))
    camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 0.52
    scene.camera = camera
    for name, offset, energy, size in [
        ("Key", (-1.2, 1.4, 1.8), 650, 1.2),
        ("Fill", (1.4, 0.2, 1.4), 280, 1.0),
        ("Rim", (0.0, 1.0, -1.5), 500, 0.9),
    ]:
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.shape = "DISK"
        data.size = size
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.location = target + Vector(offset)
        obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--outdir", type=Path, required=True)
    parser.add_argument("--character", required=True, choices=PALETTES)
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    args = parser.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    data = np.load(args.input, allow_pickle=False)
    vertices = np.asarray(data["neutral_vertices"], dtype=np.float32)
    faces = np.asarray(data["triangles"], dtype=np.int32)
    expressions = np.asarray(data["expression_vertices"], dtype=np.float32)
    names = [str(x) for x in data["expression_names"].tolist()]
    if expressions.shape != (len(names), len(vertices), 3):
        raise ValueError("Expression morph array does not match neutral topology")

    reset_scene()
    mesh = bpy.data.meshes.new(args.character + "_GNM_Head")
    mesh.from_pydata(vertices.tolist(), [], faces.tolist())
    mesh.update()
    obj = bpy.data.objects.new(args.character + "_GNM_Head", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.shape_key_add(name="Basis")
    for index, name in enumerate(names):
        key = obj.shape_key_add(name="gnm_expr_" + name)
        key.data.foreach_set("co", expressions[index].reshape(-1).tolist())

    material = bpy.data.materials.new(args.character + "_Review_Skin")
    material.diffuse_color = PALETTES[args.character]
    material.use_nodes = True
    principled = material.node_tree.nodes.get("Principled BSDF")
    if principled:
        principled.inputs["Base Color"].default_value = PALETTES[args.character]
        principled.inputs["Roughness"].default_value = 0.48
        if "Subsurface Weight" in principled.inputs:
            principled.inputs["Subsurface Weight"].default_value = 0.08
    mesh.materials.append(material)

    scene = bpy.context.scene
    # Support both Blender 4.0 (BLENDER_EEVEE) and newer releases (BLENDER_EEVEE_NEXT).
    available_engines = {
        item.identifier
        for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    }
    if "BLENDER_EEVEE_NEXT" in available_engines:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    elif "BLENDER_EEVEE" in available_engines:
        scene.render.engine = "BLENDER_EEVEE"
    elif "CYCLES" in available_engines:
        scene.render.engine = "CYCLES"
    else:
        raise RuntimeError(
            "No supported Blender render engine found: " + ", ".join(sorted(available_engines))
        )
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(args.outdir / (args.character + "_head_preview.png"))
    scene.world.color = (0.025, 0.025, 0.03)
    bounds_center = (vertices.min(axis=0) + vertices.max(axis=0)) * 0.5
    add_camera_and_lights(scene, bounds_center)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.outdir / (args.character + "_head_candidate.blend")))
    bpy.ops.render.render(write_still=True)
    bpy.ops.export_scene.gltf(
        filepath=str(args.outdir / (args.character + "_head_candidate.glb")),
        export_format="GLB",
        export_morph=True,
        export_materials="EXPORT",
    )
    report = {
        "character": args.character,
        "asset": args.character + "_head_candidate.glb",
        "vertex_count": len(vertices),
        "triangle_count": len(faces),
        "facial_shape_key_count": len(names),
        "facial_shape_keys": ["gnm_expr_" + name for name in names],
        "body_included": False,
        "hair_included": False,
        "clothing_included": False,
        "body_rig_included": False,
        "photorealistic_skin_textures_included": False,
        "production_ready": False,
        "status": "REVIEW_ONLY_GNM_HEAD_CANDIDATE",
    }
    (args.outdir / (args.character + "_blender_report.json")).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
