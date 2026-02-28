#!/usr/bin/env python3
"""
✂️ DÉCOUPEUR DE PERSONNAGE — PNG → 7 parties animables
Prend un PNG de personnage et le découpe en marionnette :
  tête, corps, bras gauche, bras droit, jambe gauche, jambe droite, écharpe/accessoire

Chaque partie a :
  - Un fond transparent (alpha)
  - Un point de pivot défini (pour les rotations d'animation)
"""

from PIL import Image, ImageFilter
import numpy as np
from pathlib import Path
import json


def remove_background(img: Image.Image, threshold: int = 240) -> Image.Image:
    """Supprime le fond blanc/clair et ajoute un canal alpha."""
    img = img.convert("RGBA")
    arr = np.array(img)
    # Pixels quasi-blancs → transparents
    white_mask = (arr[:, :, 0] > threshold) & (arr[:, :, 1] > threshold) & (arr[:, :, 2] > threshold)
    arr[white_mask, 3] = 0
    return Image.fromarray(arr)


def smart_crop(img: Image.Image, box: tuple) -> Image.Image:
    """Découpe une zone et nettoie les bords."""
    cropped = img.crop(box)
    # Adoucir les bords pour éviter les artefacts
    return cropped


def cut_character(
    input_path: str,
    output_dir: str,
    # Zones de découpe (x1, y1, x2, y2) en pourcentage de l'image
    # Ajustées pour le PNG de Loulou (1792x2400)
    cuts: dict = None,
    character_name: str = "loulou",
):
    """
    Découpe un personnage en parties animables.
    Les coordonnées sont en pixels absolus.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Charger et retirer le fond
    print(f"📂 Chargement : {input_path}")
    original = Image.open(input_path)
    img = remove_background(original)
    w, h = img.size
    print(f"   Dimensions : {w}×{h}")

    # Zones de découpe par défaut pour Loulou (1792×2400)
    if cuts is None:
        cuts = {
            "head": {
                "box": (280, 80, 1500, 920),
                "pivot": (0.5, 0.85),  # Pivot en bas au centre (base du cou)
                "z_order": 5,
            },
            "body": {
                "box": (320, 850, 1480, 1480),
                "pivot": (0.5, 0.15),  # Pivot en haut (épaules)
                "z_order": 3,
            },
            "arm_left": {
                "box": (80, 820, 520, 1400),
                "pivot": (0.85, 0.1),  # Pivot en haut droite (épaule)
                "z_order": 2,
            },
            "arm_right": {
                "box": (1260, 820, 1720, 1400),
                "pivot": (0.15, 0.1),  # Pivot en haut gauche (épaule)
                "z_order": 4,
            },
            "leg_left": {
                "box": (380, 1400, 870, 2350),
                "pivot": (0.5, 0.05),  # Pivot en haut (hanche)
                "z_order": 1,
            },
            "leg_right": {
                "box": (880, 1400, 1380, 2350),
                "pivot": (0.5, 0.05),  # Pivot en haut (hanche)
                "z_order": 1,
            },
        }

    # Découper chaque partie
    manifest = {
        "character": character_name,
        "source": str(input_path),
        "source_size": [w, h],
        "parts": {},
    }

    for part_name, config in cuts.items():
        box = config["box"]
        pivot = config["pivot"]
        z_order = config.get("z_order", 0)

        # Découper
        part_img = smart_crop(img, box)
        part_w, part_h = part_img.size

        # Sauvegarder
        filename = f"{character_name}_{part_name}.png"
        filepath = output_dir / filename
        part_img.save(filepath, "PNG")

        # Pivot en pixels
        pivot_px = (int(pivot[0] * part_w), int(pivot[1] * part_h))

        manifest["parts"][part_name] = {
            "file": filename,
            "size": [part_w, part_h],
            "pivot": list(pivot),
            "pivot_px": list(pivot_px),
            "z_order": z_order,
            "source_box": list(box),
        }

        print(f"   ✂️  {part_name:12s} → {filename} ({part_w}×{part_h}) pivot={pivot}")

    # Sauvegarder le manifeste
    manifest_path = output_dir / f"{character_name}_manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    print(f"\n   📋 Manifeste : {manifest_path}")

    # Générer une preview de l'assemblage
    preview = Image.new("RGBA", (w, h), (200, 200, 200, 255))
    # Dessiner chaque partie à sa position originale (pour vérifier l'alignement)
    parts_sorted = sorted(manifest["parts"].items(), key=lambda x: x[1]["z_order"])
    for part_name, info in parts_sorted:
        part_img = Image.open(output_dir / info["file"])
        box = info["source_box"]
        preview.paste(part_img, (box[0], box[1]), part_img)

    preview_path = output_dir / f"{character_name}_preview.png"
    preview.save(preview_path, "PNG")
    print(f"   👀 Preview assemblage : {preview_path}")

    return manifest


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Découpe un personnage en parties animables")
    parser.add_argument("input", help="PNG du personnage")
    parser.add_argument("-o", "--output", default="assets/characters", help="Dossier de sortie")
    parser.add_argument("-n", "--name", default="loulou", help="Nom du personnage")
    args = parser.parse_args()

    cut_character(args.input, args.output, character_name=args.name)
