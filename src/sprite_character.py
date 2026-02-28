"""
============================================================
🎭 SPRITE CHARACTER — Animation par sprite sheets
============================================================
Charge un ou plusieurs sprite sheets PNG, les découpe
automatiquement en frames individuelles, et sert la bonne
frame au bon moment pour le rendu Cairo.

Usage :
    char = SpriteCharacter("loulou")
    char.load_sheet("walk", "assets/loulou_marche.png", fps=10)
    char.load_sheet("idle", "assets/loulou_idle.png", fps=4)

    # Dans la boucle de rendu :
    char.draw(ctx, x=400, y=630, scale=0.4,
              animation="walk", t=current_time,
              flip_h=False, alpha=1.0)

Détecte automatiquement :
  - Fond noir ou blanc → le rend transparent
  - Nombre de frames et taille de chaque sprite
  - Espacement régulier ou irrégulier
"""

import cairo
import numpy as np
from PIL import Image
from scipy import ndimage
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class SpriteFrame:
    """Une frame d'animation avec sa surface Cairo."""
    surface: cairo.ImageSurface
    width: int
    height: int


@dataclass
class SpriteAnimation:
    """Une animation = séquence de frames + config."""
    frames: list[SpriteFrame]
    fps: float = 10
    loop: bool = True
    name: str = ""


