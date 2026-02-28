"""
============================================================
🎭 PERSONNAGE RIGGÉ PNG — Animation par parties
============================================================
Charge les morceaux PNG découpés d'un personnage et les anime
comme une marionnette : chaque partie tourne autour de son pivot.

Ordre de rendu (back to front) :
  1. Jambes (derrière le corps)
  2. Bras arrière
  3. Corps
  4. Bras avant
  5. Tête
"""

import json
import math
import cairo
import numpy as np
from pathlib import Path
from PIL import Image
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class RiggedPart:
    """Une partie du personnage avec son image Cairo et ses métadonnées."""
    name: str
    surface: cairo.ImageSurface
    width: int
    height: int
    pivot: tuple  # (0-1, 0-1) relatif à la partie
    source_box: tuple  # Position dans l'image source
    z_order: int = 0


@dataclass
class RigPose:
    """Pose d'animation : angles de rotation pour chaque partie."""
    head_angle: float = 0       # Rotation tête (radians)
    head_offset_y: float = 0    # Décalage vertical tête (nod)
    body_angle: float = 0       # Rotation corps
    arm_left_angle: float = 0   # Rotation bras gauche
    arm_right_angle: float = 0  # Rotation bras droit
    leg_left_angle: float = 0   # Rotation jambe gauche
    leg_right_angle: float = 0  # Rotation jambe droite
    # Global
    offset_x: float = 0        # Décalage horizontal global
    offset_y: float = 0        # Décalage vertical global (bounce, jump)
    scale: float = 1.0          # Scale global
    alpha: float = 1.0          # Opacité globale
    flip_h: bool = False        # Miroir horizontal


