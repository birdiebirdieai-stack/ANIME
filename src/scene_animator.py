"""
============================================================
🎬 ANIMATEUR DE SCÈNE
============================================================
Lit le JSON d'un épisode et anime chaque frame :
  - Positionne les personnages
  - Gère les entrées/sorties/mouvements
  - Synchronise les dialogues (lip sync simplifié)
  - Gère les transitions entre scènes
  - Calcule les animations (marche, saut, idle, etc.)
"""

import math
from dataclasses import dataclass, field
from typing import Optional

from renderer import FrameRenderer
from easing import interpolate, get_easing


# ============================================================
# STRUCTURES DE DONNÉES D'ANIMATION
# ============================================================

@dataclass
class CharacterState:
    """État courant d'un personnage dans la scène."""
    id: str
    name: str
    x: float = 0          # Position X (0-1, relatif à l'écran)
    y: float = 0          # Position Y (0-1)
    scale: float = 1.0
    alpha: float = 0.0    # 0 = invisible, 1 = visible
    facing: int = 1       # 1 = droite, -1 = gauche
    body_color: str = "#FF6B6B"
    head_color: str = "#FFE0BD"
    # État animation
    animation: str = "idle"
    anim_time: float = 0
    # Lip sync
    is_speaking: bool = False
    # Émotion
    emotion: str = "happy"
    # Image paths (si on utilise des PNG)
    image_path: Optional[str] = None
    parts: dict = field(default_factory=dict)  # head.png, body.png, etc.


@dataclass
class BubbleState:
    """Bulle de dialogue active."""
    character_id: str
    text: str
    start_time: float
    end_time: float
    x: float = 0
    y: float = 0


# ============================================================
# BACKGROUNDS PROCÉDURAUX
# ============================================================

BACKGROUNDS = {
    "ferme": {
        "sky_top": "#87CEEB", "sky_bottom": "#E0F0FF",
        "hills": [(200, 800, 400), (600, 850, 350), (1000, 780, 450), (1500, 830, 380), (1800, 790, 400)],
        "ground_color": "#7BC043",
        "clouds": [(200, 150, 60), (600, 100, 80), (1100, 170, 50), (1600, 120, 70)],
        "sun": (1650, 200, 80),
        "features": "farm",
    },
    "maison": {
        "sky_top": "#87CEEB", "sky_bottom": "#C9E8FF",
        "hills": [(300, 830, 300), (800, 800, 400), (1400, 850, 350)],
        "ground_color": "#8BC34A",
        "clouds": [(300, 120, 70), (900, 80, 90), (1500, 150, 55)],
        "sun": (200, 180, 70),
        "features": "house",
    },
    "foret": {
        "sky_top": "#5B9BD5", "sky_bottom": "#A8D8A8",
        "hills": [(100, 750, 500), (500, 780, 400), (900, 760, 450), (1400, 790, 380)],
        "ground_color": "#4CAF50",
        "clouds": [(400, 100, 60), (1000, 130, 75)],
        "sun": (1700, 150, 60),
        "features": "forest",
    },
    "plage": {
        "sky_top": "#4FC3F7", "sky_bottom": "#81D4FA",
        "hills": [],
        "ground_color": "#FFE0B2",
        "clouds": [(250, 100, 65), (750, 80, 85), (1300, 120, 55)],
        "sun": (1600, 150, 90),
        "features": "beach",
    },
    "default": {
        "sky_top": "#87CEEB", "sky_bottom": "#E8F5E9",
        "hills": [(300, 820, 350), (800, 790, 400), (1300, 830, 350)],
        "ground_color": "#81C784",
        "clouds": [(200, 120, 65), (700, 90, 80), (1200, 140, 55)],
        "sun": (1650, 180, 75),
        "features": None,
    },
}


# ============================================================
# ANIMATEUR DE SCÈNE
# ============================================================

