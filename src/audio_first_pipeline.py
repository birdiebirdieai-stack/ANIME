#!/usr/bin/env python3
"""
============================================================
🎬 LOULOU ENGINE v2 — Pipeline Audio-First
============================================================
Ordre pro : Script → Audio → Mesure → Recalage → Rendu

L'audio pilote l'animation, pas l'inverse.

Étape 1 : Gemini génère le script JSON (timing approximatif)
Étape 2 : Gemini TTS génère un WAV par réplique
Étape 3 : On mesure la durée EXACTE de chaque WAV
Étape 4 : Le JSON est recalculé (timing réel)
Étape 5 : Cairo rend chaque frame, synchro parfaite
Étape 6 : FFmpeg assemble vidéo + audio

Installation :
    pip install pycairo Pillow numpy requests
    # FFmpeg requis

Usage :
    export GOOGLE_API_KEY="votre_clé"

    # Pipeline complet
    python audio_first_pipeline.py "Loulou à la ferme"

    # Étape par étape
    python audio_first_pipeline.py "Loulou à la ferme" --step script
    python audio_first_pipeline.py "Loulou à la ferme" --step audio
    python audio_first_pipeline.py "Loulou à la ferme" --step render
============================================================
"""

import json
import os
import sys
import time
import wave
import base64
import struct
import argparse
import subprocess
import requests
from pathlib import Path
from dataclasses import dataclass

sys.path.insert(0, str(Path(__file__).parent))


# ============================================================
# CONFIGURATION
# ============================================================

API_KEY = os.environ.get("GOOGLE_API_KEY", "")
GEMINI_MODEL = "gemini-2.5-flash"
TTS_MODEL = "gemini-2.5-flash-preview-tts"
API_BASE = "https://generativelanguage.googleapis.com/v1beta"

WORK_DIR = Path("out")
AUDIO_DIR = WORK_DIR / "audio"
VIDEO_DIR = WORK_DIR / "video"
EPISODES_DIR = Path("episodes")

FPS = 30
WIDTH = 1920
HEIGHT = 1080
PAUSE_BETWEEN_API_CALLS = 3  # secondes


# ============================================================
# MESURE AUDIO
# ============================================================

def measure_wav_duration(wav_path: str) -> float:
    """Mesure la durée exacte d'un fichier WAV en secondes."""
    with wave.open(wav_path, 'rb') as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return frames / rate


def pcm_to_wav(pcm_bytes: bytes, output_path: str, sample_rate: int = 24000):
    """Convertit des données PCM brutes en WAV."""
    with wave.open(output_path, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)


# ============================================================
# ÉTAPE 1 : GÉNÉRATION DU SCRIPT
# ============================================================

def generate_script(theme: str) -> dict:
    """
    Génère le script JSON via Gemini.
    À ce stade, les durées sont APPROXIMATIVES.
    Elles seront recalculées après la génération audio.
    """
    print("📝 ÉTAPE 1 — Génération du script")
    print("━" * 60)

    system = """Tu es un scénariste de dessins animés pour enfants de 2 à 5 ans, style Peppa Pig.
Tu génères des scripts JSON structurés.

RÈGLES :
- Loulou = petite fille de 4 ans, curieuse et joyeuse
- Phrases courtes (max 15 mots par réplique)
- Ton joyeux, jamais effrayant
- 2-3 personnages secondaires maximum
- Un narrateur chaleureux
- Un moment où Loulou parle à l'enfant (regarde la caméra)
- Structure : Intro → Rencontre 1 → Rencontre 2 → Conclusion

IMPORTANT : pour chaque action "speak" ou "narration", estime la durée
en comptant environ 0.4 seconde par mot + 0.5s de marge.

Retourne UNIQUEMENT du JSON valide."""

    prompt = f"""Crée un script JSON pour un épisode de 3 minutes.
Thème : "{theme}"

Structure JSON :
{{
  "meta": {{ "title": "...", "fps": 30 }},
  "characters": {{
    "loulou": {{
      "name": "Loulou", "type": "protagonist",
      "voice": {{ "voiceName": "Puck", "stylePrompt": "Petite fille 4 ans, voix aiguë, joyeuse" }},
      "colors": {{ "primary": "#FF6B8A", "secondary": "#FFE0BD" }}
    }},
    "narrateur": {{
      "name": "Narrateur", "type": "narrator",
      "voice": {{ "voiceName": "Orus", "stylePrompt": "Narrateur chaleureux, posé, conteur pour enfants" }},
      "colors": {{}}
    }}
  }},
  "scenes": [
    {{
      "id": "intro",
      "background": "maison",
      "actions": [
        {{ "type": "title_card", "text": "...", "duration": 3 }},
        {{ "type": "narration", "character": "narrateur", "text": "...", "duration": 4.0 }},
        {{ "type": "enter", "character": "loulou", "from": "left", "to": {{"x": 0.3, "y": 0.75}}, "duration": 2 }},
        {{ "type": "speak", "character": "loulou", "text": "...", "duration": 3.0, "emotion": "happy" }}
      ]
    }}
  ]
}}

Types d'actions : title_card, narration, enter, place, move, speak, animation, pause
Animations : idle, walk, jump_joy, bounce_excited, wave, nod, laugh, look_at_camera
Émotions : neutral, happy, curious, amazed, proud, friendly

Retourne UNIQUEMENT le JSON."""

    text = _call_gemini_text(system, prompt)

    # Nettoyer les backticks
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0]

    script = json.loads(text.strip())
    n_scenes = len(script["scenes"])
    n_actions = sum(len(s["actions"]) for s in script["scenes"])
    print(f"   ✅ {script['meta']['title']} — {n_scenes} scènes, {n_actions} actions")
    return script


