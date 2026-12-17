#!/usr/bin/env python3
"""Render review-only, one-at-a-time GLB facial morph diagnostics in Blender."""
from __future__ import annotations
import argparse, json, math, re, sys, time
from array import array
from pathlib import Path

EXPRESSIONS=("browInnerUp","eyeBlinkLeft","eyeBlinkRight","jawOpen","mouthFrown","mouthPucker","mouthSmile")
VISEMES=("viseme_CH","viseme_DD","viseme_E","viseme_FF","viseme_I","viseme_O","viseme_PP","viseme_RR","viseme_SS","viseme_TH","viseme_U","viseme_aa","viseme_kk","viseme_nn")

def pixel_difference(reference,candidate,epsilon=1e-5):
    if len(reference)!=len(candidate): raise ValueError("Pixel buffers must have equal lengths")
    if not reference: raise ValueError("Pixel buffers must not be empty")
    deltas=[abs(float(a)-float(b)) for a,b in zip(reference,candidate)]
    changed=sum(delta>epsilon for delta in deltas)
    return {"mean_absolute_difference":sum(deltas)/len(deltas),"changed_channel_ratio":changed/len(deltas),"changed_channels":changed,"total_channels":len(deltas)}

def _args():
    argv=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,type=Path); p.add_argument("--outdir",required=True,type=Path)
    p.add_argument("--name",default="CHARACTER"); p.add_argument("--threshold",type=float,default=1e-5)
    return p.parse_args(argv)

def _shape_keys(meshes):
    result={}
    for obj in meshes:
        keys=getattr(obj.data,"shape_keys",None)
        if keys:
            for block in keys.key_blocks:
                if block.name!="Basis": result.setdefault(block.name,[]).append((block,keys))
    return result

def _set_neutral(morphs):
    for entries in morphs.values():
        for block,_keys in entries: block.value=0.0

def _render(bpy,scene,path):
    scene.render.filepath=str(path)
    bpy.ops.render.render(write_still=True)
    if not path.is_file():
        raise RuntimeError(f"Blender render did not produce an image file: {path}")
    # In background Blender runs, the transient Render Result datablock may be
    # unavailable after write_still=True. Read the persisted PNG instead.
    image=bpy.data.images.load(str(path),check_existing=False)
    try:
        if not image.size[0] or not image.size[1]:
            raise RuntimeError(f"Blender render produced an empty image: {path}")
        pixels = array("f", image.pixels[:])
        expected_channels = image.size[0] * image.size[1] * 4
        if len(pixels) != expected_channels:
            raise RuntimeError(
                f"Blender render returned {len(pixels)} pixel channels; "
                f"expected {expected_channels} for {image.size[0]}x{image.size[1]} RGBA"
            )
        if not all(math.isfinite(value) for value in pixels):
            raise RuntimeError(f"Blender render contains non-finite pixel values: {path}")
        return pixels
    finally:
        bpy.data.images.remove(image)

