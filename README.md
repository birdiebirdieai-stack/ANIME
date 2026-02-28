# 🎬 Loulou Engine v2 — Moteur d'animation pour dessins animés enfants

Pipeline automatisé pour créer des épisodes de dessin animé à partir de sprite sheets PNG + audio TTS.

## Architecture

```
Sprite sheets PNG (Gemini) → Découpe auto → Cairo (rendu frame-by-frame) → FFmpeg → MP4
                                              ↑
Gemini TTS → WAV par réplique → Mesure durées → Recalage timing JSON
```

## Installation

```bash
pip install -r requirements.txt
# FFmpeg requis
sudo apt install ffmpeg  # Linux
brew install ffmpeg       # macOS
```

## Structure du projet

```
src/
├── renderer.py              # Moteur de rendu Cairo (décors, formes, bulles)
├── scene_animator.py         # Animateur de scène (lit JSON, calcule états)
├── encoder.py                # Encodeur FFmpeg (streaming direct stdin)
├── easing.py                 # Fonctions d'interpolation (ease, bounce, spring...)
├── audio_first_pipeline.py   # Pipeline complet : script → audio → rendu
├── cut_sprites.py            # Découpeur automatique de sprite sheets
├── cut_character.py          # Découpeur de personnage en parties (rigging)
├── rigged_character.py       # Animateur de personnage riggé PNG
├── sprite_character.py       # Animateur par sprite sheets (frame switching)
└── pipeline.py               # Point d'entrée CLI

assets/
├── sprites/                  # Sprite sheets découpés par personnage
│   ├── loulou/              # Frames individuelles + manifest JSON
│   └── walk_cycle/          # Cycle de marche extrait
└── characters/              # Personnages riggés (approche alternative)

episodes/                     # Scripts JSON des épisodes
```

## Workflow

### 1. Générer les sprite sheets dans Gemini

Pour chaque personnage, générer dans Gemini AI Studio :
- Un cycle de marche (8 frames, fond noir ou transparent)
- Un idle (4-6 frames)
- Des expressions (parler, joie, surprise...)

### 2. Découper automatiquement

```bash
python src/cut_sprites.py mon_sprite_sheet.png -o assets/sprites/loulou -n loulou
```

### 3. Générer l'audio (pipeline audio-first)

```bash
export GOOGLE_API_KEY="votre_clé"
python src/audio_first_pipeline.py "Loulou à la ferme" --step audio
```

### 4. Rendre la vidéo

```bash
python src/audio_first_pipeline.py "Loulou à la ferme" --step render
```

### Ou tout d'un coup

```bash
python src/audio_first_pipeline.py "Loulou à la ferme"
```

## Performance

- Résolution : 1920×1080 @ 30fps (configurable)
- Rendu : ~7× temps réel (160s d'épisode en 22s)
- Zéro navigateur, zéro JavaScript, 100% Python
- Streaming direct FFmpeg (pas de fichiers temporaires)

## Dépendances

- **pycairo** : Rendu vectoriel (même moteur que Firefox/GTK)
- **Pillow** : Chargement PNG
- **numpy** : Manipulation pixels
- **scipy** : Détection composantes connexes (découpe sprites)
- **requests** : Appels API Gemini
- **FFmpeg** : Encodage H.264