# ============================================================
# ÉTAPE 2 : GÉNÉRATION AUDIO (une réplique = un WAV)
# ============================================================

def generate_all_audio(script: dict) -> dict:
    """
    Génère un fichier WAV pour CHAQUE réplique (speak/narration).
    Retourne un mapping action_id → { path, duration_seconds }.
    """
    print(f"\n🔊 ÉTAPE 2 — Génération audio (un WAV par réplique)")
    print("━" * 60)

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    audio_map = {}  # "scene_id/action_index" → { path, duration }

    characters = script["characters"]
    total_actions = 0
    generated = 0
    failed = 0

    for scene in script["scenes"]:
        scene_id = scene["id"]
        print(f"\n   🎬 Scène : {scene_id}")

        for idx, action in enumerate(scene["actions"]):
            if action["type"] not in ("speak", "narration"):
                continue

            total_actions += 1
            char_id = action["character"]
            char = characters.get(char_id, {})
            char_name = char.get("name", char_id.capitalize())
            voice_config = char.get("voice", {})
            voice_name = voice_config.get("voiceName", "Puck")
            style_prompt = voice_config.get("stylePrompt", "")
            text = action["text"]

            action_key = f"{scene_id}/{idx}"
            wav_filename = f"{scene_id}_{idx}_{char_id}.wav"
            wav_path = str(AUDIO_DIR / wav_filename)

            # Skip si déjà généré
            if Path(wav_path).exists():
                duration = measure_wav_duration(wav_path)
                audio_map[action_key] = {"path": wav_path, "duration": duration}
                print(f"      ⏭️  {wav_filename} ({duration:.2f}s) — existant")
                continue

            # Construire le prompt TTS
            tts_prompt = ""
            if style_prompt:
                tts_prompt = f"[{style_prompt}]\n\n"
            tts_prompt += f"{char_name}: {text}"

            print(f"      🎙️  [{char_name}] \"{text[:50]}{'...' if len(text) > 50 else ''}\"")

            # Appel TTS
            success = _generate_single_tts(tts_prompt, voice_name, wav_path)

            if success:
                duration = measure_wav_duration(wav_path)
                audio_map[action_key] = {"path": wav_path, "duration": duration}
                print(f"         ✅ {duration:.2f}s")
                generated += 1
            else:
                # Fallback : estimer la durée à partir du nombre de mots
                estimated = len(text.split()) * 0.4 + 0.5
                audio_map[action_key] = {"path": None, "duration": estimated}
                print(f"         ⚠️  Fallback estimation : {estimated:.1f}s")
                failed += 1

            time.sleep(PAUSE_BETWEEN_API_CALLS)

    print(f"\n   📊 {generated}/{total_actions} fichiers générés"
          + (f", {failed} en erreur" if failed else ""))
    return audio_map


