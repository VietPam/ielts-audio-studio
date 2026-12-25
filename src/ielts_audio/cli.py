"""CLI entry point for IELTS Audio Studio."""

from __future__ import annotations

import argparse
import sys

from ielts_audio.renderer import render_script


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ielts-audio",
        description="Generate authentic IELTS Listening audio using Fish Audio Drama 3.",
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
        "--server-url",
        default="http://localhost:8000/v1/audio/speech",
        help="SGLang-Omni /v1/audio/speech endpoint URL",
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
        help="Optional directory containing voices.json and reference WAV clips",
    )
    p_render.add_argument(
        "--force",
        action="store_true",
        help="Re-render all TTS segments even if cached raw WAVs already exist",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "render":
        render_script(
            script_path=args.script,
            output_dir=args.output_dir,
            server_url=args.server_url,
            mode=args.mode,
            voice_bank_dir=args.voice_bank,
            force=args.force,
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
