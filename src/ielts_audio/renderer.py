"""Drama 3 TTS renderer with Voice Bank consistency and crash-safe resume."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

from ielts_audio.mastering import (
    assemble_episode,
    generate_chime,
    generate_silence,
    normalize_speech,
    wav_info,
)


def _load_voice_bank(voice_bank_dir: Path | None) -> dict[str, dict[str, str]]:
    """Load optional pre-recorded voice references from <voice_bank_dir>/voices.json."""
    if not voice_bank_dir:
        return {}
    manifest = voice_bank_dir / "voices.json"
    if not manifest.exists():
        return {}
    data = json.loads(manifest.read_text(encoding="utf-8"))
    bank: dict[str, dict[str, str]] = {}
    for spk, cfg in data.items():
        audio_path = Path(cfg["audio_path"])
        if not audio_path.is_absolute():
            audio_path = (voice_bank_dir / audio_path).resolve()
        if audio_path.exists():
            bank[spk] = {"audio_path": str(audio_path), "text": cfg["text"]}
    return bank


def _query_gpu() -> str:
    try:
        return subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"],
            text=True,
        ).strip()
    except Exception:
        return "N/A"


def render_script(
    script_path: str | Path,
    output_dir: str | Path,
    server_url: str = "http://localhost:8000/v1/audio/speech",
    mode: str | None = None,
    voice_bank_dir: str | Path | None = None,
    force: bool = False,
    timeout_sec: int = 180,
) -> dict[str, Any]:
    """Render an IELTS JSON script end-to-end into mastered WAV/MP3 + report.json."""
    script_file = Path(script_path).resolve()
    script = json.loads(script_file.read_text(encoding="utf-8"))
    meta = script["meta"]

    episode_id = meta.get("episode_id", script_file.stem)
    active_mode = mode or meta.get("mode", "practice")
    model_id = meta.get("model", "fishaudio/drama-3-int4")
    target_lufs = float(meta.get("target_lufs", -16.0))

    ep_dir = Path(output_dir).resolve() / episode_id
    raw_dir = ep_dir / "raw"
    norm_dir = ep_dir / "norm"
    raw_dir.mkdir(parents=True, exist_ok=True)
    norm_dir.mkdir(parents=True, exist_ok=True)

    voice_bank = _load_voice_bank(Path(voice_bank_dir).resolve() if voice_bank_dir else None)
    if voice_bank:
        print(f"Loaded {len(voice_bank)} preset voice(s) from Voice Bank: {list(voice_bank)}", flush=True)

    segments = script["segments"]
    report_segments: list[dict[str, Any]] = []
    concat_files: list[Path] = []
    cursor = 0.0
    t_wall_start = time.time()

    for idx, seg in enumerate(segments, start=1):
        sid = seg["id"]
        stype = seg["type"]
        norm_path = norm_dir / f"{sid}.wav"
        print(f"[{idx}/{len(segments)}] {sid} ({stype})...", flush=True)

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
            used_ref = spk in voice_bank
            reused_cache = False
            gen_sec = 0.0

            if raw_path.exists() and not force:
                reused_cache = True
                print(f"    -> RESUME: reusing cached {raw_path.name}", flush=True)
            else:
                payload: dict[str, Any] = {
                    "model": model_id,
                    "input": seg["text"],
                    "response_format": "wav",
                }
                if spk in voice_bank:
                    payload["references"] = [voice_bank[spk]]

                t0 = time.time()
                resp = requests.post(server_url, json=payload, timeout=timeout_sec)
                gen_sec = time.time() - t0
                if resp.status_code != 200:
                    print(f"    ERROR {resp.status_code}: {resp.text[:300]}", flush=True)
                    resp.raise_for_status()
                raw_path.write_bytes(resp.content)

            # Register first line of each speaker into Voice Bank for consistent voice cloning
            if spk not in voice_bank and "ref_text" in seg:
                voice_bank[spk] = {"audio_path": str(raw_path), "text": seg["ref_text"]}
                print(f"    -> Registered voice reference for '{spk}'", flush=True)

            normalize_speech(
                raw_path,
                norm_path,
                target_lufs=target_lufs,
                telephone_fx=bool(seg.get("telephone_fx", False)),
            )
            actual_dur, sr, _ = wav_info(norm_path)
            rtf = (gen_sec / actual_dur) if (actual_dur > 0 and not reused_cache) else 0.0
            status_str = "cached" if reused_cache else f"gen={gen_sec:.2f}s, RTF={rtf:.3f}"
            print(f"    -> DONE {sid}: dur={actual_dur:.2f}s ({status_str})", flush=True)

            report_segments.append({
                "id": sid, "type": stype, "speaker": spk,
                "role": seg.get("role", ""),
                "used_ref": used_ref,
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
        "model": model_id,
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