def _generate_single_tts(prompt: str, voice_name: str, output_path: str) -> bool:
    """Génère un WAV via l'API Gemini TTS."""
    url = f"{API_BASE}/models/{TTS_MODEL}:generateContent?key={API_KEY}"

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            }
        }
    }

    try:
        resp = requests.post(url, json=payload, timeout=60)
        if resp.status_code != 200:
            return False

        data = resp.json()
        audio_b64 = data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
        pcm_to_wav(base64.b64decode(audio_b64), output_path)
        return True

    except Exception as e:
        print(f"         ❌ {e}")
        return False


# ============================================================
# ÉTAPE 3 : RECALAGE DU TIMING
# ============================================================

def recalculate_timing(script: dict, audio_map: dict) -> dict:
    """
    Recalcule TOUS les timings du script en se basant sur les durées
    audio réelles. C'est le cœur du pipeline audio-first.

    Logique :
    - Les actions sont séquentielles dans chaque scène
    - Chaque "speak"/"narration" dure exactement la durée du WAV
    - Les "enter"/"move" gardent leur durée estimée
    - Les "pause" gardent leur durée
    - Les "title_card" gardent leur durée
    - Le startTime de chaque action = fin de l'action précédente + gap
    - La durée totale de la scène = fin de la dernière action + marge

    Retourne le script modifié avec les vrais timings.
    """
    print(f"\n⏱️  ÉTAPE 3 — Recalage des timings sur l'audio réel")
    print("━" * 60)

    GAP_BETWEEN_ACTIONS = 0.3   # Petite pause entre les actions (secondes)
    SCENE_END_MARGIN = 1.5      # Marge en fin de scène pour la transition

    total_episode_duration = 0

    for scene in script["scenes"]:
        scene_id = scene["id"]
        current_time = 0.0

        print(f"\n   🎬 Scène : {scene_id}")

        for idx, action in enumerate(scene["actions"]):
            action_key = f"{scene_id}/{idx}"
            action_type = action["type"]

            # Déterminer la durée de cette action
            if action_type in ("speak", "narration"):
                if action_key in audio_map:
                    real_duration = audio_map[action_key]["duration"]
                    old_duration = action.get("duration", 3.0)

                    # Mise à jour avec la durée réelle + petite marge
                    action["duration"] = round(real_duration + 0.2, 2)
                    action["audio_file"] = audio_map[action_key].get("path")

                    delta = action["duration"] - old_duration
                    marker = "📏" if abs(delta) < 0.5 else ("⬆️" if delta > 0 else "⬇️")
                    print(f"      {marker} [{action_type}] "
                          f"\"{action['text'][:40]}...\" "
                          f"{old_duration:.1f}s → {action['duration']:.2f}s "
                          f"(audio: {real_duration:.2f}s)")

            elif action_type == "enter":
                action["duration"] = action.get("duration", 2.0)

            elif action_type == "move":
                action["duration"] = action.get("duration", 1.5)

            elif action_type == "title_card":
                action["duration"] = action.get("duration", 3.0)

            elif action_type == "pause":
                action["duration"] = action.get("duration", 3.0)

            elif action_type == "animation":
                action["duration"] = action.get("duration", 2.0)

            # Assigner le startTime
            action["startTime"] = round(current_time, 2)

            # Avancer le curseur temporel
            current_time += action.get("duration", 1.0) + GAP_BETWEEN_ACTIONS

        # Durée totale de la scène
        scene["durationSeconds"] = round(current_time + SCENE_END_MARGIN, 1)
        total_episode_duration += scene["durationSeconds"]

        print(f"      ── Durée scène : {scene['durationSeconds']:.1f}s")

    # Mettre à jour la durée totale
    script["meta"]["totalDurationSeconds"] = round(total_episode_duration, 1)

    print(f"\n   📊 Durée totale épisode : {total_episode_duration:.1f}s "
          f"({total_episode_duration / 60:.1f} min)")

    return script


# ============================================================
# ÉTAPE 4 : RENDU VIDÉO
# ============================================================

