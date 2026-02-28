#!/usr/bin/env python3
"""
============================================================
🎬 LOULOU ENGINE v2 — Pipeline Full Automatisé
============================================================
UNE COMMANDE → UN ÉPISODE MP4

Architecture : 100% Python, zéro navigateur, zéro capture d'écran.

    JSON → Cairo (rendu vectoriel) → FFmpeg pipe → MP4

Chaîne de rendu :
  1. Cairo dessine chaque frame en mémoire (ARGB32)
  2. Les pixels RGB sont streamés directement dans FFmpeg via stdin
  3. FFmpeg encode en H.264 en temps réel
  4. L'audio (Gemini TTS) est mixé dans un second passage

Résultat : vidéo déterministe, frame-perfect, qualité broadcast.

Installation :
    pip install pycairo Pillow numpy requests
    # + FFmpeg (apt install ffmpeg / brew install ffmpeg)

Usage :
    # Rendre l'épisode pilote
    python pipeline.py episodes/loulou-a-la-ferme.json

    # Avec audio
    python pipeline.py episodes/loulou-a-la-ferme.json --audio-dir audio/

    # En 720p pour un test rapide
    python pipeline.py episodes/loulou-a-la-ferme.json --width 1280 --height 720

    # Rendre une seule scène
    python pipeline.py episodes/loulou-a-la-ferme.json --scene 2

============================================================
"""

import json
import sys
import time
import argparse
from pathlib import Path

# Ajouter le dossier src au path
sys.path.insert(0, str(Path(__file__).parent))

from renderer import FrameRenderer
from scene_animator import EpisodeAnimator
from encoder import FFmpegEncoder, FFmpegMuxer