class RiggedCharacter:
    """
    Personnage riggé chargé depuis un manifeste JSON + PNGs découpés.
    """

    def __init__(self, manifest_path: str):
        manifest_dir = Path(manifest_path).parent

        with open(manifest_path) as f:
            manifest = json.load(f)

        self.name = manifest["character"]
        self.source_size = manifest["source_size"]
        self.parts: dict[str, RiggedPart] = {}

        for part_name, info in manifest["parts"].items():
            img_path = manifest_dir / info["file"]
            surface = self._load_png_as_surface(str(img_path))
            if surface:
                self.parts[part_name] = RiggedPart(
                    name=part_name,
                    surface=surface,
                    width=info["size"][0],
                    height=info["size"][1],
                    pivot=tuple(info["pivot"]),
                    source_box=tuple(info["source_box"]),
                    z_order=info["z_order"],
                )

        # Calculer le centre et la hauteur du personnage assemblé
        all_boxes = [p.source_box for p in self.parts.values()]
        self.min_x = min(b[0] for b in all_boxes)
        self.max_x = max(b[2] for b in all_boxes)
        self.min_y = min(b[1] for b in all_boxes)
        self.max_y = max(b[3] for b in all_boxes)
        self.full_width = self.max_x - self.min_x
        self.full_height = self.max_y - self.min_y
        self.center_x = (self.min_x + self.max_x) / 2
        self.center_y = (self.min_y + self.max_y) / 2

    def _load_png_as_surface(self, path: str) -> Optional[cairo.ImageSurface]:
        """Charge un PNG en surface Cairo ARGB32 avec alpha pré-multipliée."""
        pil_img = Image.open(path).convert("RGBA")
        arr = np.array(pil_img, dtype=np.float32)
        
        # Cairo ARGB32 = alpha pré-multipliée !
        # R,G,B doivent être multipliés par alpha/255
        alpha = arr[:, :, 3] / 255.0
        
        # RGBA → BGRA pré-multiplié
        bgra = np.zeros(arr.shape, dtype=np.uint8)
        bgra[:, :, 0] = np.clip(arr[:, :, 2] * alpha, 0, 255).astype(np.uint8)  # B
        bgra[:, :, 1] = np.clip(arr[:, :, 1] * alpha, 0, 255).astype(np.uint8)  # G
        bgra[:, :, 2] = np.clip(arr[:, :, 0] * alpha, 0, 255).astype(np.uint8)  # R
        bgra[:, :, 3] = arr[:, :, 3].astype(np.uint8)  # A
        h, w = bgra.shape[:2]
        stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, w)
        if stride != w * 4:
            padded = np.zeros((h, stride), dtype=np.uint8)
            padded[:, :w * 4] = bgra.reshape(h, -1)
            data = padded.tobytes()
        else:
            data = bgra.tobytes()
        return cairo.ImageSurface.create_for_data(
            bytearray(data), cairo.FORMAT_ARGB32, w, h, stride
        )

    def draw(self, ctx: cairo.Context, x: float, y: float,
             scale: float = 0.3, pose: RigPose = None):
        """
        Dessine le personnage à la position (x, y) sur l'écran.
        (x, y) = centre bas du personnage (les pieds).
        scale = taille relative (0.3 = 30% de la taille originale)
        pose = angles de rotation pour chaque partie
        """
        if pose is None:
            pose = RigPose()

        final_scale = scale * pose.scale

        ctx.save()

        # Positionner au centre-bas du personnage
        ctx.translate(x + pose.offset_x, y + pose.offset_y)

        # Flip horizontal si nécessaire
        if pose.flip_h:
            ctx.scale(-1, 1)

        ctx.scale(final_scale, final_scale)

        # Décaler pour que (0,0) soit au centre-bas du perso
        ctx.translate(-self.center_x, -self.max_y)

        # Dessiner chaque partie dans l'ordre z
        parts_sorted = sorted(self.parts.values(), key=lambda p: p.z_order)

        for part in parts_sorted:
            angle = self._get_part_angle(part.name, pose)
            self._draw_part(ctx, part, angle, pose.alpha)

        ctx.restore()

    def _get_part_angle(self, part_name: str, pose: RigPose) -> float:
        """Retourne l'angle de rotation pour une partie donnée."""
        angles = {
            "head": pose.head_angle,
            "body": pose.body_angle,
            "arm_left": pose.arm_left_angle,
            "arm_right": pose.arm_right_angle,
            "leg_left": pose.leg_left_angle,
            "leg_right": pose.leg_right_angle,
        }
        return angles.get(part_name, 0)

    def _draw_part(self, ctx: cairo.Context, part: RiggedPart,
                   angle: float, alpha: float):
        """Dessine une partie avec rotation autour de son pivot."""
        ctx.save()

        # Position de la partie dans l'espace source
        src_x = part.source_box[0]
        src_y = part.source_box[1]

        # Position du pivot en pixels source
        pivot_x = src_x + part.pivot[0] * part.width
        pivot_y = src_y + part.pivot[1] * part.height

        # Translater au pivot, tourner, puis revenir
        ctx.translate(pivot_x, pivot_y)
        if angle != 0:
            ctx.rotate(angle)
        ctx.translate(-pivot_x, -pivot_y)

        # Dessiner la surface à sa position source
        ctx.set_source_surface(part.surface, src_x, src_y)
        ctx.paint_with_alpha(alpha)

        ctx.restore()


# ============================================================
# BIBLIOTHÈQUE D'ANIMATIONS
# ============================================================

