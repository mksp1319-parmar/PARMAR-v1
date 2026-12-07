import bpy, sys, json
from mathutils import Vector
from pathlib import Path
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(k, default=None): return argv[argv.index(k)+1] if k in argv else default
src, outdir = Path(arg("--input")), Path(arg("--outdir", "dist"))
outdir.mkdir(parents=True, exist_ok=True)
if not src.exists(): raise SystemExit(f"Missing GLB: {src}")
bpy.ops.preferences.addons.enable(module="io_scene_gltf2")
bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
bpy.ops.import_scene.gltf(filepath=str(src))
scene=bpy.context.scene
objects=[o for o in scene.objects if o.type=="MESH"]
if not objects: raise SystemExit("Imported GLB contains no mesh objects")
engine_ids={item.identifier for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}; scene.render.engine="BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engine_ids else "BLENDER_EEVEE"
scene.render.resolution_x=1200; scene.render.resolution_y=1600; scene.render.resolution_percentage=100
scene.render.image_settings.file_format="PNG"
coords=[o.matrix_world @ Vector(corner) for o in objects for corner in o.bound_box]
mins=Vector((min(v[i] for v in coords) for i in range(3))); maxs=Vector((max(v[i] for v in coords) for i in range(3)))
center=(mins+maxs)*0.5; height=max(maxs.z-mins.z,1.0)
cam_data=bpy.data.cameras.new("RIVEN_Preview_Camera"); cam=bpy.data.objects.new("RIVEN_Preview_Camera",cam_data); scene.collection.objects.link(cam)
cam.location=center+Vector((height*0.22,-height*2.8,height*0.12)); cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler(); cam_data.lens=55; scene.camera=cam
for name,loc,power,size in [("Key",(-height,-height,height*1.5),1500,height),("Fill",(height,-height*0.2,height*0.7),900,height*0.8),("Rim",(0,height,height*1.2),1700,height*0.7)]:
 d=bpy.data.lights.new(name,"AREA"); d.energy=power; d.shape="DISK"; d.size=size; o=bpy.data.objects.new(name,d); scene.collection.objects.link(o); o.location=center+Vector(loc); o.rotation_euler=(center-o.location).to_track_quat("-Z","Y").to_euler()
scene.world.color=(0.08,0.08,0.08)
scene.render.filepath=str(outdir/"RIVEN_preview_blender.png")
bpy.ops.wm.save_as_mainfile(filepath=str(outdir/"RIVEN.blend"))
bpy.ops.render.render(write_still=True)
report={"blend_file":str(outdir/"RIVEN.blend"),"render_file":str(outdir/"RIVEN_preview_blender.png"),"mesh_objects":len(objects),"armatures":sum(o.type=="ARMATURE" for o in scene.objects),"morph_meshes":sum(bool(getattr(o.data,"shape_keys",None)) for o in objects),"actions":len(bpy.data.actions),"blender_version":bpy.app.version_string}
(outdir/"RIVEN_blender_report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