class SpriteCharacter:
    """
    Personnage animé par sprite sheets.
    Gère plusieurs animations (walk, idle, talk, etc.)
    """

    def __init__(self, name: str):
        self.name = name
        self.animations: dict[str, SpriteAnimation] = {}

    # ──────────────────────────────────────────────
    # CHARGEMENT
    # ──────────────────────────────────────────────

    def load_sheet(
        self,
        animation_name: str,
        sheet_path: str,
        fps: float = 10,
        loop: bool = True,
        bg: str = "auto",
        min_sprite_height: int = 80,
        min_sprite_width: int = 40,
        dilation: int = 2,
    ) -> int:
        """
        Charge un sprite sheet, le découpe automatiquement
        en frames individuelles, et les enregistre comme animation.

        Args:
            animation_name: Nom de l'animation ("walk", "idle", etc.)
            sheet_path: Chemin vers le PNG du sprite sheet
            fps: Vitesse d'animation (frames par seconde)
            loop: Boucler l'animation
            bg: "auto", "black", "white" — type de fond à supprimer
            min_sprite_height: Hauteur minimum pour un sprite valide
            min_sprite_width: Largeur minimum pour un sprite valide
            dilation: Pixels de dilation pour connecter les parties d'un sprite

        Returns:
            Nombre de frames extraites
        """
        img = Image.open(sheet_path).convert("RGBA")
        arr = np.array(img)
        h, w = arr.shape[:2]

        # Détecter le type de fond
        if bg == "auto":
            corner_val = arr[:10, :10, :3].astype(float).mean()
            bg = "black" if corner_val < 30 else "white"

        # Masque du contenu
        if bg == "black":
            brightness = arr[:, :, :3].astype(float).mean(axis=2)
            content = brightness > 25
        else:
            whiteness = arr[:, :, :3].astype(float).mean(axis=2)
            content = whiteness < 240

        # Dilater pour connecter les parties d'un sprite
        dilated = ndimage.binary_dilation(content, iterations=dilation)
        labeled, n = ndimage.label(dilated)

        # Extraire les bounding boxes
        sprites = []
        for i in range(1, n + 1):
            ys, xs = np.where(labeled == i)
            x1, x2 = int(xs.min()), int(xs.max())
            y1, y2 = int(ys.min()), int(ys.max())
            sw, sh = x2 - x1, y2 - y1
            if sh < min_sprite_height or sw < min_sprite_width:
                continue
            if sw > w * 0.5:  # Trop large = fusion de sprites
                continue
            sprites.append((x1, y1, x2, y2, (x1 + x2) // 2))

        # Trier gauche → droite (puis haut → bas si multi-rangées)
        sprites.sort(key=lambda s: (s[1] // (h // max(1, len(sprites) // 4)), s[4]))

        # Convertir chaque sprite en surface Cairo
        frames = []
        for x1, y1, x2, y2, _ in sprites:
            surface, fw, fh = self._extract_sprite(arr, x1, y1, x2, y2, bg)
            if surface:
                frames.append(SpriteFrame(surface=surface, width=fw, height=fh))

        self.animations[animation_name] = SpriteAnimation(
            frames=frames, fps=fps, loop=loop, name=animation_name
        )
        return len(frames)

    def load_frames(
        self,
        animation_name: str,
        frame_paths: list[str],
        fps: float = 10,
        loop: bool = True,
        bg: str = "auto",
    ) -> int:
        """
        Charge des frames individuelles (déjà découpées) comme animation.

        Args:
            animation_name: Nom de l'animation
            frame_paths: Liste de chemins vers les PNG individuels
            fps: Vitesse d'animation
            loop: Boucler l'animation
            bg: Type de fond à supprimer

        Returns:
            Nombre de frames chargées
        """
        frames = []
        for path in sorted(frame_paths):
            img = Image.open(path).convert("RGBA")
            arr = np.array(img)

            if bg == "auto":
                corner = arr[:5, :5, :3].astype(float).mean()
                auto_bg = "black" if corner < 30 else "white"
            else:
                auto_bg = bg

            # BG removal si nécessaire
            h, w = arr.shape[:2]
            alpha_min = arr[:, :, 3].min()
            if alpha_min > 200:  # Pas de transparence → supprimer le fond
                arr = self._remove_bg(arr, auto_bg)

            surface, fw, fh = self._arr_to_cairo(arr)
            if surface:
                frames.append(SpriteFrame(surface=surface, width=fw, height=fh))

        self.animations[animation_name] = SpriteAnimation(
            frames=frames, fps=fps, loop=loop, name=animation_name
        )
        return len(frames)

    # ──────────────────────────────────────────────
    # RENDU
    # ──────────────────────────────────────────────

    def draw(
        self,
        ctx: cairo.Context,
        x: float,
        y: float,
        animation: str = "idle",
        t: float = 0,
        scale: float = 0.4,
        flip_h: bool = False,
        alpha: float = 1.0,
        frame_override: int = -1,
    ):
        """
        Dessine le personnage à la position (x, y).
        (x, y) = centre-bas du sprite (les pieds).

        Args:
            ctx: Contexte Cairo
            x, y: Position (centre-bas)
            animation: Nom de l'animation à jouer
            t: Temps courant en secondes
            scale: Échelle (1.0 = taille originale)
            flip_h: Miroir horizontal
            alpha: Opacité
            frame_override: Forcer une frame spécifique (-1 = auto)
        """
        anim = self.animations.get(animation)
        if not anim or not anim.frames:
            # Fallback : essayer "idle" ou la première animation dispo
            anim = self.animations.get("idle")
            if not anim:
                anim = next(iter(self.animations.values()), None)
            if not anim or not anim.frames:
                return

        # Sélectionner la frame
        if frame_override >= 0:
            frame_idx = frame_override % len(anim.frames)
        elif anim.loop:
            frame_idx = int(t * anim.fps) % len(anim.frames)
        else:
            frame_idx = min(int(t * anim.fps), len(anim.frames) - 1)

        frame = anim.frames[frame_idx]

        # Dessiner
        ctx.save()
        ctx.translate(x, y)

        if flip_h:
            ctx.scale(-1, 1)

        ctx.scale(scale, scale)
        ctx.translate(-frame.width / 2, -frame.height)  # Centre-bas

        ctx.set_source_surface(frame.surface, 0, 0)
        if alpha < 1.0:
            ctx.paint_with_alpha(alpha)
        else:
            ctx.paint()

        ctx.restore()

    def get_frame_count(self, animation: str) -> int:
        """Nombre de frames dans une animation."""
        anim = self.animations.get(animation)
        return len(anim.frames) if anim else 0

    def get_animation_duration(self, animation: str) -> float:
        """Durée d'un cycle complet en secondes."""
        anim = self.animations.get(animation)
        if not anim or not anim.frames:
            return 0
        return len(anim.frames) / anim.fps

    def has_animation(self, animation: str) -> bool:
        return animation in self.animations

    def list_animations(self) -> list[str]:
        return list(self.animations.keys())

    # ──────────────────────────────────────────────
    # INTERNALS
    # ──────────────────────────────────────────────

    def _extract_sprite(
        self, arr: np.ndarray, x1: int, y1: int, x2: int, y2: int, bg: str
    ) -> tuple:
        """Extrait un sprite du sheet avec bg removal."""
        h, w = arr.shape[:2]
        m = 3
        cx1, cy1 = max(0, x1 - m), max(0, y1 - m)
        cx2, cy2 = min(w, x2 + m), min(h, y2 + m)

        crop = arr[cy1:cy2, cx1:cx2].copy()
        crop = self._remove_bg(crop, bg)
        return self._arr_to_cairo(crop)

    def _remove_bg(self, crop: np.ndarray, bg: str) -> np.ndarray:
        """Supprime le fond par flood fill depuis les bords."""
        ch, cw = crop.shape[:2]

        if bg == "black":
            val = crop[:, :, :3].astype(float).mean(axis=2)
            mask = val < 20
            threshold_transition = 40
        else:
            val = crop[:, :, :3].astype(float).mean(axis=2)
            mask = val > 248
            threshold_transition = 230

        labeled, _ = ndimage.label(mask)
        border_labels = set()
        border_labels.update(labeled[0, :].tolist())
        border_labels.update(labeled[-1, :].tolist())
        border_labels.update(labeled[:, 0].tolist())
        border_labels.update(labeled[:, -1].tolist())
        border_labels.discard(0)

        bg_mask = np.isin(labeled, list(border_labels))

        # Transition douce
        bg_ext = ndimage.binary_dilation(bg_mask, iterations=2)
        if bg == "black":
            trans = bg_ext & ~bg_mask & (val < threshold_transition)
            crop[bg_mask, 3] = 0
            crop[trans, 3] = np.clip(
                val[trans] / threshold_transition * 255, 0, 200
            ).astype(np.uint8)
        else:
            trans = bg_ext & ~bg_mask & (val > threshold_transition)
            crop[bg_mask, 3] = 0
            crop[trans, 3] = np.clip(
                (240 - val[trans]) / 12 * 255, 0, 200
            ).astype(np.uint8)

        return crop

    def _arr_to_cairo(self, crop: np.ndarray) -> tuple:
        """Convertit un array RGBA en surface Cairo avec premultiplied alpha."""
        # Trim transparent edges
        pil = Image.fromarray(crop)
        bbox = pil.getbbox()
        if not bbox:
            return None, 0, 0
        crop = crop[bbox[1]:bbox[3], bbox[0]:bbox[2]]

        fh, fw = crop.shape[:2]
        alpha_f = crop[:, :, 3].astype(np.float32) / 255.0

        # RGBA → BGRA premultiplied
        bgra = np.zeros(crop.shape, dtype=np.uint8)
        bgra[:, :, 0] = np.clip(crop[:, :, 2] * alpha_f, 0, 255).astype(np.uint8)
        bgra[:, :, 1] = np.clip(crop[:, :, 1] * alpha_f, 0, 255).astype(np.uint8)
        bgra[:, :, 2] = np.clip(crop[:, :, 0] * alpha_f, 0, 255).astype(np.uint8)
        bgra[:, :, 3] = crop[:, :, 3]

        stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, fw)
        if stride != fw * 4:
            padded = np.zeros((fh, stride), dtype=np.uint8)
            padded[:, :fw * 4] = bgra.reshape(fh, -1)
            data = padded.tobytes()
        else:
            data = bgra.tobytes()

        surface = cairo.ImageSurface.create_for_data(
            bytearray(data), cairo.FORMAT_ARGB32, fw, fh, stride
        )
        return surface, fw, fh
