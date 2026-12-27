# Changelog — ICTC Camera An Ninh AI

## [2.1.0] - 2026-12-27
### Tính năng AI mới
- **Chống lọt Người chưa lộ mặt (`person_no_face`)**: Phát hiện người quay lưng, đội mũ hoặc đeo khẩu trang bước vào Vùng Cấm (ROI).
- **Best-Shot Selection**: Tự động chấm điểm độ nét (Laplacian + kích thước + độ sáng) để chọn khung hình rõ nhất gửi Zalo/Telegram.
- **Phát hiện Lảng vảng (`loitering`)**: Theo dõi thời gian dừng chân (`dwell_seconds`) theo Track ID trong Vùng Cấm, tự động nâng cấp báo động còi & giọng đọc AI.
- **AI Phát hiện sớm Cháy / Khói (`fire_smoke`)**: Hỗ trợ ONNX (`data/models/fire_smoke.onnx`) kèm thuật toán thị giác đa khung hình chống báo giả cho phòng máy/kho thiết bị ICTC.
- **AI Vision (VLM) Mô tả ngữ cảnh Tiếng Việt**: Hỗ trợ Google Gemini Vision API & Local Ollama/OpenAI-Compatible; tự động mô tả đối tượng gửi Zalo/Telegram và tìm kiếm sự kiện theo từ khóa mô tả AI.

### Giao diện, Đóng gói & Hệ sinh thái
- **Command Center 2.0 (Dark Mode OLED)**: 5 phân hệ Sidebar (*Giám sát trực tiếp 1x1/2x2 + Vẽ ROI*, *Sự kiện & Bằng chứng + Timeline + Lightbox 1-Click định danh*, *Hồ sơ Định danh đa góc mặt + VIP/Blacklist*, *Thống kê & Xuất CSV*, *Cấu hình Hệ sinh thái*).
- **Ứng dụng Windows Desktop độc lập**: Tích hợp `pywebview`, `pystray` System Tray, Popup cảnh báo góc phải dưới màn hình, giọng đọc tiếng Việt `edge-tts` (`vi-VN-NamMinhNeural`), và icon đa độ phân giải `ictc_cam.ico`.
- **Kiểm tra cập nhật tự động (GitHub Releases)**: Tích hợp nút kiểm tra phiên bản mới trực tiếp từ GitHub Releases ngay trên giao diện.
- **Đóng gói phát hành Windows x64**: Script `build_release.ps1` tự động tạo `ICTC_Camera_AnNinh.exe` và gói Portable `.zip`.

## [1.0.0] - 2026-12-27
- Bản nền tảng đầu tiên: FastAPI + InsightFace/OpenCV Fallback + Tactical HUD + Zalo/Telegram Webhook.
