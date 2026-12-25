"""CLI entry point for IELTS Audio Studio."""

from __future__ import annotations

import argparse
import sys

from ielts_audio.renderer import render_script


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ielts-audio",
        description="Generate authentic IELTS Listening audio using Qwen3-TTS (VoiceDesign -> Base Clone).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_render = sub.add_parser("render", help="Render an IELTS JSON script to WAV/MP3")
    p_render.add_argument("script", help="Path to IELTS JSON script (e.g. scripts/part1_sports_centre.json)")
    p_render.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory for episode outputs (use Google Drive path on Colab to persist)",
    )
    p_render.add_argument(
        "--mode",
        choices=["practice", "exam"],
        default=None,
        help="Override pause mode: 'practice' (short pauses) or 'exam' (full IELTS reading pauses)",
    )
    p_render.add_argument(
        "--voice-bank",
        default=None,
        help="Directory for reusable designed voice WAVs + voices.json (defaults to <output-dir>/<episode_id>/voices)",
    )
    p_render.add_argument(
        "--force",
        action="store_true",
        help="Re-render all TTS segments even if cached raw WAVs already exist",
    )
    p_render.add_argument(
        "--redesign-voices",
        action="store_true",
        help="Regenerate character anchor voices with VoiceDesign (implies --force)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "render":
        render_script(
            script_path=args.script,
            output_dir=args.output_dir,
            mode=args.mode,
            voice_bank_dir=args.voice_bank,
            force=args.force,
            redesign_voices=args.redesign_voices,
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
