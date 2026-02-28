#!/usr/bin/env python3
"""
✂️ DÉCOUPEUR DE SPRITE SHEET AUTOMATIQUE
Détecte chaque sprite individuellement, les extrait avec fond transparent,
et les organise par rangée (= par type d'animation).
"""

from PIL import Image
import numpy as np
from scipy import ndimage
from pathlib import Path
import json


def cut_sprite_sheet(
    input_path: str,
    output_dir: str,
    character_name: str = "loulou",
    bg_threshold: int = 245,
    min_sprite_size: int = 40,
    row_gap_threshold: int = 30,
):
    """
    Découpe automatiquement un sprite sheet en sprites individuels.
    
    1. Détecte les pixels non-blancs
    2. Trouve les composantes connexes (= chaque sprite)
    3. Groupe par rangée (Y similaire)
    4. Extrait chaque sprite avec fond transparent
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Charger l'image
    img = Image.open(input_path).convert("RGB")
    arr = np.array(img)
    h, w = arr.shape[:2]
    print(f"📂 Sprite sheet : {w}×{h}")

    # Masque des pixels non-blancs (= contenu)
    whiteness = arr.mean(axis=2)
    content_mask = whiteness < bg_threshold

    # Dilater légèrement pour connecter les parties d'un même sprite
    # (ex: cheveux détachés du corps)
    dilated = ndimage.binary_dilation(content_mask, iterations=5)

    # Trouver les composantes connexes
    labeled, n_features = ndimage.label(dilated)
    print(f"   {n_features} éléments détectés")

    # Extraire les bounding boxes
    sprites = []
    for i in range(1, n_features + 1):
        ys, xs = np.where(labeled == i)
        if len(ys) < min_sprite_size * min_sprite_size:
            continue  # Trop petit (bruit, texte, etc.)

        x1, x2 = xs.min(), xs.max()
        y1, y2 = ys.min(), ys.max()
        sw = x2 - x1
        sh = y2 - y1

        if sw < min_sprite_size or sh < min_sprite_size:
            continue

        sprites.append({
            "x": int(x1), "y": int(y1),
            "w": int(sw), "h": int(sh),
            "cx": int((x1 + x2) / 2),
            "cy": int((y1 + y2) / 2),
            "area": int(sw * sh),
        })

    print(f"   {len(sprites)} sprites valides")

    # Grouper par rangée (Y similaire)
    sprites.sort(key=lambda s: s["cy"])
    rows = []
    current_row = [sprites[0]]
    for s in sprites[1:]:
        if abs(s["cy"] - current_row[-1]["cy"]) > row_gap_threshold:
            rows.append(current_row)
            current_row = [s]
        else:
            current_row.append(s)
    rows.append(current_row)

    # Trier chaque rangée par X (gauche à droite)
    for row in rows:
        row.sort(key=lambda s: s["cx"])

    # Noms des rangées (basés sur l'ordre typique d'un sprite sheet)
    row_names = [
        "base",          # Poses de base
        "walk_front",    # Cycle de marche front
        "walk_side",     # Cycle de marche profil
        "run_side",      # Cycle de course profil
        "expressions",   # Expressions faciales
        "interactions",  # Interactions / actions main
        "dynamic",       # Mouvements dynamiques
        "poses",         # Poses diverses
    ]

    # Extraire chaque sprite
    manifest = {
        "character": character_name,
        "source": str(input_path),
        "source_size": [w, h],
        "animations": {},
    }

    img_rgba = img.convert("RGBA")
    arr_rgba = np.array(img_rgba)

    total_extracted = 0
    for row_idx, row in enumerate(rows):
        row_name = row_names[row_idx] if row_idx < len(row_names) else f"row_{row_idx}"
        frames = []

        print(f"\n   📦 {row_name} ({len(row)} sprites)")

        for sprite_idx, s in enumerate(row):
            # Extraire avec marge
            margin = 5
            x1 = max(0, s["x"] - margin)
            y1 = max(0, s["y"] - margin)
            x2 = min(w, s["x"] + s["w"] + margin)
            y2 = min(h, s["y"] + s["h"] + margin)

            # Découper
            sprite_img = arr_rgba[y1:y2, x1:x2].copy()

            # Fond blanc → transparent (flood fill depuis les bords du crop)
            sprite_h, sprite_w = sprite_img.shape[:2]
            white_val = sprite_img[:, :, :3].astype(float).mean(axis=2)
            strict_white = white_val > 248

            lbl, _ = ndimage.label(strict_white)
            border_labels = set()
            border_labels.update(lbl[0, :].tolist())
            border_labels.update(lbl[-1, :].tolist())
            border_labels.update(lbl[:, 0].tolist())
            border_labels.update(lbl[:, -1].tolist())
            border_labels.discard(0)

            bg = np.isin(lbl, list(border_labels))
            # Transition douce
            bg_ext = ndimage.binary_dilation(bg, iterations=2)
            transition = bg_ext & ~bg & (white_val > 230)

            sprite_img[bg, 3] = 0
            sprite_img[transition, 3] = np.clip(
                (240 - white_val[transition]) / 15 * 255, 0, 180
            ).astype(np.uint8)

            # Sauvegarder
            fname = f"{character_name}_{row_name}_{sprite_idx:02d}.png"
            pil_sprite = Image.fromarray(sprite_img)

            # Recadrer pour enlever les bords transparents inutiles
            bbox = pil_sprite.getbbox()
            if bbox:
                pil_sprite = pil_sprite.crop(bbox)

            pil_sprite.save(output_dir / fname, "PNG")
            fw, fh = pil_sprite.size

            frames.append({
                "file": fname,
                "size": [fw, fh],
                "index": sprite_idx,
            })

            print(f"      ✂️  {fname} ({fw}×{fh})")
            total_extracted += 1

        manifest["animations"][row_name] = {
            "frames": frames,
            "fps": 8,  # Vitesse d'animation par défaut
            "loop": row_name in ("walk_front", "walk_side", "run_side", "base"),
        }

    # Configurer les FPS par animation
    fps_config = {
        "base": 2,
        "walk_front": 8,
        "walk_side": 8,
        "run_side": 10,
        "expressions": 1,  # Pas de boucle, on sélectionne une frame
        "interactions": 1,
        "dynamic": 6,
        "poses": 1,
    }
    for anim_name, fps in fps_config.items():
        if anim_name in manifest["animations"]:
            manifest["animations"][anim_name]["fps"] = fps

    # Sauvegarder le manifeste
    manifest_path = output_dir / f"{character_name}_sprites.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"\n   ✅ {total_extracted} sprites extraits")
    print(f"   📋 Manifeste : {manifest_path}")
    return manifest


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("input", help="Sprite sheet PNG")
    parser.add_argument("-o", "--output", default="assets/sprites")
    parser.add_argument("-n", "--name", default="loulou")
    args = parser.parse_args()
    cut_sprite_sheet(args.input, args.output, args.name)