def render_video(script: dict) -> str:
    """Rend l'épisode complet en MP4 via Cairo + FFmpeg pipe."""
    from scene_animator import EpisodeAnimator
    from encoder import FFmpegEncoder

    print(f"\n🎬 ÉTAPE 4 — Rendu vidéo (Cairo → FFmpeg)")
    print("━" * 60)

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    slug = script["meta"]["title"].lower().replace(" ", "-").replace("'", "")
    video_path = str(VIDEO_DIR / f"{slug}_video.mp4")

    animator = EpisodeAnimator(script, fps=FPS, width=WIDTH, height=HEIGHT)
    total_frames = animator.get_total_frames()
    total_sec = total_frames / FPS

    print(f"   Résolution : {WIDTH}×{HEIGHT} @ {FPS}fps")
    print(f"   Durée : {total_sec:.1f}s ({total_frames} frames)")
    print()

    encoder = FFmpegEncoder(video_path, WIDTH, HEIGHT, FPS, crf=18)
    start = time.time()
    encoder.encode_stream(animator.render_all_frames(), total_frames)
    elapsed = time.time() - start

    print(f"   ⚡ Rendu en {elapsed:.1f}s ({total_sec / elapsed:.1f}× temps réel)")
    return video_path


# ============================================================
# ÉTAPE 5 : ASSEMBLAGE VIDÉO + AUDIO
# ============================================================

def assemble_final(script: dict, video_path: str, music_path: str = None) -> str:
    """
    Assemble la vidéo + toutes les pistes audio positionnées
    exactement aux bons timestamps.
    """
    from encoder import FFmpegMuxer

    print(f"\n📼 ÉTAPE 5 — Assemblage vidéo + audio")
    print("━" * 60)

    slug = script["meta"]["title"].lower().replace(" ", "-").replace("'", "")
    final_path = str(WORK_DIR / f"{slug}_final.mp4")

    # Construire la commande FFmpeg avec tous les fichiers audio
    # positionnés sur la timeline grâce aux startTime recalculés

    audio_inputs = []
    filter_parts = []
    mix_labels = []
    input_idx = 1  # 0 = vidéo

    # Calculer l'offset de début de chaque scène
    scene_start_times = {}
    cumulative = 0.0
    for scene in script["scenes"]:
        scene_start_times[scene["id"]] = cumulative
        cumulative += scene["durationSeconds"]

    # Collecter tous les fichiers audio avec leur position
    for scene in script["scenes"]:
        scene_offset = scene_start_times[scene["id"]]
        for action in scene["actions"]:
            audio_file = action.get("audio_file")
            if not audio_file or not Path(audio_file).exists():
                continue

            absolute_time = scene_offset + action.get("startTime", 0)
            delay_ms = int(absolute_time * 1000)

            audio_inputs.extend(["-i", audio_file])
            label = f"a{input_idx}"
            filter_parts.append(f"[{input_idx}]adelay={delay_ms}|{delay_ms}[{label}]")
            mix_labels.append(f"[{label}]")
            input_idx += 1

    if not audio_inputs:
        print("   ⚠️  Pas de fichiers audio — copie vidéo brute")
        import shutil
        shutil.copy(video_path, final_path)
        return final_path

    # Ajouter la musique de fond si présente
    if music_path and Path(music_path).exists():
        audio_inputs.extend(["-i", music_path])
        label = f"a{input_idx}"
        total_duration = script["meta"]["totalDurationSeconds"]
        filter_parts.append(
            f"[{input_idx}]aloop=loop=-1:size=2e+09,"
            f"atrim=0:{total_duration},volume=0.10[{label}]"
        )
        mix_labels.append(f"[{label}]")
        input_idx += 1

    # Construire le filtre de mixage
    n_streams = len(mix_labels)
    filter_complex = ";".join(filter_parts)
    filter_complex += f";{''.join(mix_labels)}amix=inputs={n_streams}:duration=first:dropout_transition=3[aout]"

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        *audio_inputs,
        "-filter_complex", filter_complex,
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        final_path,
    ]

    print(f"   🔊 Mixage de {n_streams} pistes audio...")
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"   ⚠️  Erreur mixage, fallback sans audio...")
        # Fallback : juste la première piste audio
        if len(audio_inputs) >= 2:
            subprocess.run([
                "ffmpeg", "-y",
                "-i", video_path,
                "-i", audio_inputs[1],  # Premier WAV
                "-c:v", "copy", "-c:a", "aac",
                "-shortest", final_path,
            ], capture_output=True)
        else:
            import shutil
            shutil.copy(video_path, final_path)

    if Path(final_path).exists():
        size = Path(final_path).stat().st_size / (1024 * 1024)
        print(f"   ✅ {final_path} ({size:.1f} MB)")
    return final_path


