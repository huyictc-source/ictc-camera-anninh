# Changelog — ICTC Camera An Ninh AI

## [3.3.0] - 2027-01-02
### Cảm biến Sóng Wi-Fi CSI (ESP32-S3 Radar) & Sensor Fusion với Camera AI
- **Engine xử lý sóng Wi-Fi CSI (`app/wifi_csi.py`)**: Hỗ trợ đọc trực tiếp gói `CSI_DATA` chuẩn Espressif qua cổng **USB Serial (COM, 921600 baud)**, qua **HTTP Webhook LAN (`POST /api/wifi-csi/ingest`)**, và **Chế độ Giả lập Demo** (4 kịch bản: Phòng trống / 1 người ngồi / Di chuyển / Nhiều người) để kiểm thử ngay trên Windows.
- **Sensor Fusion 2 tầng (Camera AI + Sóng Wi-Fi)**:
  - Khi Camera bị che ống kính / mất tín hiệu (`camera_tamper`) ĐỒNG THỜI sóng Wi-Fi ghi nhận người di chuyển → nâng cấp **Báo động đỏ `tamper_fusion`** kèm còi & giọng đọc Nam Minh.
  - Phát hiện chuyển động ở góc khuất / phòng tắt đèn qua sóng Wi-Fi (`wifi_csi_motion`).
- **Giao diện Radar Sóng Wi-Fi (CSI)**: Biểu đồ sóng dao động thời gian thực (SVG Waveform), chỉ số `Motion Index`, ước lượng mật độ người, nút **Hiệu chuẩn nền phòng trống (10s)** và chọn cổng COM.
- **Tặng kèm Firmware mẫu ESP32-S3**: `tools/esp32_csi_firmware/ictc_wifi_csi_node.ino`.

## [3.2.0] - 2027-01-01
### Hardening Bảo mật P0, Sửa triệt để AI Ngất xỉu 3 Pha & Bộ Kiểm thử Hồi quy (`pytest`)
- **Sửa triệt để lỗi báo giả Ngất xỉu trên Webcam (`app/behavior_ai.py`)**: Xóa bỏ hoàn toàn nhánh đoán mò theo tọa độ khuôn mặt đứng thẳng (`fy_norm > 0.78`), chuyển sang **Máy trạng thái 3 Pha (`3-Phase Pose State Machine`)** có bộ lọc bán thân Anti-Webcam Guard (`0%` báo giả khi đứng/ngồi trước webcam) và tính chuyển động cục bộ theo từng vùng người.
- **Vá toàn diện Bảo mật P0**:
  - Whitelist cứng URL tải cập nhật từ máy chủ phát hành chính thức + bắt buộc xác thực `SHA-256` + khóa `require_admin` cho `/api/update/download`.
  - Gắn `require_admin` cho toàn bộ API nhạy cảm (`/api/settings`, `/api/system/backup`, `/api/cameras`, `/api/cameras/{id}/roi`, `/api/enroll`, `/api/license/activate`), che mặt nạ token/API Key khi trả về giao diện.
  - Băm mã PIN bằng `PBKDF2-HMAC-SHA256`, chống dò mật khẩu (khóa 60s sau 5 lần sai) + phiên tự hết hạn sau 12 giờ.
  - Bổ sung `escapeHtml()` chống Stored XSS trên toàn bộ giao diện và phím `Escape` đóng modal nhanh.
- **Tối ưu hiệu năng & Kiểm thử tự động**: Cache JPEG bytes theo từng khung hình cho đa tab xem cùng lúc; bổ sung bộ kiểm thử hồi quy tự động `tests/` (`pytest`).

## [3.1.1] - 2026-12-27
### Tinh chỉnh Giao diện & Trải nghiệm Cập nhật
- **Ẩn chữ GitHub hoàn toàn trên giao diện**: Tự động kiểm tra bản mới ngầm khi khởi động; chỉ hiển thị nút nổi bật **`Có phiên bản mới vX.Y.Z · Cập nhật`** khi thực sự có bản phát hành mới — click vào để cập nhật tự động 1-Click.
- **Tối ưu kích thước Popup cảnh báo Windows** (`420x188`) chống cắt chữ trên màn hình có tỷ lệ phóng lớn 125%–150%.

## [3.1.0] - 2026-12-27
### AI Hành vi Khẩn cấp & Giám sát Kỷ luật Công vụ (`BehaviorAIEngine`)
- **Phát hiện Người ngất xỉu / Té ngã đột ngột (`fall_detected`)**: Phân tích tỷ lệ khung người nằm ngang, tốc độ tụt độ cao đầu và xác thực trạng thái bất động theo thời gian (`FALL_CONFIRM_SECONDS`), tự bật còi khẩn cấp & giọng đọc hỗ trợ y tế.
- **Phát hiện Thú nuôi / Động vật (`pet_detected`)**: Tách riêng cảnh báo Chó, Mèo, Chim (COCO classes 14, 15, 16) bằng nhãn màu riêng tránh nhầm với người lạ.
- **Giám sát Kỷ luật Công vụ / Cán bộ làm việc riêng**:
  - **Dùng điện thoại trong giờ làm (`phone_usage`)**: Phát hiện điện thoại giao cắt vùng người vượt ngưỡng giây.
  - **Nghi ngủ gục / bất động trên bàn (`sleeping_desk`)**: Giám sát bất động kéo dài tại vị trí làm việc.
  - **Rời vị trí trực (`desk_absence`)**: Cảnh báo khi bàn trực vắng cán bộ liên tục vượt thời gian quy định.

