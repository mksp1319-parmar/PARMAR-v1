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
scene.render.resolution_x=2160; scene.render.resolution_y=3840; scene.render.resolution_percentage=100
scene.render.image_settings.color_mode="RGBA"
# Use a modern display transform and restrained studio lighting so the
# preview remains useful for judging skin, hair, and fabric instead of clipping.
available_transforms={item.name for item in scene.view_settings.bl_rna.properties["view_transform"].enum_items}
scene.view_settings.view_transform="AgX" if "AgX" in available_transforms else "Standard"
scene.view_settings.look="Medium High Contrast"
scene.view_settings.exposure=-0.5
scene.view_settings.gamma=1.0
scene.render.image_settings.file_format="PNG"
scene.render.image_settings.color_depth="8"
scene.render.film_transparent=False
if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
    scene.eevee.taa_render_samples=128
scene.render.image_settings.compression=15
coords=[o.matrix_world @ Vector(corner) for o in objects for corner in o.bound_box]
mins=Vector((min(v[i] for v in coords) for i in range(3))); maxs=Vector((max(v[i] for v in coords) for i in range(3)))
center=(mins+maxs)*0.5; height=max(maxs.z-mins.z,1.0)
cam_data=bpy.data.cameras.new(f"{name}_Preview_Camera"); cam=bpy.data.objects.new(f"{name}_Preview_Camera",cam_data); scene.collection.objects.link(cam)
cam.location=center+Vector((height*0.12,-height*2.4,height*0.07)); cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler(); cam_data.type="ORTHO"; cam_data.ortho_scale=height*1.28; scene.camera=cam
for light_name,loc,power,size in [("Key",(-height,-height,height*1.5),220,height*0.85),("Fill",(height,-height*0.2,height*0.7),90,height*0.7),("Rim",(0,height,height*1.2),160,height*0.65)]:
 d=bpy.data.lights.new(light_name,"AREA"); d.energy=power; d.shape="DISK"; d.size=size; o=bpy.data.objects.new(light_name,d); scene.collection.objects.link(o); o.location=center+Vector(loc); o.rotation_euler=(center-o.location).to_track_quat("-Z","Y").to_euler()
scene.world.color=(0.025,0.025,0.03)
scene.render.filepath=str(outdir/f"{name}_preview_blender.png")
bpy.ops.wm.save_as_mainfile(filepath=str(outdir/f"{name}.blend"))
bpy.ops.render.render(write_still=True)

# Render a dedicated face close-up for human-likeness review. This is a
# diagnostic render, not a photorealism approval or a change to the GLB.
full_res=(scene.render.resolution_x, scene.render.resolution_y)
full_scale=cam_data.ortho_scale
head_target=center+Vector((0,0,height*0.43))
cam.location=head_target+Vector((height*0.04,-height*0.72,height*0.04))
cam.rotation_euler=(head_target-cam.location).to_track_quat("-Z","Y").to_euler()
cam_data.ortho_scale=height*0.27
scene.render.resolution_x=2160; scene.render.resolution_y=2160
scene.render.filepath=str(outdir/f"{name}_face_closeup.png")
bpy.ops.render.render(write_still=True)
# Restore the full-body camera/render settings before saving the editable scene.
cam.location=center+Vector((height*0.12,-height*2.4,height*0.07))
cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler()
cam_data.ortho_scale=full_scale
scene.render.resolution_x,scene.render.resolution_y=full_res
scene.render.filepath=str(outdir/f"{name}_preview_blender.png")
report={"character":name,"blend_file":str(outdir/f"{name}.blend"),"render_file":str(outdir/f"{name}_preview_blender.png"),"mesh_objects":len(objects),"armatures":sum(o.type=="ARMATURE" for o in scene.objects),"morph_meshes":sum(bool(getattr(o.data,"shape_keys",None)) for o in objects),"actions":len(bpy.data.actions),"blender_version":bpy.app.version_string,"full_body_resolution":[2160,3840],"face_closeup_resolution":[2160,2160],"resolution_class":"4K_vertical_full_body_plus_4K_square_face"}
(outdir/f"{name}_blender_report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