def render_episode(
    episode_path: str,
    output_path: str = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    crf: int = 18,
    audio_dir: str = None,
    music_path: str = None,
    music_volume: float = 0.12,
    scene_index: int = None,
    preview_frame: float = None,
):
    """Pipeline complet : JSON → MP4."""

    # === Charger l'épisode ===
    with open(episode_path, "r", encoding="utf-8") as f:
        episode = json.load(f)

    title = episode["meta"]["title"]
    slug = Path(episode_path).stem

    if output_path is None:
        output_path = f"out/{slug}.mp4"

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    print("╔══════════════════════════════════════════════════════════╗")
    print("║  🎬 LOULOU ENGINE v2 — Rendu Vectoriel Déterministe    ║")
    print("╚══════════════════════════════════════════════════════════╝")
    print(f"   Épisode    : {title}")
    print(f"   Résolution : {width}×{height} @ {fps}fps")
    print(f"   Qualité    : CRF {crf}")
    print(f"   Sortie     : {output_path}")
    print()

    start_time = time.time()

    # === Créer l'animateur ===
    animator = EpisodeAnimator(episode, fps=fps, width=width, height=height)

    # === Mode preview : exporter une seule frame en PNG ===
    if preview_frame is not None:
        print(f"📸 Preview frame à t={preview_frame}s...")
        renderer = FrameRenderer(width, height)
        from scene_animator import SceneAnimator
        sa = SceneAnimator(renderer, fps)

        # Trouver la scène correspondante
        cumulative = 0
        for scene in episode["scenes"]:
            if cumulative + scene["durationSeconds"] > preview_frame:
                sa.setup_scene(scene, episode["characters"])
                local_t = preview_frame - cumulative
                sa.render_frame(local_t, scene["durationSeconds"])
                png_path = output_path.replace(".mp4", f"_preview_{preview_frame}s.png")
                renderer.surface.write_to_png(png_path)
                print(f"   ✅ {png_path}")
                return
            cumulative += scene["durationSeconds"]
        return

    # === Mode scène unique ===
    if scene_index is not None:
        if scene_index >= len(episode["scenes"]):
            print(f"❌ Scène {scene_index} n'existe pas (max: {len(episode['scenes']) - 1})")
            return
        scene = episode["scenes"][scene_index]
        total_frames = int(scene["durationSeconds"] * fps)
        print(f"🎬 Rendu scène {scene_index}: {scene['id']} ({scene['durationSeconds']}s)")

        encoder = FFmpegEncoder(output_path, width, height, fps, crf)
        frames = animator.render_scene_frames(scene_index)
        encoder.encode_stream(frames, total_frames)
        return

    # === Rendu complet ===
    total_frames = animator.get_total_frames()
    total_sec = total_frames / fps

    print(f"   Durée totale : {total_sec:.0f}s ({total_frames} frames)")
    print(f"   Scènes : {len(episode['scenes'])}")
    print()

    # --- Phase 1 : Rendu vidéo ---
    print("━" * 60)
    print("🎨 Phase 1 — Rendu vectoriel Cairo → H.264")
    print("━" * 60)

    video_only_path = output_path.replace(".mp4", "_video.mp4") if audio_dir else output_path

    encoder = FFmpegEncoder(video_only_path, width, height, fps, crf)
    frames = animator.render_all_frames()
    success = encoder.encode_stream(frames, total_frames)

    if not success:
        print("❌ Échec du rendu vidéo")
        return

    render_time = time.time() - start_time
    ratio = total_sec / render_time if render_time > 0 else 0
    print(f"   ⚡ Rendu en {render_time:.1f}s ({ratio:.1f}× temps réel)")

    # --- Phase 2 : Audio (si disponible) ---
    if audio_dir:
        print(f"\n{'━' * 60}")
        print("🔊 Phase 2 — Mixage audio")
        print("━" * 60)

        audio_dir_path = Path(audio_dir)
        if not audio_dir_path.exists():
            print(f"   ⚠️  Dossier audio non trouvé : {audio_dir}")
            print(f"   → La vidéo sera muette")
        else:
            # Chercher un fichier audio de scène
            wav_files = sorted(audio_dir_path.glob("scene_*_complete.wav"))
            if wav_files:
                # Concaténer les WAV
                concat_wav = str(Path(output_path).parent / "_concat_audio.wav")
                wav_list_file = str(Path(output_path).parent / "_wav_list.txt")

                with open(wav_list_file, "w") as f:
                    for wav in wav_files:
                        f.write(f"file '{wav.resolve()}'\n")

                import subprocess
                subprocess.run([
                    "ffmpeg", "-y",
                    "-f", "concat", "-safe", "0",
                    "-i", wav_list_file,
                    "-c", "copy",
                    concat_wav,
                ], capture_output=True)

                # Mixer voix + musique sur la vidéo
                if music_path and Path(music_path).exists():
                    print(f"   🎵 Mixage voix + musique ({music_volume:.0%} volume musique)")
                    FFmpegMuxer.mix_audio_tracks(
                        video_only_path, concat_wav, music_path,
                        output_path, music_volume
                    )
                else:
                    print(f"   🎙️  Ajout des voix")
                    FFmpegMuxer.add_audio(video_only_path, concat_wav, output_path)

                # Nettoyage
                Path(concat_wav).unlink(missing_ok=True)
                Path(wav_list_file).unlink(missing_ok=True)
                if output_path != video_only_path:
                    Path(video_only_path).unlink(missing_ok=True)

                print(f"   ✅ Audio mixé")
            else:
                print(f"   ⚠️  Aucun fichier audio trouvé dans {audio_dir}")
                if output_path != video_only_path:
                    Path(video_only_path).rename(output_path)

    # === Résumé final ===
    elapsed = time.time() - start_time
    output_file = Path(output_path)

    if output_file.exists():
        size_mb = output_file.stat().st_size / (1024 * 1024)
        print(f"\n{'═' * 60}")
        print(f"✅ ÉPISODE RENDU AVEC SUCCÈS")
        print(f"{'═' * 60}")
        print(f"   📹 {output_path} ({size_mb:.1f} MB)")
        print(f"   ⏱️  {elapsed:.1f}s de rendu pour {total_sec:.0f}s de vidéo")
        print(f"   ⚡ {total_sec / elapsed:.1f}× temps réel")
        print()
    else:
        print(f"\n❌ Fichier de sortie non créé : {output_path}")


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="🎬 Loulou Engine v2 — Rendu vectoriel déterministe",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemples :
  python pipeline.py episodes/loulou-a-la-ferme.json
  python pipeline.py episodes/loulou-a-la-ferme.json --width 1280 --height 720
  python pipeline.py episodes/loulou-a-la-ferme.json --audio-dir audio/ --music audio/theme.mp3
  python pipeline.py episodes/loulou-a-la-ferme.json --preview 5.0
  python pipeline.py episodes/loulou-a-la-ferme.json --scene 2
        """
    )
    parser.add_argument("episode", help="Chemin vers le script JSON de l'épisode")
    parser.add_argument("-o", "--output", help="Chemin du MP4 de sortie")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--crf", type=int, default=18, help="Qualité (0=lossless, 23=défaut)")
    parser.add_argument("--audio-dir", help="Dossier contenant les WAV")
    parser.add_argument("--music", help="Musique de fond MP3")
    parser.add_argument("--music-volume", type=float, default=0.12)
    parser.add_argument("--scene", type=int, help="Rendre une seule scène (index)")
    parser.add_argument("--preview", type=float, help="Exporter une frame PNG à t=X secondes")

    args = parser.parse_args()

    render_episode(
        episode_path=args.episode,
        output_path=args.output,
        width=args.width,
        height=args.height,
        fps=args.fps,
        crf=args.crf,
        audio_dir=args.audio_dir,
        music_path=args.music,
        music_volume=args.music_volume,
        scene_index=args.scene,
        preview_frame=args.preview,
    )
