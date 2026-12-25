"""Qwen3-TTS renderer: VoiceDesign -> Base voice cloning with Voice Bank & resume."""

from __future__ import annotations

import gc
import importlib.util
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from ielts_audio.mastering import (
    assemble_episode,
    generate_chime,
    generate_silence,
    normalize_speech,
    wav_info,
)

DEFAULT_VOICE_DESIGN_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"
DEFAULT_BASE_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"


def _query_gpu() -> str:
    try:
        return subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"],
            text=True,
        ).strip()
    except Exception:
        return "N/A"


def _load_voice_bank(voice_dir: Path) -> dict[str, dict[str, str]]:
    manifest = voice_dir / "voices.json"
    if not manifest.exists():
        return {}
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    bank: dict[str, dict[str, str]] = {}
    for spk, cfg in raw.items():
        audio_path = Path(cfg["audio_path"])
        if not audio_path.is_absolute():
            audio_path = (voice_dir / audio_path).resolve()
        if audio_path.exists():
            bank[spk] = {"audio_path": str(audio_path), "text": cfg["text"]}
    return bank


def _save_voice_bank(voice_dir: Path, bank: dict[str, dict[str, str]]) -> None:
    voice_dir.mkdir(parents=True, exist_ok=True)
    serialized: dict[str, dict[str, str]] = {}
    for spk, cfg in bank.items():
        p = Path(cfg["audio_path"])
        try:
            rel = str(p.resolve().relative_to(voice_dir.resolve()))
        except ValueError:
            rel = str(p)
        serialized[spk] = {"audio_path": rel, "text": cfg["text"]}
    (voice_dir / "voices.json").write_text(
        json.dumps(serialized, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _load_qwen_model(model_id: str) -> Any:
    import torch
    from qwen_tts import Qwen3TTSModel

    has_cuda = torch.cuda.is_available()
    device = "cuda:0" if has_cuda else "cpu"
    if has_cuda:
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        attn_impl = "flash_attention_2" if importlib.util.find_spec("flash_attn") else "sdpa"
    else:
        dtype = torch.float32
        attn_impl = "sdpa"

    print(f"Loading {model_id} (device={device}, dtype={dtype}, attn={attn_impl})...", flush=True)
    return Qwen3TTSModel.from_pretrained(
        model_id,
        device_map=device,
        dtype=dtype,
        attn_implementation=attn_impl,
    )


def _unload_model(model: Any) -> None:
    import torch

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def render_script(
    script_path: str | Path,
    output_dir: str | Path,
    mode: str | None = None,
    voice_bank_dir: str | Path | None = None,
    force: bool = False,
    redesign_voices: bool = False,
) -> dict[str, Any]:
    """Render an IELTS JSON script end-to-end via Qwen3-TTS VoiceDesign -> Base Clone."""
    script_file = Path(script_path).resolve()
    script = json.loads(script_file.read_text(encoding="utf-8"))
    meta = script["meta"]
    speakers: dict[str, dict[str, str]] = script.get("speakers", {})

    episode_id = meta.get("episode_id", script_file.stem)
    active_mode = mode or meta.get("mode", "practice")
    language = meta.get("language", "English")
    voice_design_model_id = meta.get("voice_design_model", DEFAULT_VOICE_DESIGN_MODEL)
    base_model_id = meta.get("base_model", DEFAULT_BASE_MODEL)
    target_lufs = float(meta.get("target_lufs", -16.0))

    ep_dir = Path(output_dir).resolve() / episode_id
    raw_dir = ep_dir / "raw"
    norm_dir = ep_dir / "norm"
    raw_dir.mkdir(parents=True, exist_ok=True)
    norm_dir.mkdir(parents=True, exist_ok=True)

    voice_dir = Path(voice_bank_dir).resolve() if voice_bank_dir else (ep_dir / "voices")
    voice_dir.mkdir(parents=True, exist_ok=True)
    voice_bank = _load_voice_bank(voice_dir)

    if redesign_voices:
        force = True

    segments = script["segments"]
    pending_tts = [
        seg for seg in segments
        if seg["type"] == "tts" and (force or not (raw_dir / f"{seg['id']}.wav").exists())
    ]

    t_wall_start = time.time()
    gen_times: dict[str, float] = {}

    if pending_tts:
        import soundfile as sf

        needed_speakers = list(dict.fromkeys(seg["speaker"] for seg in pending_tts))
        missing_speakers = [
            spk for spk in needed_speakers
            if redesign_voices or spk not in voice_bank
        ]

        # Stage 1: Design missing character voices with VoiceDesign and persist to voice_dir
        if missing_speakers:
            design_model = _load_qwen_model(voice_design_model_id)
            try:
                for spk in missing_speakers:
                    cfg = speakers[spk]
                    sample_text = cfg["sample_text"]
                    instruct = cfg["instruct"]
                    print(f"[VoiceDesign] Designing voice '{spk}'...", flush=True)
                    t0 = time.time()
                    wavs, sr = design_model.generate_voice_design(
                        text=sample_text,
                        language=language,
                        instruct=instruct,
                    )
                    voice_wav = voice_dir / f"{spk}.wav"
                    sf.write(voice_wav, wavs[0], sr)
                    voice_bank[spk] = {"audio_path": str(voice_wav), "text": sample_text}
                    _save_voice_bank(voice_dir, voice_bank)
                    print(f"    -> Saved {voice_wav} ({time.time() - t0:.2f}s)", flush=True)
            finally:
                _unload_model(design_model)
        else:
            print(f"Reusing cached voice bank for {needed_speakers} from {voice_dir}", flush=True)

        # Stage 2: Lock each character via Base create_voice_clone_prompt & render pending turns
        base_model = _load_qwen_model(base_model_id)
        try:
            prompts: dict[str, Any] = {}
            for spk in needed_speakers:
                ref = voice_bank[spk]
                print(f"[VoiceClone] Locking prompt for '{spk}' ({Path(ref['audio_path']).name})...", flush=True)
                prompts[spk] = base_model.create_voice_clone_prompt(
                    ref_audio=ref["audio_path"],
                    ref_text=ref["text"],
                )

            for idx, seg in enumerate(pending_tts, start=1):
                sid = seg["id"]
                spk = seg["speaker"]
                raw_path = raw_dir / f"{sid}.wav"
                print(f"[TTS {idx}/{len(pending_tts)}] {sid} ({spk})...", flush=True)
                t0 = time.time()
                wavs, sr = base_model.generate_voice_clone(
                    text=seg["text"],
                    language=language,
                    voice_clone_prompt=prompts[spk],
                )
                sf.write(raw_path, wavs[0], sr)
                gen_times[sid] = time.time() - t0
                print(f"    -> Generated {raw_path.name} ({gen_times[sid]:.2f}s)", flush=True)
        finally:
            _unload_model(base_model)
    else:
        print("All TTS segments cached; skipping GPU synthesis and running mastering only.", flush=True)

    # Stage 3: Mastering (-16 LUFS, chime, silence, telephone FX) & final assembly
    report_segments: list[dict[str, Any]] = []
    concat_files: list[Path] = []
    cursor = 0.0

    for idx, seg in enumerate(segments, start=1):
        sid = seg["id"]
        stype = seg["type"]
        norm_path = norm_dir / f"{sid}.wav"

        if stype == "chime":
            dur = float(seg.get("duration_sec", 0.35))
            generate_chime(norm_path, duration_sec=dur)
            actual_dur, _, _ = wav_info(norm_path)
            report_segments.append({
                "id": sid, "type": stype,
                "start_sec": round(cursor, 2), "end_sec": round(cursor + actual_dur, 2),
                "duration_sec": round(actual_dur, 2),
            })
            cursor += actual_dur
            concat_files.append(norm_path)

        elif stype == "silence":
            if active_mode == "exam" and "exam_duration_sec" in seg:
                dur = float(seg["exam_duration_sec"])
            else:
                dur = float(seg["duration_sec"])
            generate_silence(norm_path, duration_sec=dur)
            actual_dur, _, _ = wav_info(norm_path)
            report_segments.append({
                "id": sid, "type": stype,
                "start_sec": round(cursor, 2), "end_sec": round(cursor + actual_dur, 2),
                "duration_sec": round(actual_dur, 2),
            })
            cursor += actual_dur
            concat_files.append(norm_path)

        elif stype == "tts":
            raw_path = raw_dir / f"{sid}.wav"
            spk = seg["speaker"]
            reused_cache = sid not in gen_times
            gen_sec = gen_times.get(sid, 0.0)

            normalize_speech(
                raw_path,
                norm_path,
                target_lufs=target_lufs,
                telephone_fx=bool(seg.get("telephone_fx", False)),
            )
            actual_dur, sr, _ = wav_info(norm_path)
            rtf = (gen_sec / actual_dur) if (actual_dur > 0 and not reused_cache) else 0.0
            status_str = "cached" if reused_cache else f"gen={gen_sec:.2f}s, RTF={rtf:.3f}"
            print(f"[Master {idx}/{len(segments)}] {sid}: dur={actual_dur:.2f}s ({status_str})", flush=True)

            report_segments.append({
                "id": sid, "type": stype, "speaker": spk,
                "role": speakers.get(spk, {}).get("role", seg.get("role", "")),
                "cached": reused_cache,
                "start_sec": round(cursor, 2), "end_sec": round(cursor + actual_dur, 2),
                "duration_sec": round(actual_dur, 2),
                "gen_sec": round(gen_sec, 2),
                "rtf": round(rtf, 3),
                "sample_rate": sr,
            })
            cursor += actual_dur
            concat_files.append(norm_path)

        else:
            raise ValueError(f"Unsupported segment type: {stype!r}")

    final_wav = ep_dir / f"{episode_id}_{active_mode}.wav"
    final_mp3 = ep_dir / f"{episode_id}_{active_mode}.mp3"
    assemble_episode(concat_files, final_wav, final_mp3)

    total_dur, sr, _ = wav_info(final_wav)
    report: dict[str, Any] = {
        "status": "DONE",
        "episode_id": episode_id,
        "title": meta.get("title", episode_id),
        "mode": active_mode,
        "voice_design_model": voice_design_model_id,
        "base_model": base_model_id,
        "voice_bank_dir": str(voice_dir),
        "target_lufs": target_lufs,
        "final_wav": str(final_wav),
        "final_mp3": str(final_mp3),
        "wav_size_kb": round(final_wav.stat().st_size / 1024.0, 1),
        "mp3_size_kb": round(final_mp3.stat().st_size / 1024.0, 1),
        "total_duration_sec": round(total_dur, 2),
        "total_wall_sec": round(time.time() - t_wall_start, 2),
        "sample_rate": sr,
        "gpu": _query_gpu(),
        "segments": report_segments,
    }
    report_path = ep_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"ALL DONE! Final MP3: {final_mp3} ({total_dur:.2f}s, {report['mp3_size_kb']} KB)", flush=True)
    return report