def compute_pose(animation: str, t: float, is_speaking: bool = False,
                 emotion: str = "happy") -> RigPose:
    """
    Calcule la pose du personnage à l'instant t selon l'animation.
    Retourne un RigPose avec tous les angles.
    """
    pose = RigPose()
    phase = t * 2 * math.pi  # Cycle d'animation

    # ── IDLE : léger balancement naturel ──
    if animation == "idle":
        pose.body_angle = math.sin(t * 1.5) * 0.015
        pose.head_angle = math.sin(t * 1.2 + 0.3) * 0.02
        pose.arm_left_angle = math.sin(t * 1.3) * 0.03
        pose.arm_right_angle = math.sin(t * 1.3 + 0.5) * 0.03
        pose.offset_y = math.sin(t * 2) * 2

    # ── WALK : marche avec balancement alterné ──
    elif animation == "walk":
        speed = 5
        swing = math.sin(t * speed) * 0.25
        pose.arm_left_angle = swing
        pose.arm_right_angle = -swing
        pose.leg_left_angle = -swing * 0.6
        pose.leg_right_angle = swing * 0.6
        pose.body_angle = math.sin(t * speed) * 0.02
        pose.offset_y = abs(math.sin(t * speed)) * -6  # Rebond

    # ── WAVE : fait coucou avec le bras droit ──
    elif animation == "wave":
        pose.arm_right_angle = -0.8 + math.sin(t * 8) * 0.25
        pose.head_angle = math.sin(t * 3) * 0.05
        pose.offset_y = math.sin(t * 2) * 2

    # ── JUMP_JOY : saut de joie ──
    elif animation == "jump_joy":
        cycle = (t * 2.5) % 2
        if cycle < 1:
            # Phase de saut
            jump_t = cycle
            pose.offset_y = -abs(math.sin(jump_t * math.pi)) * 80
            pose.arm_left_angle = -1.0 - math.sin(jump_t * math.pi) * 0.3
            pose.arm_right_angle = -1.0 - math.sin(jump_t * math.pi) * 0.3
            pose.leg_left_angle = -0.2
            pose.leg_right_angle = 0.2
        else:
            # Phase de repos
            pose.offset_y = 0
            pose.arm_left_angle = math.sin(t * 3) * 0.1
            pose.arm_right_angle = math.sin(t * 3 + 1) * 0.1

    # ── BOUNCE_EXCITED : petits rebonds excités ──
    elif animation == "bounce_excited":
        pose.offset_y = -abs(math.sin(t * 6)) * 25
        pose.arm_left_angle = -0.4 + math.sin(t * 12) * 0.2
        pose.arm_right_angle = -0.4 + math.cos(t * 12) * 0.2
        pose.head_angle = math.sin(t * 6) * 0.05

    # ── NOD : hochement de tête ──
    elif animation == "nod":
        pose.head_angle = math.sin(t * 4) * 0.08
        pose.head_offset_y = abs(math.sin(t * 4)) * 5
        pose.offset_y = math.sin(t * 2) * 2

    # ── LAUGH : rire (secoue le corps) ──
    elif animation == "laugh":
        pose.offset_y = -abs(math.sin(t * 10)) * 12
        pose.body_angle = math.sin(t * 10) * 0.03
        pose.head_angle = math.sin(t * 10) * 0.04
        pose.arm_left_angle = math.sin(t * 8) * 0.15
        pose.arm_right_angle = math.sin(t * 8 + 1) * 0.15

    # ── LOOK_AT_CAMERA : regarde le spectateur ──
    elif animation == "look_at_camera":
        pose.head_angle = math.sin(t * 0.8) * 0.03
        pose.offset_y = math.sin(t * 1.5) * 2

    # ── TALK : animation pendant qu'il parle ──
    elif animation == "talk":
        pose.head_angle = math.sin(t * 2) * 0.04
        pose.body_angle = math.sin(t * 1.5) * 0.01
        pose.arm_left_angle = math.sin(t * 1.8) * 0.05
        pose.arm_right_angle = math.sin(t * 1.8 + 0.5) * 0.08
        pose.offset_y = math.sin(t * 2) * 2

    # ── Superposer le parler sur l'animation courante ──
    if is_speaking and animation != "talk":
        pose.head_angle += math.sin(t * 2.5) * 0.03
        pose.arm_right_angle += math.sin(t * 2) * 0.04

    # ── Émotion → modifications subtiles ──
    if emotion == "curious":
        pose.head_angle += 0.06  # Tête légèrement penchée
    elif emotion == "amazed":
        pose.head_angle -= 0.04  # Tête en arrière
        pose.arm_left_angle -= 0.15
        pose.arm_right_angle -= 0.15
    elif emotion == "proud":
        pose.body_angle -= 0.02  # Corps redressé

    return pose


# ============================================================
# REGISTRE DES PERSONNAGES CHARGÉS
# ============================================================

_character_cache: dict[str, RiggedCharacter] = {}


def load_character(manifest_path: str) -> RiggedCharacter:
    """Charge un personnage (avec cache)."""
    if manifest_path not in _character_cache:
        _character_cache[manifest_path] = RiggedCharacter(manifest_path)
    return _character_cache[manifest_path]
