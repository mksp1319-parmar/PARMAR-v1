#!/usr/bin/env python3
"""Create a labelled speech-viseme contact sheet and fail on missing frames."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

VISEMES=["viseme_CH","viseme_DD","viseme_E","viseme_FF","viseme_I","viseme_O","viseme_PP","viseme_RR","viseme_SS","viseme_TH","viseme_U","viseme_aa","viseme_kk","viseme_nn"]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--directory",required=True,type=Path)
    parser.add_argument("--name",required=True)
    parser.add_argument("--columns",type=int,default=4)
    args=parser.parse_args()
    name=args.name.upper()
    try:
        font=ImageFont.truetype("DejaVuSans.ttf",20)
        title=ImageFont.truetype("DejaVuSans.ttf",30)
    except OSError:
        font=title=ImageFont.load_default()
    w,h,label,gap,header=384,384,46,14,68
    rows=(len(VISEMES)+args.columns-1)//args.columns
    sheet=Image.new("RGB",(args.columns*w+(args.columns+1)*gap,header+rows*(h+label+gap)+gap),(22,24,28))
    draw=ImageDraw.Draw(sheet)
    draw.text((gap,16),f"{name} — SPEECH VISEME REVIEW",font=title,fill=(235,225,210))
    missing=[]
    for i,v in enumerate(VISEMES):
        path=args.directory/f"{name}_viseme_{v}.png"
        if not path.is_file():
            missing.append(v)
            continue
        with Image.open(path) as source:
            source=source.convert("RGB")
            source.thumbnail((w,h),Image.Resampling.LANCZOS)
            tile=Image.new("RGB",(w,h),(12,13,16))
            tile.paste(source,((w-source.width)//2,(h-source.height)//2))
        col,row=i%args.columns,i//args.columns
        x=gap+col*(w+gap)
        y=header+gap+row*(h+label+gap)
        sheet.paste(tile,(x,y))
        draw.text((x+7,y+h+8),v,font=font,fill=(240,232,220))
    output=args.directory/f"{name}_viseme_contact_sheet.png"
    sheet.save(output,optimize=True)
    report={"character":name,"contact_sheet":str(output),"required_viseme_count":len(VISEMES),
            "missing_viseme_renders":missing,"status":"PASS" if not missing else "FAIL",
            "human_visual_review":"REQUIRED","audio_sync_approval":"NOT_GRANTED"}
    (args.directory/f"{name}_viseme_contact_sheet_validation.json").write_text(json.dumps(report,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    if missing: raise SystemExit(1)

if __name__=="__main__":
    main()
