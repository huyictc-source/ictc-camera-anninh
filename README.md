# ICTC CAMERA AN NINH AI — Surveillance Command Center v2.1.0

<p align="center">
  <img src="assets/ictc_cam.png" alt="ICTC Camera An Ninh AI" width="128" />
</p>

Hệ thống giám sát camera AI phát hiện người lạ, chống giả mạo khuôn mặt, phát hiện lảng vảng, phát hiện cháy/khói sớm và mô tả ngữ cảnh thông minh thuộc **Hệ sinh thái ICTC Giám sát**.

## Tính năng nổi bật (v2.1.0)
- **Nhận diện khuôn mặt Đa góc độ (Multi-Embedding):** Hỗ trợ InsightFace ArcFace 512-D (DirectML/CUDA/CPU) + OpenCV Fallback; phân nhóm **Nhân sự ICTC / Khách VIP / Danh sách đen (Blacklist)**.
- **Chống giả mạo khuôn mặt (Liveness / Anti-Spoofing):** Phát hiện hành vi giơ ảnh in hoặc màn hình điện thoại (hỗ trợ `MiniFASNet` ONNX + Heuristic dự phòng).
- **Chống lọt Người quay lưng / Che mặt + Best-Shot Selection:** Tự động chọn khung hình rõ nét nhất gửi Zalo/Telegram.
- **Hàng rào ảo (ROI Virtual Fence) & Phát hiện Lảng vảng (Loitering):** Vẽ đa giác vùng cấm trực tiếp trên video, cảnh báo khi đối tượng đứng quá ngưỡng giây quy định.
- **AI Phát hiện sớm Cháy / Khói (PCCC):** Bảo vệ phòng server, kho thiết bị ICTC ngay trên camera sẵn có.
- **AI Vision (VLM) Mô tả ngữ cảnh Tiếng Việt:** Kết nối Gemini Vision hoặc Local Ollama để mô tả đối tượng gửi Zalo/Telegram và tìm kiếm sự kiện theo từ khóa mô tả.
- **Quản lý Đa Camera (1x1 / 2x2 RTSP) & Cảnh báo 2 chiều:** Hỗ trợ Webcam/RTSP Sub-stream + Main-stream, Zalo Bot Webhook, Telegram Bot có nút bấm 2 chiều (`Đã xử lý`, `Bỏ qua 15 phút`, `Bật còi`), giọng đọc tiếng Việt `edge-tts` (`vi-VN-NamMinhNeural`), và **ICTC Ecosystem Webhook**.
- **Ứng dụng Windows Desktop độc lập & Tự động kiểm tra cập nhật:** Đóng gói `.exe` có icon `ictc_cam.ico`, chạy ngầm dưới System Tray, bật Popup cảnh báo góc phải dưới màn hình, kiểm tra bản cập nhật mới trực tiếp từ GitHub Releases.

## Cài đặt & Sử dụng nhanh

### Cách 1: Chạy bản đóng gói sẵn (Windows x64 Portable)
1. Tải file `ICTC_Camera_AnNinh_v2.1.0_Windows_x64.zip` từ mục **[Releases](https://github.com/huyictc-source/ictc-camera-anninh/releases)**.
2. Giải nén và chạy **`ICTC_Camera_AnNinh.exe`**.

### Cách 2: Chạy từ mã nguồn
```powershell
powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
.\run_app.bat
```

### Tự đóng gói bản phát hành `.exe` & `.zip`
```powershell
powershell -ExecutionPolicy Bypass -File .\build_release.ps1
```
