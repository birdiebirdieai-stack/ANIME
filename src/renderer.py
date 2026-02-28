"""
============================================================
🎨 MOTEUR DE RENDU CAIRO — Rendu vectoriel frame par frame
============================================================
Dessine chaque frame d'une scène sur une surface Cairo,
puis exporte les pixels bruts (RGB) vers FFmpeg.

Cairo = la même bibliothèque graphique que Firefox/GTK.
Qualité vectorielle native, pas de pixelisation.
"""

import cairo
import math
import struct
from pathlib import Path
from PIL import Image
import io
import numpy as np
from typing import Tuple, Optional

from easing import interpolate, get_easing


class FrameRenderer:
    """
    Moteur de rendu Cairo pour un épisode de dessin animé.
    Chaque appel à render_frame() produit un buffer RGB brut.
    """

    def __init__(self, width: int = 1920, height: int = 1080):
        self.width = width
        self.height = height
        # Surface Cairo ARGB32
        self.surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        self.ctx = cairo.Context(self.surface)
        # Cache des images chargées
        self._image_cache: dict[str, cairo.ImageSurface] = {}

    # ============================================================
    # UTILITAIRES DE DESSIN BAS NIVEAU
    # ============================================================

    def clear(self, r: float = 0, g: float = 0, b: float = 0):
        """Efface la surface avec une couleur de fond."""
        self.ctx.set_source_rgb(r, g, b)
        self.ctx.paint()

    def set_color(self, hex_color: str, alpha: float = 1.0):
        """Définit la couleur depuis un code hex (#RRGGBB)."""
        hex_color = hex_color.lstrip("#")
        r = int(hex_color[0:2], 16) / 255
        g = int(hex_color[2:4], 16) / 255
        b = int(hex_color[4:6], 16) / 255
        self.ctx.set_source_rgba(r, g, b, alpha)

    def hex_to_rgb(self, hex_color: str) -> Tuple[float, float, float]:
        hex_color = hex_color.lstrip("#")
        return (
            int(hex_color[0:2], 16) / 255,
            int(hex_color[2:4], 16) / 255,
            int(hex_color[4:6], 16) / 255,
        )

    # ============================================================
    # FORMES DE BASE (style Peppa Pig = formes simples)
    # ============================================================

    def draw_circle(self, cx: float, cy: float, radius: float, color: str, alpha: float = 1.0):
        self.set_color(color, alpha)
        self.ctx.arc(cx, cy, radius, 0, 2 * math.pi)
        self.ctx.fill()

    def draw_ellipse(self, cx: float, cy: float, rx: float, ry: float, color: str, alpha: float = 1.0):
        self.ctx.save()
        self.ctx.translate(cx, cy)
        self.ctx.scale(rx, ry)
        self.set_color(color, alpha)
        self.ctx.arc(0, 0, 1, 0, 2 * math.pi)
        self.ctx.fill()
        self.ctx.restore()

    def draw_rounded_rect(self, x: float, y: float, w: float, h: float,
                          radius: float, color: str, alpha: float = 1.0):
        """Rectangle arrondi — base de beaucoup de formes enfantines."""
        self.set_color(color, alpha)
        r = min(radius, w / 2, h / 2)
        self.ctx.new_path()
        self.ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        self.ctx.arc(x + w - r, y + r, r, 1.5 * math.pi, 2 * math.pi)
        self.ctx.arc(x + w - r, y + h - r, r, 0, 0.5 * math.pi)
        self.ctx.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
        self.ctx.close_path()
        self.ctx.fill()

    def draw_line(self, x1: float, y1: float, x2: float, y2: float,
                  color: str, width: float = 3, alpha: float = 1.0):
        self.set_color(color, alpha)
        self.ctx.set_line_width(width)
        self.ctx.move_to(x1, y1)
        self.ctx.line_to(x2, y2)
        self.ctx.stroke()

    # ============================================================
    # DÉGRADÉS ET ARRIÈRE-PLANS
    # ============================================================

    def draw_sky_gradient(self, top_color: str, bottom_color: str):
        """Dégradé vertical pour le ciel."""
        r1, g1, b1 = self.hex_to_rgb(top_color)
        r2, g2, b2 = self.hex_to_rgb(bottom_color)
        gradient = cairo.LinearGradient(0, 0, 0, self.height)
        gradient.add_color_stop_rgb(0, r1, g1, b1)
        gradient.add_color_stop_rgb(1, r2, g2, b2)
        self.ctx.set_source(gradient)
        self.ctx.paint()

    def draw_hills(self, hills: list, color: str, alpha: float = 1.0):
        """
        Dessine des collines arrondies (style Peppa Pig).
        hills = [(x, y, radius), ...]  — centres et rayons des arcs
        """
        self.set_color(color, alpha)
        self.ctx.move_to(0, self.height)
        for x, y, r in hills:
            self.ctx.arc(x, y, r, math.pi, 0)
        self.ctx.line_to(self.width, self.height)
        self.ctx.close_path()
        self.ctx.fill()

    def draw_clouds(self, clouds: list, t: float = 0):
        """
        Nuages style enfantin (3 cercles qui se chevauchent).
        clouds = [(cx, cy, size), ...]
        t = temps pour animation de dérive lente
        """
        for cx, cy, size in clouds:
            # Dérive lente
            drift = math.sin(t * 0.3 + cx * 0.01) * 15
            x = cx + drift
            # 3 cercles pour un nuage
            self.draw_circle(x - size * 0.6, cy, size * 0.5, "#FFFFFF", 0.9)
            self.draw_circle(x, cy - size * 0.2, size * 0.7, "#FFFFFF", 0.95)
            self.draw_circle(x + size * 0.6, cy, size * 0.45, "#FFFFFF", 0.9)

    def draw_sun(self, cx: float, cy: float, radius: float, t: float = 0):
        """Soleil souriant avec rayons qui tournent."""
        # Rayons
        n_rays = 12
        for i in range(n_rays):
            angle = (2 * math.pi * i / n_rays) + t * 0.2
            x1 = cx + math.cos(angle) * (radius + 10)
            y1 = cy + math.sin(angle) * (radius + 10)
            x2 = cx + math.cos(angle) * (radius + 35)
            y2 = cy + math.sin(angle) * (radius + 35)
            self.draw_line(x1, y1, x2, y2, "#FFD700", 6)

        # Corps du soleil
        self.draw_circle(cx, cy, radius, "#FFE53B")
        # Yeux
        self.draw_circle(cx - radius * 0.25, cy - radius * 0.1, radius * 0.08, "#333333")
        self.draw_circle(cx + radius * 0.25, cy - radius * 0.1, radius * 0.08, "#333333")
        # Reflets
        self.draw_circle(cx - radius * 0.25 + 2, cy - radius * 0.1 - 2, radius * 0.03, "#FFFFFF")
        self.draw_circle(cx + radius * 0.25 + 2, cy - radius * 0.1 - 2, radius * 0.03, "#FFFFFF")
        # Sourire
        self.set_color("#333333")
        self.ctx.set_line_width(3)
        self.ctx.arc(cx, cy + radius * 0.05, radius * 0.25, 0.2, math.pi - 0.2)
        self.ctx.stroke()

    # ============================================================
    # IMAGES PNG (personnages, décors, props)
    # ============================================================

    def load_image(self, path: str) -> Optional[cairo.ImageSurface]:
        """Charge une image PNG et la met en cache."""
        if path in self._image_cache:
            return self._image_cache[path]

        p = Path(path)
        if not p.exists():
            return None

        # PIL → Cairo (conversion RGBA → ARGB32 Cairo)
        pil_img = Image.open(p).convert("RGBA")
        arr = np.array(pil_img)
        # RGBA → BGRA (Cairo utilise BGRA en mémoire sur little-endian)
        arr_bgra = np.zeros_like(arr)
        arr_bgra[:, :, 0] = arr[:, :, 2]  # B
        arr_bgra[:, :, 1] = arr[:, :, 1]  # G
        arr_bgra[:, :, 2] = arr[:, :, 0]  # R
        arr_bgra[:, :, 3] = arr[:, :, 3]  # A
        h, w = arr_bgra.shape[:2]
        stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, w)
        # Assurer que le stride correspond
        if stride != w * 4:
            padded = np.zeros((h, stride), dtype=np.uint8)
            padded[:, :w*4] = arr_bgra.reshape(h, -1)
            data = padded.tobytes()
        else:
            data = arr_bgra.tobytes()

        surface = cairo.ImageSurface.create_for_data(
            bytearray(data), cairo.FORMAT_ARGB32, w, h, stride
        )
        self._image_cache[path] = surface
        return surface

    def draw_image(self, path: str, x: float, y: float,
                   scale: float = 1.0, alpha: float = 1.0,
                   rotation: float = 0, anchor_x: float = 0.5, anchor_y: float = 0.5,
                   flip_h: bool = False):
        """
        Dessine une image PNG à la position donnée.
        anchor_x/y = point d'ancrage (0-1), 0.5 = centre
        rotation en radians
        """
        surface = self.load_image(path)
        if surface is None:
            return

        w = surface.get_width()
        h = surface.get_height()

        self.ctx.save()
        self.ctx.translate(x, y)
        if rotation != 0:
            self.ctx.rotate(rotation)
        if flip_h:
            self.ctx.scale(-scale, scale)
        else:
            self.ctx.scale(scale, scale)
        self.ctx.translate(-w * anchor_x, -h * anchor_y)
        self.ctx.set_source_surface(surface, 0, 0)
        self.ctx.paint_with_alpha(alpha)
        self.ctx.restore()

    # ============================================================
    # PERSONNAGE PROCÉDURAL (si pas d'image PNG)
    # ============================================================

    def draw_simple_character(self, x: float, y: float, scale: float = 1.0,
                              body_color: str = "#FF6B6B",
                              head_color: str = "#FFE0BD",
                              eye_state: str = "open",
                              mouth_state: str = "smile",
                              arm_angle_l: float = 0,
                              arm_angle_r: float = 0,
                              leg_angle_l: float = 0,
                              leg_angle_r: float = 0,
                              facing: int = 1):  # 1=droite, -1=gauche
        """
        Dessine un personnage style Peppa Pig entièrement en code.
        Aucune image nécessaire — parfait pour le prototypage.
        """
        s = scale
        self.ctx.save()
        self.ctx.translate(x, y)
        self.ctx.scale(facing, 1)

        # JAMBES (derrière le corps)
        for side, angle in [(-1, leg_angle_l), (1, leg_angle_r)]:
            self.ctx.save()
            self.ctx.translate(side * 20 * s, 50 * s)
            self.ctx.rotate(angle)
            self.draw_rounded_rect(-8 * s, 0, 16 * s, 50 * s, 6 * s, body_color)
            # Chaussure
            self.draw_rounded_rect(-10 * s, 42 * s, 22 * s, 12 * s, 5 * s, "#333333")
            self.ctx.restore()

        # CORPS
        self.draw_rounded_rect(-35 * s, -10 * s, 70 * s, 65 * s, 20 * s, body_color)

        # BRAS
        for side, angle in [(-1, arm_angle_l), (1, arm_angle_r)]:
            self.ctx.save()
            self.ctx.translate(side * 35 * s, 10 * s)
            self.ctx.rotate(angle)
            self.draw_rounded_rect(-7 * s, -5 * s, 14 * s, 45 * s, 6 * s, head_color)
            self.ctx.restore()

        # TÊTE (grosse, style enfantin)
        self.draw_circle(0, -45 * s, 40 * s, head_color)

        # CHEVEUX (simple calotte)
        self.set_color("#8B4513")
        self.ctx.arc(0, -45 * s, 40 * s, math.pi + 0.3, -0.3)
        self.ctx.fill()

        # YEUX
        if eye_state == "open":
            self.draw_circle(-14 * s, -50 * s, 6 * s, "#FFFFFF")
            self.draw_circle(14 * s, -50 * s, 6 * s, "#FFFFFF")
            self.draw_circle(-14 * s, -50 * s, 3.5 * s, "#333333")
            self.draw_circle(14 * s, -50 * s, 3.5 * s, "#333333")
            # Reflets
            self.draw_circle(-12 * s, -52 * s, 1.5 * s, "#FFFFFF")
            self.draw_circle(16 * s, -52 * s, 1.5 * s, "#FFFFFF")
        elif eye_state == "blink":
            self.draw_line(-20 * s, -50 * s, -8 * s, -50 * s, "#333333", 3)
            self.draw_line(8 * s, -50 * s, 20 * s, -50 * s, "#333333", 3)

        # BOUCHE
        self.ctx.set_line_width(2.5 * s)
        if mouth_state == "smile":
            self.set_color("#333333")
            self.ctx.arc(0, -35 * s, 12 * s, 0.3, math.pi - 0.3)
            self.ctx.stroke()
        elif mouth_state == "open":
            self.draw_ellipse(0, -32 * s, 10 * s, 8 * s, "#333333")
            self.draw_ellipse(0, -33 * s, 7 * s, 4 * s, "#FF6B6B")
        elif mouth_state == "o":
            self.draw_circle(0, -33 * s, 7 * s, "#333333")

        # JOUES ROSES
        self.draw_circle(-25 * s, -38 * s, 7 * s, "#FFB6C1", 0.5)
        self.draw_circle(25 * s, -38 * s, 7 * s, "#FFB6C1", 0.5)

        self.ctx.restore()

    # ============================================================
    # BULLE DE DIALOGUE
    # ============================================================

    def draw_speech_bubble(self, x: float, y: float, text: str,
                           max_width: float = 500, scale: float = 1.0,
                           alpha: float = 1.0, tail_direction: str = "bottom"):
        """Bulle de dialogue blanche avec texte."""
        if alpha <= 0:
            return

        self.ctx.save()

        # Mesurer le texte
        self.ctx.set_font_size(28 * scale)
        self.ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)

        # Découper le texte en lignes
        words = text.split()
        lines = []
        current_line = ""
        for word in words:
            test = f"{current_line} {word}".strip()
            ext = self.ctx.text_extents(test)
            if ext.width > max_width * scale:
                if current_line:
                    lines.append(current_line)
                current_line = word
            else:
                current_line = test
        if current_line:
            lines.append(current_line)

        line_height = 36 * scale
        padding = 24 * scale

        # Dimensions de la bulle
        widths = [self.ctx.text_extents(l).width for l in lines]
        bubble_w = max(widths) + padding * 2 if widths else 200
        bubble_h = line_height * len(lines) + padding * 2
        bx = x - bubble_w / 2
        by = y - bubble_h - 20 * scale

        # Ombre
        self.draw_rounded_rect(bx + 4, by + 4, bubble_w, bubble_h, 20 * scale,
                               "#000000", 0.15 * alpha)

        # Bulle blanche
        self.draw_rounded_rect(bx, by, bubble_w, bubble_h, 20 * scale,
                               "#FFFFFF", alpha)

        # Contour
        self.set_color("#333333", alpha)
        self.ctx.set_line_width(3 * scale)
        r = 20 * scale
        self.ctx.new_path()
        self.ctx.arc(bx + r, by + r, r, math.pi, 1.5 * math.pi)
        self.ctx.arc(bx + bubble_w - r, by + r, r, 1.5 * math.pi, 2 * math.pi)
        self.ctx.arc(bx + bubble_w - r, by + bubble_h - r, r, 0, 0.5 * math.pi)
        self.ctx.arc(bx + r, by + bubble_h - r, r, 0.5 * math.pi, math.pi)
        self.ctx.close_path()
        self.ctx.stroke()

        # Queue de la bulle (triangle)
        self.set_color("#FFFFFF", alpha)
        self.ctx.move_to(x - 15 * scale, by + bubble_h)
        self.ctx.line_to(x, by + bubble_h + 20 * scale)
        self.ctx.line_to(x + 15 * scale, by + bubble_h)
        self.ctx.fill()
        # Contour de la queue
        self.set_color("#333333", alpha)
        self.ctx.set_line_width(3 * scale)
        self.ctx.move_to(x - 15 * scale, by + bubble_h - 1)
        self.ctx.line_to(x, by + bubble_h + 20 * scale)
        self.ctx.line_to(x + 15 * scale, by + bubble_h - 1)
        self.ctx.stroke()

        # Texte
        self.set_color("#333333", alpha)
        for i, line in enumerate(lines):
            ext = self.ctx.text_extents(line)
            tx = bx + (bubble_w - ext.width) / 2
            ty = by + padding + line_height * (i + 0.8)
            self.ctx.move_to(tx, ty)
            self.ctx.show_text(line)

        self.ctx.restore()

    # ============================================================
    # TEXTE TITRE
    # ============================================================

    def draw_title_card(self, title: str, subtitle: str = "",
                        bg_color: str = "#87CEEB", text_color: str = "#FFFFFF",
                        alpha: float = 1.0, scale: float = 1.0):
        """Carte titre avec animation de scale."""
        # Fond
        self.set_color(bg_color, alpha)
        self.ctx.paint()

        self.ctx.save()
        self.ctx.translate(self.width / 2, self.height / 2)
        self.ctx.scale(scale, scale)

        # Titre
        self.ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        self.ctx.set_font_size(80)

        # Ombre du titre
        ext = self.ctx.text_extents(title)
        self.set_color("#000000", 0.2 * alpha)
        self.ctx.move_to(-ext.width / 2 + 4, ext.height / 2 + 4)
        self.ctx.show_text(title)

        # Titre
        self.set_color(text_color, alpha)
        self.ctx.move_to(-ext.width / 2, ext.height / 2)
        self.ctx.show_text(title)

        # Sous-titre
        if subtitle:
            self.ctx.set_font_size(36)
            ext2 = self.ctx.text_extents(subtitle)
            self.set_color(text_color, 0.8 * alpha)
            self.ctx.move_to(-ext2.width / 2, ext.height / 2 + 60)
            self.ctx.show_text(subtitle)

        self.ctx.restore()

    # ============================================================
    # TRANSITION
    # ============================================================

    def draw_transition_wipe(self, progress: float, direction: str = "left"):
        """Transition par balayage."""
        if direction == "left":
            x = self.width * (1 - progress)
            self.set_color("#000000")
            self.ctx.rectangle(0, 0, self.width - x, self.height)
            self.ctx.fill()
        elif direction == "right":
            x = self.width * progress
            self.set_color("#000000")
            self.ctx.rectangle(x, 0, self.width, self.height)
            self.ctx.fill()

    def draw_transition_fade(self, alpha: float):
        """Fondu au noir."""
        self.set_color("#000000", alpha)
        self.ctx.rectangle(0, 0, self.width, self.height)
        self.ctx.fill()

    def draw_transition_iris(self, progress: float):
        """Transition iris (cercle qui s'ouvre/ferme)."""
        max_radius = math.sqrt(self.width**2 + self.height**2) / 2
        radius = max_radius * progress

        # Tout masquer sauf le cercle
        self.ctx.save()
        self.set_color("#000000")
        self.ctx.rectangle(0, 0, self.width, self.height)
        self.ctx.fill()

        # Découper le cercle (révéler le contenu en dessous)
        # Ici on dessine le noir autour du cercle
        self.set_color("#000000")
        self.ctx.new_path()
        self.ctx.rectangle(0, 0, self.width, self.height)
        self.ctx.arc(self.width / 2, self.height / 2, radius, 0, 2 * math.pi)
        self.ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        self.ctx.fill()
        self.ctx.restore()

    # ============================================================
    # EXPORT DE LA FRAME
    # ============================================================

    def get_frame_rgb(self) -> bytes:
        """
        Retourne les pixels de la frame en RGB brut (pas PNG).
        Format : RGB24, row-major, taille = width * height * 3 bytes.
        Prêt à être pipé directement dans FFmpeg.
        """
        self.surface.flush()
        # Cairo stocke en BGRA (little-endian ARGB32)
        data = bytes(self.surface.get_data())
        stride = self.surface.get_stride()
        h = self.height
        w = self.width

        # Convertir BGRA → RGB via numpy (rapide)
        arr = np.frombuffer(data, dtype=np.uint8).reshape(h, stride)
        # Extraire seulement les colonnes de pixels (ignorer le padding du stride)
        arr = arr[:, :w * 4].reshape(h, w, 4)
        # BGRA → RGB
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[:, :, 0] = arr[:, :, 2]  # R
        rgb[:, :, 1] = arr[:, :, 1]  # G
        rgb[:, :, 2] = arr[:, :, 0]  # B
        return rgb.tobytes()

    def get_frame_png(self) -> bytes:
        """Retourne la frame en PNG (pour debug/preview)."""
        buf = io.BytesIO()
        self.surface.write_to_png(buf)
        return buf.getvalue()
