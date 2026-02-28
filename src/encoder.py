"""
============================================================
🎬 ENCODEUR FFMPEG — Streaming direct, zéro fichier temporaire
============================================================
Pipe les frames RGB brutes directement dans FFmpeg.
Pas de PNG, pas de disque, juste de la mémoire vers H.264.
"""

import subprocess
import shutil
from pathlib import Path
from typing import Iterator, Optional


class FFmpegEncoder:
    """
    Encode un flux de frames RGB brutes en vidéo H.264.
    Les frames sont pipées directement dans stdin de FFmpeg.
    """

    def __init__(
        self,
        output_path: str,
        width: int = 1920,
        height: int = 1080,
        fps: int = 30,
        crf: int = 18,
        audio_path: Optional[str] = None,
        preset: str = "medium",
    ):
        self.output_path = output_path
        self.width = width
        self.height = height
        self.fps = fps
        self.crf = crf
        self.audio_path = audio_path
        self.preset = preset
        self._proc: Optional[subprocess.Popen] = None
        self._frame_count = 0

        # Vérifier que FFmpeg est disponible
        if not shutil.which("ffmpeg"):
            raise RuntimeError(
                "FFmpeg non trouvé ! Installez-le :\n"
                "  Ubuntu/Debian : sudo apt install ffmpeg\n"
                "  macOS : brew install ffmpeg\n"
                "  Windows : choco install ffmpeg"
            )

    def start(self):
        """Démarre le processus FFmpeg en mode pipe."""
        cmd = [
            "ffmpeg", "-y",
            # Input : frames RGB brutes depuis stdin
            "-f", "rawvideo",
            "-pixel_format", "rgb24",
            "-video_size", f"{self.width}x{self.height}",
            "-framerate", str(self.fps),
            "-i", "pipe:0",
        ]

        # Audio optionnel
        if self.audio_path and Path(self.audio_path).exists():
            cmd.extend(["-i", self.audio_path])

        # Encodage H.264
        cmd.extend([
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", self.preset,
            "-crf", str(self.crf),
            "-movflags", "+faststart",     # Optimisé pour le streaming web
        ])

        # Audio si présent
        if self.audio_path and Path(self.audio_path).exists():
            cmd.extend([
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
            ])

        cmd.append(self.output_path)

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self._frame_count = 0

    def write_frame(self, rgb_data: bytes):
        """Écrit une frame RGB brute dans le pipe FFmpeg."""
        if self._proc is None:
            raise RuntimeError("Encoder non démarré. Appelez start() d'abord.")

        expected_size = self.width * self.height * 3
        if len(rgb_data) != expected_size:
            raise ValueError(
                f"Taille de frame incorrecte : {len(rgb_data)} bytes "
                f"(attendu {expected_size} pour {self.width}x{self.height}x3)"
            )

        try:
            self._proc.stdin.write(rgb_data)
            self._frame_count += 1
        except (BrokenPipeError, OSError):
            # FFmpeg peut fermer le pipe si -shortest est utilisé
            pass

    def finish(self) -> bool:
        """Ferme le pipe et attend la fin de l'encodage."""
        if self._proc is None:
            return False

        try:
            self._proc.stdin.close()
        except Exception:
            pass
        
        # Attendre que FFmpeg finisse d'encoder
        self._proc.wait(timeout=120)
        
        # Lire stderr pour les erreurs éventuelles
        stderr_text = ""
        try:
            if self._proc.stderr:
                stderr_text = self._proc.stderr.read().decode(errors="replace")
        except Exception:
            pass

        success = self._proc.returncode == 0

        if not success:
            print(f"❌ Erreur FFmpeg : {stderr_text[:500]}")
        else:
            size_mb = Path(self.output_path).stat().st_size / (1024 * 1024)
            duration_sec = self._frame_count / self.fps
            print(f"✅ {self.output_path} — {self._frame_count} frames, "
                  f"{duration_sec:.1f}s, {size_mb:.1f} MB")

        self._proc = None
        return success

    def encode_stream(self, frames: Iterator[bytes], total_frames: int = 0):
        """
        Encode un stream complet de frames.
        Affiche une barre de progression.
        """
        self.start()

        for i, frame in enumerate(frames):
            self.write_frame(frame)

            # Progression
            if i % self.fps == 0:
                sec = i // self.fps
                if total_frames > 0:
                    pct = int((i / total_frames) * 100)
                    bar_len = 40
                    filled = int(bar_len * pct / 100)
                    bar = "█" * filled + "░" * (bar_len - filled)
                    print(f"\r   [{bar}] {pct:3d}% ({sec}s)", end="", flush=True)
                else:
                    print(f"\r   ⏳ {sec}s encodées...", end="", flush=True)

        print()
        return self.finish()


class FFmpegMuxer:
    """Mixe plusieurs pistes vidéo et audio ensemble."""

    @staticmethod
    def concat_videos(video_paths: list[str], output_path: str) -> bool:
        """Concatène plusieurs vidéos MP4 en une seule."""
        list_file = Path(output_path).parent / "_concat_list.txt"
        with open(list_file, "w") as f:
            for path in video_paths:
                f.write(f"file '{Path(path).resolve()}'\n")

        result = subprocess.run([
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            output_path,
        ], capture_output=True)

        list_file.unlink(missing_ok=True)
        return result.returncode == 0

    @staticmethod
    def add_audio(video_path: str, audio_path: str, output_path: str,
                  audio_volume: float = 1.0) -> bool:
        """Ajoute une piste audio à une vidéo."""
        result = subprocess.run([
            "ffmpeg", "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-filter:a", f"volume={audio_volume}",
            "-shortest",
            output_path,
        ], capture_output=True)
        return result.returncode == 0

    @staticmethod
    def mix_audio_tracks(video_path: str, voice_path: str, music_path: str,
                         output_path: str, music_volume: float = 0.12) -> bool:
        """Mixe voix + musique de fond sur une vidéo."""
        result = subprocess.run([
            "ffmpeg", "-y",
            "-i", video_path,
            "-i", voice_path,
            "-i", music_path,
            "-filter_complex",
            f"[2:a]volume={music_volume}[bg];"
            f"[1:a][bg]amix=inputs=2:duration=first:dropout_transition=3[aout]",
            "-map", "0:v",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            output_path,
        ], capture_output=True)
        return result.returncode == 0
