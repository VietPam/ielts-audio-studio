# IELTS Audio Studio

Pipeline tạo audio **IELTS Listening** chuẩn phòng thu bằng **Qwen3-TTS** (`VoiceDesign` → `Base` Clone) trên **Google Colab Pro (A100)** kết hợp mastering **EBU R128 (-16 LUFS)** qua `ffmpeg`.

## Luồng hoạt động (2 giai đoạn)
1. **VoiceDesign** (`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign`): thiết kế 1 clip giọng mẫu cho từng nhân vật chưa có trong `voice_bank/` dựa trên mô tả ngôn ngữ tự nhiên (`speakers.<name>.instruct`), lưu vĩnh viễn vào `voice_bank/` rồi giải phóng VRAM.
2. **Base Voice Clone** (`Qwen/Qwen3-TTS-12Hz-1.7B-Base`): gọi `create_voice_clone_prompt` 1 lần/nhân vật để khóa chất giọng nhất quán xuyên suốt toàn bộ hội thoại, render các lượt thoại còn thiếu (`raw/`), sau đó mastering `ffmpeg` (`-16 LUFS`, chime, silence, telephone FX) và xuất WAV/MP3 + `report.json`.

## Cấu trúc thư mục
```text
ielts-audio-studio/
├── notebooks/colab_runner.ipynb   # Notebook chạy trên Colab Pro A100
├── scripts/
│   └── part1_sports_centre.json   # Kịch bản mẫu IELTS Listening Part 1
└── src/ielts_audio/
    ├── cli.py                     # CLI: python -m ielts_audio render ...
    ├── renderer.py                # Qwen3-TTS VoiceDesign -> Base Clone + Resume + report.json
    └── mastering.py               # ffmpeg: -16 LUFS, chime, silence, telephone FX, WAV/MP3
```

## Sử dụng CLI
```bash
# Chế độ luyện tập (khoảng lặng đọc đề ngắn 4s)
python3 -m ielts_audio render scripts/part1_sports_centre.json \
  --output-dir /content/drive/MyDrive/ielts-audio-studio/outputs \
  --voice-bank /content/drive/MyDrive/ielts-audio-studio/voice_bank \
  --mode practice

# Chế độ thi thật (khoảng lặng đọc đề 20s / kiểm tra đáp án 30s — tự tái dùng raw WAV đã cache)
python3 -m ielts_audio render scripts/part1_sports_centre.json \
  --output-dir /content/drive/MyDrive/ielts-audio-studio/outputs \
  --voice-bank /content/drive/MyDrive/ielts-audio-studio/voice_bank \
  --mode exam

# Sinh lại giọng mẫu mới bằng VoiceDesign (nếu muốn đổi chất giọng)
python3 -m ielts_audio render scripts/part1_sports_centre.json \
  --output-dir /content/drive/MyDrive/ielts-audio-studio/outputs \
  --voice-bank /content/drive/MyDrive/ielts-audio-studio/voice_bank \
  --redesign-voices
```
