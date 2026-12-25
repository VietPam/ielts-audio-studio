# IELTS Audio Studio

Pipeline tạo audio **IELTS Listening** chuẩn phòng thu bằng **Fish Audio Drama 3** (`fishaudio/drama-3-int4`) trên **Google Colab Pro (A100)** kết hợp mastering **EBU R128 (-16 LUFS)** qua `ffmpeg`.

## Kiến trúc lưu trữ (không bao giờ mất file khi đóng tab Colab)
- **Git / GitHub**: Lưu toàn bộ source code (`src/`), kịch bản JSON (`scripts/`), và notebook chạy (`notebooks/colab_runner.ipynb`).
- **Google Drive**: Lưu toàn bộ audio sinh ra (`outputs/`) và kho giọng mẫu (`voice_bank/`). Hỗ trợ **resume tự động** nếu phiên Colab bị ngắt giữa chừng.

## Cấu trúc thư mục
```text
ielts-audio-studio/
├── notebooks/colab_runner.ipynb   # Notebook chạy trên Colab Pro A100
├── scripts/
│   └── part1_sports_centre.json   # Kịch bản mẫu IELTS Listening Part 1
└── src/ielts_audio/
    ├── cli.py                     # CLI: python -m ielts_audio render ...
    ├── renderer.py                # Gọi Drama 3 + Voice Bank + Resume + report.json
    └── mastering.py               # ffmpeg: -16 LUFS, chime, silence, telephone FX, WAV/MP3
```

## Sử dụng CLI
```bash
# Chế độ luyện tập (khoảng lặng đọc đề ngắn 4s)
python3 -m ielts_audio render scripts/part1_sports_centre.json \
  --output-dir /content/drive/MyDrive/ielts-audio-studio/outputs \
  --mode practice

# Chế độ thi thật (khoảng lặng đọc đề 20s / kiểm tra đáp án 30s)
python3 -m ielts_audio render scripts/part1_sports_centre.json \
  --output-dir /content/drive/MyDrive/ielts-audio-studio/outputs \
  --mode exam
```

## Voice Bank tùy chọn (giữ giọng chuẩn cố định qua nhiều bài)
Tạo file `voice_bank/voices.json` trên Google Drive:
```json
{
  "narrator": {
    "audio_path": "narrator_uk_rp.wav",
    "text": "Transcript chính xác của clip giọng mẫu."
  }
}
```
Nếu không truyền `--voice-bank`, pipeline sẽ tự dùng lượt nói đầu tiên của mỗi nhân vật làm reference để giữ giọng nhất quán 100% trong suốt bài.
