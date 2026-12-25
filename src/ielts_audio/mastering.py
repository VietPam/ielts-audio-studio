"""Audio mastering utilities built on ffmpeg (EBU R128 loudness, silence, chime, assembly)."""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path


def run_ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def wav_info(path: str | Path) -> tuple[float, int, int]:
    """Return (duration_sec, sample_rate, channels) for a PCM WAV file."""
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        dur = wf.getnframes() / float(sr)
    return dur, sr, ch


def generate_chime(output_path: str | Path, duration_sec: float = 0.35, freq_hz: int = 880) -> None:
    fade_start = max(0.05, duration_sec - 0.18)
    run_ffmpeg([
        "-f", "lavfi",
        "-i", f"sine=frequency={freq_hz}:sample_rate=44100:duration={duration_sec:.3f}",
        "-af", f"volume=0.18,afade=t=in:st=0:d=0.02,afade=t=out:st={fade_start:.2f}:d=0.18",
        "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
        str(output_path),
    ])


def generate_silence(output_path: str | Path, duration_sec: float) -> None:
    run_ffmpeg([
        "-f", "lavfi",
        "-i", "anullsrc=r=44100:cl=mono",
        "-t", f"{duration_sec:.3f}",
        "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
        str(output_path),
    ])


def normalize_speech(
    input_path: str | Path,
    output_path: str | Path,
    target_lufs: float = -16.0,
    telephone_fx: bool = False,
) -> None:
    """Normalize speech track to broadcast IELTS loudness (-16 LUFS, 44.1kHz mono PCM16)."""
    filters: list[str] = []
    if telephone_fx:
        filters.append("highpass=f=300,lowpass=f=3400")
    filters.append(f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11")

    run_ffmpeg([
        "-i", str(input_path),
        "-af", ",".join(filters),
        "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
        str(output_path),
    ])


def assemble_episode(
    segment_paths: list[Path],
    output_wav: Path,
    output_mp3: Path,
    mp3_bitrate: str = "192k",
) -> None:
    """Concatenate normalized PCM WAV segments and encode final WAV + MP3."""
    concat_file = output_wav.parent / "concat.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for p in segment_paths:
            f.write(f"file '{p.resolve()}'\n")

    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(output_wav)])
    run_ffmpeg(["-i", str(output_wav), "-b:a", mp3_bitrate, str(output_mp3)])
