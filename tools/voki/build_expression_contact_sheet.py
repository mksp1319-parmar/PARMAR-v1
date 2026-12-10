#!/usr/bin/env python3
"""Build labelled, human-reviewable VOKKI facial-expression contact sheets."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

EXPRESSIONS = (
    "browInnerUp", "eyeBlinkLeft", "eyeBlinkRight", "jawOpen",
    "mouthFrown", "mouthPucker", "mouthSmile",
)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--columns", type=int, default=3)
    args = parser.parse_args()
    name = args.name.upper()
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 24)
        title_font = ImageFont.truetype("DejaVuSans.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
        title_font = font

    tile_w, image_h, label_h, gap, header_h = 512, 512, 52, 18, 76
    rows = (len(EXPRESSIONS) + args.columns - 1) // args.columns
    sheet = Image.new("RGB", (args.columns * tile_w + (args.columns + 1) * gap,
                              header_h + rows * (image_h + label_h + gap) + gap),
                      (22, 24, 28))
    draw = ImageDraw.Draw(sheet)
    draw.text((gap, 18), f"{name} — FACIAL EXPRESSION REVIEW", font=title_font, fill=(235, 225, 210))
    missing = []
    for index, expression in enumerate(EXPRESSIONS):
        path = args.directory / f"{name}_expression_{expression}.png"
        if not path.is_file():
            missing.append(expression)
            continue
        with Image.open(path) as source:
            source = source.convert("RGB")
            source.thumbnail((tile_w, image_h), Image.Resampling.LANCZOS)
            tile = Image.new("RGB", (tile_w, image_h), (12, 13, 16))
            tile.paste(source, ((tile_w - source.width) // 2, (image_h - source.height) // 2))
        col, row = index % args.columns, index // args.columns
        x = gap + col * (tile_w + gap)
        y = header_h + gap + row * (image_h + label_h + gap)
        sheet.paste(tile, (x, y))
        draw.text((x + 8, y + image_h + 10), expression, font=font, fill=(240, 232, 220))
    output = args.directory / f"{name}_expression_contact_sheet.png"
    sheet.save(output, optimize=True)
    report = {
        "character": name,
        "contact_sheet": str(output),
        "required_expression_count": len(EXPRESSIONS),
        "missing_expression_renders": missing,
        "status": "PASS" if not missing else "FAIL",
        "human_visual_review": "REQUIRED",
        "production_approval": "NOT_GRANTED",
    }
    (args.directory / f"{name}_contact_sheet_validation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if missing:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