## [3.0.0] - 2026-12-27
### ICTC Surveillance Enterprise Suite (v3.0.0)
- **Tự động dò tìm Camera IP mạng LAN (`ONVIF WS-Discovery + RTSP 554 Scanner`)**: Phát hiện camera Hikvision/Dahua/Imou/Ezviz/Tapo trong mạng nội bộ và điền sẵn mẫu RTSP chỉ với 1 click.
- **Chấm công & Điểm danh Tự động ICTC (`Attendance Module`)**: Tự ghi giờ vào đầu tiên, giờ ra gần nhất, phân loại *Đúng giờ / Đi muộn*, thống kê theo ngày và xuất bảng chấm công tháng Excel (CSV UTF-8 BOM).
- **Gói AI Tăng tốc 1-Click (`YuNet + SFace Deep Learning ONNX >99%`)**: Tải trực tiếp 2 mô hình OpenCV Zoo chính hãng vào `Documents\ICTC_Camera_Data\models` và kích hoạt nóng ngay trên bản cài `.exe` không cần cài Python/C++.
- **go2rtc WebRTC Streaming Hub & Loa Cảnh cáo Giọng nói AI**: Tải & khởi chạy `go2rtc` 1-Click cho lưới đa camera siêu mượt, kèm nút **Loa cảnh cáo** phát thông điệp giọng Nam Minh tùy chỉnh tức thì.
- **Khóa màn hình mã PIN & Phân quyền Trực ban (`RBAC`)**: Hỗ trợ mã PIN riêng cho `Admin` (toàn quyền) và `Bảo vệ / Trực ban` (chỉ giám sát, xác nhận sự kiện, bật còi — chặn xóa dữ liệu/cấu hình).

## [2.3.0] - 2026-12-27
### Hiệu năng Camera tối đa & Lưu dữ liệu trực tiếp tại thư mục máy
- **Kiến trúc Đa luồng Tách biệt (Decoupled Capture + Async AI Thread)**: Luồng thu hình camera chạy hết công suất gốc (Full HD 1080p / MJPG / 30–60 FPS, `CAP_PROP_BUFFERSIZE=1`) không bao giờ bị giật/khựng khi AI đang nhận diện.
- **Tối ưu RTSP Độ trễ siêu thấp (`TCP + nobuffer + low_delay`)**, chất lượng nén MJPEG HD (`92%`), ảnh chụp bằng chứng `95%`, Clip sự kiện HD `960x540 @ 12 FPS`, và công tắc **Tăng cường hình ảnh thiếu sáng ban đêm (CLAHE)**.
- **Lưu toàn bộ dữ liệu tại thư mục máy người dùng**: Bản cài đặt mặc định lưu tại `Documents\ICTC_Camera_Data` (tách biệt khỏi thư mục cài phần mềm, cho phép đổi sang ổ `D:\...` trong Cấu hình), hiển thị dung lượng thực tế và có nút **1-Click Mở thư mục dữ liệu** trong Windows Explorer.

## [2.2.1] - 2026-12-27
### Sửa lỗi quan trọng (Hotfix Desktop Windows)
- **Khắc phục lỗi `127.0.0.1 refused to connect` trên bản cài đặt `.exe` (`--noconsole`)**: Chuyển hướng `sys.stdout`/`sys.stderr` sang `data/app.log` và cấu hình `uvicorn.Config(..., log_config=None)` để máy chủ điều khiển nội bộ khởi chạy ổn định 100% trong cửa sổ Desktop `pywebview`.
- Tự động tìm cổng trống dự phòng nếu cổng `8090` đang bận và thêm lối tắt **Mở trên trình duyệt Web** dưới System Tray.

## [2.2.0] - 2026-12-27
### Bản Thương mại / Chuyên nghiệp (PRO Edition)
- **Đóng gói 01 File Cài đặt Duy nhất (`ICTC_Camera_AnNinh_Setup_v2.2.0.exe`)**: Trình cài đặt Inno Setup 6 chuẩn Windows (Shortcut Desktop, Start Menu, Khởi động cùng Windows, Uninstaller sạch, hỗ trợ nâng cấp im lặng `/VERYSILENT`).
- **Tự động Cập nhật 1-Click trong ứng dụng (In-App Auto-Updater)**: Tải trực tiếp file `Setup.exe` mới nhất từ GitHub Releases có thanh tiến trình `%`, kiểm tra toàn vẹn `SHA-256`, tự động cài đè và khởi động lại ứng dụng.
- **Hệ thống Key Bản quyền gắn phần cứng (`HWID`)**: Hỗ trợ dùng thử 14 ngày (`TRIAL`), kích hoạt offline chữ ký mật mã `HMAC-SHA256` (`PRO` / `ENTERPRISE`), kèm công cụ cấp Key nội bộ `tools/ictc_keygen.py`.
- **Ghi hình Clip Sự kiện 10s (Pre/Post-Roll MP4)**: Bộ đệm vòng RAM ghi 5 giây trước + 4–5 giây sau sự kiện, phát lại trực tiếp ngay trong Evidence Lightbox.
- **Sơ đồ Mặt bằng Trực quan (Interactive E-Map)**: Tải ảnh mặt bằng ICTC, ghim vị trí các camera, nhấp nháy đỏ khi có báo động, click mở thẳng khung xem trực tiếp.
- **Giám sát Sức khỏe Camera & Chống phá hoại (`camera_tamper`)**: Cảnh báo khẩn khi camera bị che ống kính hoặc đứt kết nối kéo dài.
- **Sao lưu / Khôi phục 1-Click (`.ictcbackup`), Khởi động cùng Windows & Nhật ký Kiểm toán (Audit Log)**.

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