class SceneAnimator:
    """
    Anime une scène complète frame par frame.
    Lit les actions du JSON et calcule l'état de chaque élément
    à chaque instant t.
    """

    def __init__(self, renderer: FrameRenderer, fps: int = 30):
        self.renderer = renderer
        self.fps = fps
        self.width = renderer.width
        self.height = renderer.height
        self.characters: dict[str, CharacterState] = {}
        self.bubbles: list[BubbleState] = []
        self.actions: list[dict] = []
        self.background_id: str = "default"
        self.episode_chars: dict = {}

    def setup_scene(self, scene: dict, characters_config: dict):
        """Prépare la scène à partir du JSON."""
        self.actions = scene.get("actions", [])
        self.characters = {}
        self.bubbles = []
        self.episode_chars = characters_config

        # Identifier le background
        bg = scene.get("background", "default")
        # Trouver le background le plus proche
        for key in BACKGROUNDS:
            if key in bg.lower():
                self.background_id = key
                break
        else:
            self.background_id = "default"

        # Pré-traiter les actions pour construire les états des personnages
        for action in self.actions:
            char_id = action.get("character")
            if char_id and char_id not in self.characters and char_id in characters_config:
                config = characters_config[char_id]
                colors = config.get("colors", {})
                self.characters[char_id] = CharacterState(
                    id=char_id,
                    name=config.get("name", char_id),
                    scale=config.get("scale", 0.35),
                    body_color=colors.get("primary", "#FF6B6B"),
                    head_color=colors.get("secondary", "#FFE0BD"),
                    alpha=0,  # Invisible par défaut
                )

            # Pré-calculer les bulles
            if action.get("type") == "speak":
                start = action.get("startTime", 0)
                duration = action.get("duration", 3)
                self.bubbles.append(BubbleState(
                    character_id=char_id,
                    text=action.get("text", ""),
                    start_time=start,
                    end_time=start + duration,
                ))

    def render_frame(self, t: float, scene_duration: float) -> bytes:
        """
        Rend UNE frame à l'instant t (en secondes).
        Retourne les pixels RGB bruts.
        """
        r = self.renderer

        # === 1. Arrière-plan ===
        self._draw_background(t)

        # === 2. Mettre à jour les états des personnages ===
        self._update_characters(t)

        # === 3. Dessiner les personnages (tri par Y pour la profondeur) ===
        sorted_chars = sorted(self.characters.values(), key=lambda c: c.y)
        for char in sorted_chars:
            if char.alpha > 0:
                self._draw_character(char, t)

        # === 4. Bulles de dialogue ===
        for bubble in self.bubbles:
            if bubble.start_time <= t <= bubble.end_time:
                char = self.characters.get(bubble.character_id)
                if char:
                    # Animation pop-in / pop-out
                    fade_in = min(1, (t - bubble.start_time) / 0.3)
                    fade_out = min(1, (bubble.end_time - t) / 0.3)
                    alpha = min(fade_in, fade_out)
                    scale = interpolate(0.5, 1.0, fade_in, "back")

                    px = char.x * self.width
                    py = char.y * self.height - 120 * char.scale
                    r.draw_speech_bubble(px, py, bubble.text,
                                        scale=scale, alpha=alpha)

        # === 5. Transition de fin de scène ===
        if t > scene_duration - 1.0:
            fade = (t - (scene_duration - 1.0)) / 1.0
            r.draw_transition_fade(fade)

        return r.get_frame_rgb()

    # ============================================================
    # ARRIÈRE-PLAN
    # ============================================================

    def _draw_background(self, t: float):
        r = self.renderer
        bg = BACKGROUNDS.get(self.background_id, BACKGROUNDS["default"])

        # Ciel
        r.draw_sky_gradient(bg["sky_top"], bg["sky_bottom"])

        # Soleil
        if "sun" in bg and bg["sun"]:
            cx, cy, radius = bg["sun"]
            r.draw_sun(cx, cy, radius, t)

        # Nuages
        if bg.get("clouds"):
            r.draw_clouds(bg["clouds"], t)

        # Collines
        if bg.get("hills"):
            r.draw_hills(bg["hills"], bg["ground_color"])

        # Sol
        r.draw_rounded_rect(0, self.height * 0.78, self.width, self.height * 0.22,
                            0, bg["ground_color"])

        # Éléments spécifiques
        features = bg.get("features")
        if features == "farm":
            self._draw_farm_details(t)
        elif features == "house":
            self._draw_house_details(t)
        elif features == "beach":
            self._draw_beach_details(t)

    def _draw_farm_details(self, t: float):
        """Éléments de la ferme : clôture, grange, herbes."""
        r = self.renderer
        # Clôture
        for i in range(0, self.width + 100, 120):
            # Poteaux
            r.draw_rounded_rect(i, self.height * 0.7 - 60, 12, 80, 3, "#8B6914")
            # Barres horizontales
        r.draw_rounded_rect(0, self.height * 0.7 - 45, self.width, 8, 2, "#A0742D")
        r.draw_rounded_rect(0, self.height * 0.7 - 20, self.width, 8, 2, "#A0742D")

        # Petites fleurs
        for i, offset in enumerate(range(50, self.width, 180)):
            colors = ["#FF6B6B", "#FFD700", "#FF69B4", "#87CEEB", "#FF6347"]
            color = colors[i % len(colors)]
            fx = offset + math.sin(t * 1.5 + i) * 5
            fy = self.height * 0.82
            # Tige
            r.draw_line(fx, fy, fx + 3, fy + 25, "#2E7D32", 3)
            # Pétales
            for angle in range(0, 360, 72):
                px = fx + math.cos(math.radians(angle)) * 8
                py = fy + math.sin(math.radians(angle)) * 8
                r.draw_circle(px, py, 5, color)
            r.draw_circle(fx, fy, 4, "#FFD700")

    def _draw_house_details(self, t: float):
        """Maison simple style enfantin."""
        r = self.renderer
        hx, hy = 300, self.height * 0.45
        # Murs
        r.draw_rounded_rect(hx, hy, 250, 200, 10, "#FFE4C4")
        # Toit
        r.set_color("#FF6347")
        r.ctx.move_to(hx - 20, hy)
        r.ctx.line_to(hx + 125, hy - 120)
        r.ctx.line_to(hx + 270, hy)
        r.ctx.fill()
        # Porte
        r.draw_rounded_rect(hx + 95, hy + 100, 60, 100, 8, "#8B4513")
        r.draw_circle(hx + 140, hy + 155, 5, "#FFD700")
        # Fenêtre
        r.draw_rounded_rect(hx + 30, hy + 40, 50, 50, 5, "#87CEEB")
        r.draw_line(hx + 55, hy + 40, hx + 55, hy + 90, "#FFFFFF", 3)
        r.draw_line(hx + 30, hy + 65, hx + 80, hy + 65, "#FFFFFF", 3)

    def _draw_beach_details(self, t: float):
        """Plage avec vagues."""
        r = self.renderer
        # Mer
        for i in range(5):
            wave_y = self.height * 0.65 + i * 12
            r.set_color("#4FC3F7", 0.6 - i * 0.1)
            r.ctx.move_to(0, wave_y)
            for x in range(0, self.width + 20, 20):
                wy = wave_y + math.sin((x + t * 80 + i * 40) * 0.03) * 8
                r.ctx.line_to(x, wy)
            r.ctx.line_to(self.width, self.height)
            r.ctx.line_to(0, self.height)
            r.ctx.fill()

    # ============================================================
    # MISE À JOUR DES PERSONNAGES
    # ============================================================

    def _update_characters(self, t: float):
        """Met à jour l'état de chaque personnage selon les actions à l'instant t."""
        for action in self.actions:
            char_id = action.get("character")
            if not char_id or char_id not in self.characters:
                continue

            char = self.characters[char_id]
            a_start = action.get("startTime", 0)
            a_dur = action.get("duration", 1)
            a_end = a_start + a_dur

            action_type = action.get("type")

            if action_type == "enter":
                if a_start <= t <= a_end:
                    progress = (t - a_start) / a_dur
                    from_pos = action.get("from", "left")
                    to_pos = action.get("to", {"x": 0.5, "y": 0.75})

                    start_x = -0.1 if from_pos == "left" else 1.1
                    char.x = interpolate(start_x, to_pos["x"], progress, "ease_out_cubic")
                    char.y = to_pos["y"]
                    char.alpha = min(1.0, progress * 3)
                    char.animation = "walk"
                    char.facing = 1 if from_pos == "left" else -1
                elif t > a_end:
                    char.alpha = 1.0
                    char.animation = "idle"

            elif action_type == "place":
                if t >= a_start:
                    pos = action.get("position", action.get("to", {"x": 0.5, "y": 0.75}))
                    char.x = pos["x"]
                    char.y = pos["y"]
                    char.alpha = 1.0

            elif action_type == "move":
                if a_start <= t <= a_end:
                    progress = (t - a_start) / a_dur
                    to_pos = action.get("to", {"x": 0.5, "y": 0.75})
                    from_x = char.x
                    from_y = char.y
                    # Utiliser la position actuelle comme point de départ
                    # On sauvegarde la position de départ au premier frame
                    if not hasattr(action, '_start_x'):
                        action['_start_x'] = char.x
                        action['_start_y'] = char.y
                    char.x = interpolate(action['_start_x'], to_pos["x"], progress, "ease_in_out")
                    char.y = interpolate(action['_start_y'], to_pos["y"], progress, "ease_in_out")
                    char.animation = "walk"
                    char.facing = 1 if to_pos["x"] > action['_start_x'] else -1
                elif t > a_end:
                    char.animation = "idle"

            elif action_type == "speak":
                if a_start <= t <= a_end:
                    char.is_speaking = True
                    char.emotion = action.get("emotion", "happy")
                elif t > a_end:
                    char.is_speaking = False

            elif action_type == "animation":
                if a_start <= t <= a_end:
                    char.animation = action.get("animation", "idle")
                elif t > a_end:
                    char.animation = "idle"

    # ============================================================
    # DESSIN DES PERSONNAGES
    # ============================================================

    def _draw_character(self, char: CharacterState, t: float):
        """Dessine un personnage avec ses animations."""
        r = self.renderer
        px = char.x * self.width
        py = char.y * self.height

        # Calculer les angles d'animation
        arm_l, arm_r, leg_l, leg_r = 0, 0, 0, 0
        eye_state = "open"
        mouth_state = "smile"

        # Clignement automatique
        blink_cycle = (t * 0.7 + hash(char.id) * 0.1) % 4
        if 3.7 < blink_cycle < 4.0:
            eye_state = "blink"

        # Animation selon le type
        anim = char.animation
        phase = t * 6  # Vitesse d'animation

        if anim == "walk":
            swing = math.sin(phase) * 0.4
            arm_l = swing
            arm_r = -swing
            leg_l = -swing * 0.8
            leg_r = swing * 0.8
            # Léger rebond vertical
            py += abs(math.sin(phase)) * -8

        elif anim == "idle":
            # Léger balancement
            arm_l = math.sin(t * 1.5) * 0.05
            arm_r = math.sin(t * 1.5 + 0.5) * 0.05
            py += math.sin(t * 2) * 3

        elif anim == "jump_joy":
            jump_t = (t * 3) % 2
            if jump_t < 1:
                py -= abs(math.sin(jump_t * math.pi)) * 60
                arm_l = -1.2
                arm_r = -1.2
            else:
                arm_l = math.sin(t * 3) * 0.2
                arm_r = math.sin(t * 3 + 0.5) * 0.2

        elif anim == "wave":
            arm_r = -1.0 + math.sin(t * 8) * 0.3
            py += math.sin(t * 2) * 3

        elif anim == "bounce_excited":
            py -= abs(math.sin(t * 5)) * 20
            arm_l = -0.6 + math.sin(t * 10) * 0.3
            arm_r = -0.6 + math.cos(t * 10) * 0.3

        elif anim == "nod":
            # Géré par la tête, pas le corps
            py += math.sin(t * 2) * 2

        elif anim == "laugh":
            py -= abs(math.sin(t * 8)) * 10
            mouth_state = "open"

        elif anim == "look_at_camera":
            # Regarde droit devant
            char.facing = 1

        # Lip sync simplifié : alterner ouvert/fermé toutes les 4 frames
        if char.is_speaking:
            frame_in_speech = int(t * self.fps)
            mouth_state = "open" if (frame_in_speech // 4) % 2 == 0 else "smile"

        # Émotion → bouche par défaut
        if not char.is_speaking:
            if char.emotion == "amazed":
                mouth_state = "o"
            elif char.emotion in ("happy", "friendly"):
                mouth_state = "smile"
            elif char.emotion == "curious":
                mouth_state = "smile"

        # Dessiner le personnage (procédural pour l'instant)
        r.draw_simple_character(
            x=px, y=py,
            scale=char.scale * 2.5,  # Scale up pour visibilité
            body_color=char.body_color,
            head_color=char.head_color,
            eye_state=eye_state,
            mouth_state=mouth_state,
            arm_angle_l=arm_l,
            arm_angle_r=arm_r,
            leg_angle_l=leg_l,
            leg_angle_r=leg_r,
            facing=char.facing,
        )


# ============================================================
# RENDU D'UN ÉPISODE COMPLET
# ============================================================

class EpisodeAnimator:
    """Orchestre le rendu de toutes les scènes d'un épisode."""

    def __init__(self, episode: dict, fps: int = 30,
                 width: int = 1920, height: int = 1080):
        self.episode = episode
        self.fps = fps
        self.width = width
        self.height = height
        self.renderer = FrameRenderer(width, height)
        self.scene_animator = SceneAnimator(self.renderer, fps)

    def get_total_frames(self) -> int:
        total_sec = sum(s["durationSeconds"] for s in self.episode["scenes"])
        return int(total_sec * self.fps)

    def render_all_frames(self):
        """
        Générateur qui yield chaque frame RGB de l'épisode entier.
        Usage : for frame_rgb in animator.render_all_frames(): ...
        """
        characters = self.episode.get("characters", {})

        for scene_idx, scene in enumerate(self.episode["scenes"]):
            scene_id = scene["id"]
            duration = scene["durationSeconds"]
            total_frames = int(duration * self.fps)

            print(f"   🎬 Scène {scene_idx + 1}/{len(self.episode['scenes'])}: "
                  f"{scene_id} ({duration}s, {total_frames} frames)")

            # Setup la scène
            self.scene_animator.setup_scene(scene, characters)

            # Transition d'entrée (fade in depuis noir)
            # La première seconde fait un fade-in
            for frame_idx in range(total_frames):
                t = frame_idx / self.fps

                # Rendre la frame
                frame_rgb = self.scene_animator.render_frame(t, duration)

                # Fade in pour la première scène
                if scene_idx == 0 and t < 0.5:
                    self.renderer.draw_transition_fade(1.0 - t * 2)
                    frame_rgb = self.renderer.get_frame_rgb()

                yield frame_rgb

    def render_scene_frames(self, scene_index: int):
        """Générateur pour une seule scène."""
        scene = self.episode["scenes"][scene_index]
        characters = self.episode.get("characters", {})
        duration = scene["durationSeconds"]
        total_frames = int(duration * self.fps)

        self.scene_animator.setup_scene(scene, characters)

        for frame_idx in range(total_frames):
            t = frame_idx / self.fps
            yield self.scene_animator.render_frame(t, duration)
