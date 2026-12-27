# ĐẶC TẢ NÂNG CẤP DỰ ÁN: ICTC CAMERA AN NINH (AI FACE GUARD)
**Thư mục gốc dự án:** `D:\Du_an\ICTC_camera_anninh`

Tài liệu này dùng để đưa trực tiếp vào **Antigravity** khi cần mở rộng dự án từ bản Core 1.0 lên hệ thống giám sát đa luồng chuyên nghiệp trên Windows.

---

## 1. Kiến trúc hiện có trong mã nguồn (Baseline 1.0)
- `main.py`: FastAPI Server + `CameraStreamWorker` chạy đa luồng đọc Webcam/RTSP, chống báo giả 4 khung hình liên tiếp và cơ chế Cooldown chống spam tin nhắn.
- `app/detector.py`: Hỗ trợ tự động **InsightFace (`buffalo_l` ArcFace 512-D)** và chế độ dự phòng **OpenCV Fallback** + gắn mã theo vết `ID #01`.
- `app/hud_renderer.py`: Vẽ khung góc chiến thuật (Corner Brackets), badge tiếng Việt có dấu bằng Pillow, đường chỉ dẫn vector và ô **PHÓNG TO KHUÔN MẶT (PIP)** góc phải trên.
- `app/notifier.py`: Bắn tin cảnh báo bất đồng bộ qua **Zalo Bot Webhook** và **Telegram Bot** kèm ảnh chụp bằng chứng, phát âm báo tại máy trực.
- `web/`: Giao diện Trung tâm Giám sát tối giản, đăng ký khuôn mặt nhân sự trực tiếp từ camera hoặc tải ảnh, cấu hình RTSP/Bot ngay trên giao diện.

---

## 2. Yêu cầu nâng cấp cho Antigravity (4 Phase tiếp theo)

### Phase 1: Đóng gói Cửa sổ Desktop Độc lập (PyWebView + System Tray + Popup Cảnh báo)
1. Tích hợp `pywebview` và `pystray` để mở ứng dụng thành cửa sổ Windows Desktop thực thụ (không cần mở trình duyệt rời), có icon sắc nét đa phân giải `ictc_cam.ico` dưới khay hệ thống (System Tray).
2. Khi phát hiện **Người lạ (0%)**, bật một **Popup Cảnh báo góc phải dưới màn hình Windows** kèm ảnh phóng to khuôn mặt và 2 nút bấm nhanh:
   - `[Định danh là Người quen]` (mở nhanh form lưu tên vào SQLite)
   - `[Bỏ qua 15 phút]`
3. Tích hợp giọng đọc tiếng Việt `edge-tts` (`vi-VN-NamMinhNeural`) phát thông báo ngắn tại máy trực: *"Cảnh báo, phát hiện người lạ tại Phòng làm việc"*.

### Phase 2: Nâng cấp Chống Giả mạo Khuôn mặt (Liveness / Anti-Spoofing) & Hàng rào ảo
1. Tích hợp mô hình `MiniFASNet` (ONNX nhẹ) để phân biệt người thật với kẻ gian giơ ảnh trên màn hình điện thoại trước ống kính.
2. Cho phép người dùng vẽ đa giác **Vùng Cấm (Virtual Fence / ROI)** trực tiếp bằng chuột trên khung video Web UI: chỉ khi người lạ bước vào vùng đa giác này mới bắn cảnh báo Zalo/Telegram.

### Phase 3: Quản lý Đa Camera (4-Grid RTSP) & Tự động Kết nối lại
1. Chuyển `CAMERA_SOURCE` đơn lẻ sang bảng `cameras` trong SQLite hỗ trợ 1–4 luồng RTSP đồng thời (chế độ lưới 2x2).
2. Đọc Sub-stream (640x360) để phát hiện chuyển động tiết kiệm CPU, khi phát hiện người mới lấy khung nét từ Main-stream (1080p) để cắt khuôn mặt rõ nhất gửi Zalo.

### Phase 4: Kết nối Nút tương tác 2 chiều trên Zalo Bot / Telegram Bot
1. Lắng nghe Webhook/Polling phản hồi từ điện thoại của người quản trị: cho phép bấm nút ngay dưới tin nhắn cảnh báo trên điện thoại để thêm nhanh khách quen hoặc bật còi báo động từ xa.