def main():
    import bpy
    from mathutils import Vector
    args=_args()
    character_started=time.monotonic()
    if not args.input.is_file(): raise SystemExit(f"Input GLB not found: {args.input}")
    args.outdir.mkdir(parents=True,exist_ok=True); name=re.sub(r"[^A-Za-z0-9_.-]+","_",args.name.upper())
    bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(args.input))
    scene=bpy.context.scene; meshes=[o for o in scene.objects if o.type=="MESH"]
    if not meshes: raise SystemExit("Imported GLB contains no mesh objects")
    morphs=_shape_keys(meshes); requested=EXPRESSIONS+VISEMES
    missing=[key for key in requested if key not in morphs]
    if missing: raise SystemExit("Required facial controls missing after Blender import: "+", ".join(missing))
    # Mute shape-key datablock animation while testing, then restore it.
    key_data={id(entries[0][1]):entries[0][1] for entries in morphs.values()}.values()
    saved=[]
    for keys in key_data:
        anim=keys.animation_data
        if anim:
            saved.append((anim,anim.action,[(track,track.mute) for track in anim.nla_tracks]))
            anim.action=None
            for track in anim.nla_tracks: track.mute=True
    try:
        scene.render.engine="BLENDER_EEVEE_NEXT" if bpy.app.version >= (4,2,0) else "BLENDER_EEVEE"
        scene.render.resolution_x=640; scene.render.resolution_y=640; scene.render.resolution_percentage=100
        scene.render.image_settings.file_format="PNG"; scene.render.image_settings.color_mode="RGBA"
        if hasattr(scene.view_settings,"view_transform"): scene.view_settings.view_transform="AgX"
        scene.view_settings.exposure=0.0
        corners=[obj.matrix_world @ Vector(c) for obj in meshes for c in obj.bound_box]
        low=Vector((min(v[i] for v in corners) for i in range(3))); high=Vector((max(v[i] for v in corners) for i in range(3)))
        height=max(high.z-low.z,1e-3); target=Vector(((low.x+high.x)/2,(low.y+high.y)/2,high.z-height*.145))
        cam_data=bpy.data.cameras.new(name+"_FacialQA_Camera"); cam=bpy.data.objects.new(name+"_FacialQA_Camera",cam_data); scene.collection.objects.link(cam)
        cam.location=target+Vector((height*.035,-height*1.7,height*.025)); cam.rotation_euler=(target-cam.location).to_track_quat("-Z","Y").to_euler()
        cam_data.type="ORTHO"; cam_data.ortho_scale=height*.34; scene.camera=cam
        for light_name,offset,power,size in (("FacialQA_Key",(-.45,-.8,.55),520,.45),("FacialQA_Fill",(.55,-.35,.15),220,.6),("FacialQA_Rim",(0,.6,.4),320,.5)):
            data=bpy.data.lights.new(light_name,"AREA"); data.energy=power; data.shape="DISK"; data.size=height*size
            light=bpy.data.objects.new(light_name,data); scene.collection.objects.link(light)
            light.location=target+Vector(tuple(v*height for v in offset)); light.rotation_euler=(target-light.location).to_track_quat("-Z","Y").to_euler()
        if not scene.world: scene.world=bpy.data.worlds.new(name+"_FacialQA_World")
        scene.world.color=(.055,.055,.065); scene.frame_set(1); bpy.context.view_layer.update()
        neutral=args.outdir/(name+"_neutral.png"); _set_neutral(morphs); bpy.context.view_layer.update()
        print(f"[{name}] rendering neutral reference", flush=True)
        neutral_pixels=_render(bpy,scene,neutral); rows=[]
        report_path=args.outdir/(name+"_facial_morph_diagnostics.json")
        def write_partial(status="IN_PROGRESS",error=None):
            partial={"character":name,"source_glb":str(args.input),"source_glb_modified":False,
                     "expected_expression_count":len(EXPRESSIONS),"expected_viseme_count":len(VISEMES),
                     "rendered_expression_count":sum(r["kind"]=="expression" for r in rows),
                     "rendered_viseme_count":sum(r["kind"]=="viseme" for r in rows),
                     "neutral_reference":neutral.name,"elapsed_seconds":round(time.monotonic()-character_started,3),"controls":rows,
                     "pending_controls":[key for key in requested if key not in {r["control"] for r in rows}],
                     "failed_controls":[r["control"] for r in rows if r["status"]!="PASS"],
                     "status":status,"production_approval":"NOT_GRANTED","error":error,
                     "note":"Pixel difference proves visible render change only; human anatomy and expression review remains required."}
            report_path.write_text(json.dumps(partial,indent=2)+"\n",encoding="utf-8")
        write_partial()
        for index,control in enumerate(requested,1):
            control_started=time.monotonic()
            print(f"[{name}] facial QA {index}/{len(requested)}: {control} START", flush=True)
            _set_neutral(morphs)
            for block,_keys in morphs[control]: block.value=1.0
            bpy.context.view_layer.update(); bpy.context.evaluated_depsgraph_get().update()
            path=args.outdir/(name+"_"+control+".png"); pixels=_render(bpy,scene,path)
            metrics=pixel_difference(neutral_pixels,pixels,args.threshold)
            rows.append({"control":control,"kind":"expression" if control in EXPRESSIONS else "viseme","file":path.name,"weight":1.0,"elapsed_seconds":round(time.monotonic()-control_started,3),**metrics,"status":"PASS" if metrics["changed_channel_ratio"]>0 else "FAIL_NO_VISIBLE_CHANGE"})
            write_partial()
            print(f"[{name}] facial QA {index}/{len(requested)}: {control} {rows[-1]['status']}", flush=True)
    except Exception as exc:
        if "write_partial" in locals():
            write_partial("ERROR",str(exc))
        raise
    finally:
        _set_neutral(morphs)
        for anim,action,tracks in saved:
            anim.action=action
            for track,muted in tracks: track.mute=muted
    failed=[row["control"] for row in rows if row["status"]!="PASS"]
    report={"character":name,"source_glb":str(args.input),"source_glb_modified":False,"elapsed_seconds":round(time.monotonic()-character_started,3),"rendered_expression_count":len(EXPRESSIONS),"rendered_viseme_count":len(VISEMES),"neutral_reference":neutral.name,"controls":rows,"failed_controls":failed,"status":"PASS" if not failed else "FAIL","production_approval":"NOT_GRANTED","note":"Pixel difference proves visible render change only; human anatomy and expression review remains required."}
    report_path.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2), flush=True)
    if failed: raise SystemExit(2)

if __name__=="__main__": main()
