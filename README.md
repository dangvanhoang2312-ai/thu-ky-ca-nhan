# Trợ Lý Cá Nhân & Tối Ưu Lịch Trình Cục Bộ (Local-Only)

Ứng dụng trợ lý cá nhân chạy **100% cục bộ trên Windows**, chỉ lắng nghe tại `127.0.0.1`, lưu trữ toàn bộ dữ liệu bằng **SQLite**, hỗ trợ khóa **PIN cục bộ**, **Giọng nói tiếng Việt (Voice-to-Plan)**, **Chụp vùng màn hình (`Ctrl + Shift + S`)**, **Kéo-thả HTML/ảnh Portal**, **System Tray** và **Windows Toast Notification**.

---

## 1. Cách khởi động nhanh

- **Cách đơn giản nhất:** Nhấp đúp [TroLyLichTrinh.lnk](TroLyLichTrinh.lnk) (có icon riêng) hoặc [start_assistant.bat](start_assistant.bat) — ứng dụng sẽ mở ngay dưới dạng **cửa sổ phần mềm Windows độc lập (`1050x700`)** bằng `pythonw.exe` (không hiện cửa sổ dòng lệnh đen). Khi bấm nút đóng `[X]`, app thu gọn chạy ngầm dưới **System Tray**.

Hoặc chạy qua PowerShell tại thư mục dự án:

```powershell
# Mở cửa sổ desktop độc lập
.\.venv\Scripts\python.exe main.py
```

Tùy chọn dòng lệnh:
- `python main.py --port 8765` : Chỉ định cổng trên `127.0.0.1`
- `python main.py --browser` : Mở qua trình duyệt thay vì cửa sổ desktop `pywebview`
- `python main.py --headless` : Chạy API + Web UI nền (tắt cửa sổ, Tray và phím tắt desktop)

Chạy kiểm thử tự động:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 2. Quy tắc bảo mật cục bộ
- Server chỉ chấp nhận `host="127.0.0.1"` (cấm `0.0.0.0` ngay tại `core/config.py` và `core/server.py`).
- Middleware chặn mọi kết nối không phải loopback (`127.0.0.1` / `::1`).
- Có thể bật/tắt khóa PIN ngay ở góc trên phải (**🔐 Bảo mật PIN**).

---

## 3. Dùng Gemini API đọc ảnh & Hỏi nhanh thông minh

1. Bấm nút **Cài đặt** ở góc trên bên phải.
2. Dán **Gemini API Key** của bạn vào mục **Gemini API**, chọn model (`gemini-3.5-flash-lite` mặc định) rồi bấm **Lưu Key** (hoặc **Kiểm tra**).
3. Key được lưu cục bộ tại `data/gemini_secret.json` — đường dẫn này đã được thêm vào `.gitignore` nên không bao giờ bị commit lên Git.
4. Khi bật Gemini:
   - Nhấn `Ctrl + V` dán ảnh vào thanh nhập liệu rồi bấm **Chèn ảnh (Lưu thông tin)** để Gemini Vision phân tích và lưu vào Kho ghi chú (tự fallback về `local_ocr` nếu offline).
   - Hoặc bấm **Hỏi nhanh** để tra cứu trực tiếp qua **Google Search Grounding** (hỗ trợ cả văn bản lẫn ảnh vừa dán) và tự động gom nhóm theo bản chất lĩnh vực.
5. Trong hộp thoại **Mục tiêu**, có thể nhập tay hoặc bấm nút **Mic** để nói mục tiêu & khung giờ cố định bằng tiếng Việt.
6. Cuối ngày, bấm **Tổng kết ngày** trên khung lịch trình để tổng hợp toàn bộ việc đã làm, việc còn dang dở, câu hỏi và ghi chú trong ngày.
