import bpy, sys, json
from mathutils import Vector
from pathlib import Path
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(k, default=None): return argv[argv.index(k)+1] if k in argv else default
src, outdir = Path(arg("--input")), Path(arg("--outdir", "dist"))
name = arg("--name", "Character").upper()
if name not in {"NYRA", "ALTHEA"}: raise SystemExit("Use --name NYRA or ALTHEA")
outdir.mkdir(parents=True, exist_ok=True)
if not src.exists(): raise SystemExit(f"Missing GLB: {src}")
bpy.ops.preferences.addon_enable(module="io_scene_gltf2")
bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.gltf(filepath=str(src))
scene=bpy.context.scene
objects=[o for o in scene.objects if o.type=="MESH"]
if not objects: raise SystemExit("Imported GLB contains no mesh objects")
engine_ids={item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}; scene.render.engine="BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engine_ids else "BLENDER_EEVEE"
scene.render.resolution_x=1200; scene.render.resolution_y=1600; scene.render.resolution_percentage=100
scene.render.image_settings.color_mode="RGBA"
# Use a modern display transform and restrained studio lighting so the
# preview remains useful for judging skin, hair, and fabric instead of clipping.
available_transforms={item.name for item in scene.view_settings.bl_rna.properties["view_transform"].enum_items}
scene.view_settings.view_transform="AgX" if "AgX" in available_transforms else "Standard"
scene.view_settings.look="Medium High Contrast"
scene.view_settings.exposure=-0.5
scene.view_settings.gamma=1.0
scene.render.image_settings.file_format="PNG"
coords=[o.matrix_world @ Vector(corner) for o in objects for corner in o.bound_box]
mins=Vector((min(v[i] for v in coords) for i in range(3))); maxs=Vector((max(v[i] for v in coords) for i in range(3)))
center=(mins+maxs)*0.5; height=max(maxs.z-mins.z,1.0)
cam_data=bpy.data.cameras.new(f"{name}_Preview_Camera"); cam=bpy.data.objects.new(f"{name}_Preview_Camera",cam_data); scene.collection.objects.link(cam)
cam.location=center+Vector((height*0.12,-height*2.4,height*0.07)); cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler(); cam_data.type="ORTHO"; cam_data.ortho_scale=height*1.28; scene.camera=cam
for light_name,loc,power,size in [("Key",(-height,-height,height*1.5),220,height*0.85),("Fill",(height,-height*0.2,height*0.7),90,height*0.7),("Rim",(0,height,height*1.2),160,height*0.65)]:
 d=bpy.data.lights.new(light_name,"AREA"); d.energy=power; d.shape="DISK"; d.size=size; o=bpy.data.objects.new(light_name,d); scene.collection.objects.link(o); o.location=center+Vector(loc); o.rotation_euler=(center-o.location).to_track_quat("-Z","Y").to_euler()
scene.world.color=(0.025,0.025,0.03)
scene.render.filepath=str(outdir/f"{name}_preview_blender.png")
bpy.ops.render.render(write_still=True)

# Render every authored speech-viseme as a close-up acceptance artifact.
viseme_names=["viseme_CH","viseme_DD","viseme_E","viseme_FF","viseme_I","viseme_O","viseme_PP","viseme_RR","viseme_SS","viseme_TH","viseme_U","viseme_aa","viseme_kk","viseme_nn"]
# glTF import names meshes after their source nodes; do not assume a mesh is named "Body".
# Select the mesh that actually owns the complete canonical viseme set.
body_candidates=[o for o in objects if o.data.shape_keys is not None]
body=next((o for o in body_candidates if set(viseme_names).issubset({k.name for k in o.data.shape_keys.key_blocks})),None)
if body is None:
    found={o.name:[k.name for k in o.data.shape_keys.key_blocks] for o in body_candidates}
    raise SystemExit(f"No imported mesh contains all canonical speech-viseme shape keys: {found}")
key_blocks=body.data.shape_keys.key_blocks
missing_visemes=[viseme for viseme in viseme_names if viseme not in key_blocks]
if missing_visemes:
    raise SystemExit(f"Missing imported speech-viseme shape keys: {missing_visemes}")
viseme_dir=outdir/"visemes"
viseme_dir.mkdir(parents=True,exist_ok=True)
original_resolution=(scene.render.resolution_x,scene.render.resolution_y)
original_ortho=cam_data.ortho_scale
original_location=cam.location.copy()
original_rotation=cam.rotation_euler.copy()
face_focus=center+Vector((0,0,height*0.34))
cam.location=face_focus+Vector((height*0.12,-height*2.4,height*0.07))
cam.rotation_euler=(face_focus-cam.location).to_track_quat("-Z","Y").to_euler()
cam_data.ortho_scale=height*0.30
scene.render.resolution_x=640
scene.render.resolution_y=640
for viseme in viseme_names:
    for candidate in viseme_names:
        key_blocks[candidate].value=0.0
    key_blocks[viseme].value=1.0
    scene.render.filepath=str(viseme_dir/f"{viseme}.png")
    bpy.ops.render.render(write_still=True)
for viseme in viseme_names:
    key_blocks[viseme].value=0.0
scene.render.resolution_x,scene.render.resolution_y=original_resolution
cam_data.ortho_scale=original_ortho
cam.location=original_location
cam.rotation_euler=original_rotation
scene.render.filepath=str(outdir/f"{name}_preview_blender.png")
bpy.ops.wm.save_as_mainfile(filepath=str(outdir/f"{name}.blend"))
report={"character":name,"blend_file":str(outdir/f"{name}.blend"),"render_file":str(outdir/f"{name}_preview_blender.png"),"mesh_objects":len(objects),"armatures":sum(o.type=="ARMATURE" for o in scene.objects),"morph_meshes":sum(bool(getattr(o.data,"shape_keys",None)) for o in objects),"actions":len(bpy.data.actions),"speech_viseme_shape_count":len(viseme_names),"viseme_preview_count":len(list(viseme_dir.glob("*.png"))),"blender_version":bpy.app.version_string}
(outdir/f"{name}_blender_report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