# ============================================================
# UTILITAIRE API
# ============================================================

def _call_gemini_text(system: str, prompt: str) -> str:
    url = f"{API_BASE}/models/{GEMINI_MODEL}:generateContent?key={API_KEY}"
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 65536},
    }
    resp = requests.post(url, json=payload, timeout=300)
    if resp.status_code != 200:
        raise Exception(f"API erreur {resp.status_code}: {resp.text[:300]}")
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]


# ============================================================
# PIPELINE PRINCIPAL
# ============================================================

def run_pipeline(theme: str, step: str = "all", music: str = None):
    if not API_KEY and step != "render":
        print("❌ Clé API manquante : export GOOGLE_API_KEY='...'")
        sys.exit(1)

    for d in [WORK_DIR, AUDIO_DIR, VIDEO_DIR, EPISODES_DIR]:
        d.mkdir(parents=True, exist_ok=True)

    slug = theme.lower().replace(" ", "-").replace("'", "")
    script_path = EPISODES_DIR / f"{slug}.json"
    timed_path = EPISODES_DIR / f"{slug}_timed.json"

    start = time.time()

    print("╔══════════════════════════════════════════════════════════╗")
    print("║  🎬 LOULOU ENGINE v2 — Pipeline Audio-First            ║")
    print("╠══════════════════════════════════════════════════════════╣")
    print("║  Script → Audio → Mesure → Recalage → Rendu → Mix      ║")
    print("╚══════════════════════════════════════════════════════════╝")
    print(f"   Thème : {theme}")
    print()

    # ── ÉTAPE 1 : Script ──
    if step in ("all", "script"):
        script = generate_script(theme)
        with open(script_path, "w", encoding="utf-8") as f:
            json.dump(script, f, ensure_ascii=False, indent=2)
        print(f"   💾 {script_path}")
    else:
        p = timed_path if timed_path.exists() else script_path
        with open(p) as f:
            script = json.load(f)

    if step == "script":
        return

    # ── ÉTAPE 2 : Audio ──
    if step in ("all", "audio"):
        audio_map = generate_all_audio(script)

        # ── ÉTAPE 3 : Recalage ──
        script = recalculate_timing(script, audio_map)
        with open(timed_path, "w", encoding="utf-8") as f:
            json.dump(script, f, ensure_ascii=False, indent=2)
        print(f"\n   💾 Script recalé : {timed_path}")

    if step == "audio":
        return

    # Charger le script recalé
    if timed_path.exists():
        with open(timed_path) as f:
            script = json.load(f)

    # ── ÉTAPE 4 : Rendu vidéo ──
    if step in ("all", "render"):
        video_path = render_video(script)
    else:
        video_path = str(VIDEO_DIR / f"{slug}_video.mp4")

    if step == "render":
        return

    # ── ÉTAPE 5 : Assemblage ──
    if step in ("all", "assemble"):
        final = assemble_final(script, video_path, music)

    # ── Récapitulatif ──
    elapsed = time.time() - start
    duration = script["meta"].get("totalDurationSeconds", 0)

    print(f"\n{'═' * 60}")
    print(f"✅ PIPELINE TERMINÉ")
    print(f"{'═' * 60}")
    print(f"   ⏱️  {elapsed:.0f}s de traitement")
    print(f"   📹 Durée épisode : {duration:.0f}s ({duration/60:.1f} min)")
    print(f"   📁 Script       : {timed_path}")
    print(f"   🔊 Audio        : {AUDIO_DIR}/")
    print(f"   🎬 Vidéo        : {WORK_DIR}/{slug}_final.mp4")
    print()


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pipeline Audio-First")
    parser.add_argument("theme", help='Thème (ex: "Loulou à la ferme")')
    parser.add_argument("--step", choices=["all", "script", "audio", "render", "assemble"],
                        default="all")
    parser.add_argument("--api-key", help="Clé API Google AI Studio")
    parser.add_argument("--music", help="Musique de fond MP3")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()

    if args.api_key:
        API_KEY = args.api_key
    WIDTH = args.width
    HEIGHT = args.height
    FPS = args.fps

    run_pipeline(args.theme, args.step, args.music)
