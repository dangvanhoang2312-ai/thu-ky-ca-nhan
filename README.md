# Trợ Lý Cá Nhân & Tối Ưu Lịch Trình Cục Bộ (Local-Only)

Ứng dụng trợ lý cá nhân chạy **100% cục bộ trên Windows**, chỉ lắng nghe tại `127.0.0.1`, lưu trữ toàn bộ dữ liệu bằng **SQLite**, hỗ trợ khóa **PIN cục bộ**, **Giọng nói tiếng Việt (Voice-to-Plan)**, **Chụp vùng màn hình (`Ctrl + Shift + S`)**, **Kéo-thả HTML/ảnh Portal**, **System Tray** và **Windows Toast Notification**.

---

## 1. Cách khởi động nhanh

Mở PowerShell tại thư mục dự án:

```powershell
# 1. Kích hoạt môi trường ảo
.\.venv\Scripts\Activate.ps1

# 2. Chạy ứng dụng (tự mở trình duyệt tại http://127.0.0.1:8765, bật Tray + Ctrl+Shift+S)
python main.py
```

Tùy chọn dòng lệnh:
- `python main.py --port 8765` : Chỉ định cổng trên `127.0.0.1`
- `python main.py --no-browser` : Chạy ngầm không tự mở tab trình duyệt
- `python main.py --headless` : Chạy API + Web UI thuần (tắt Tray và phím tắt desktop)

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

## 3. Dùng Gemini API đọc ảnh ngay trên giao diện

1. Mở tab **🖼️ Smart Capture & Portal**.
2. Dán **Gemini API Key** của bạn vào ô **✨ Kết nối Gemini API**, chọn model (`gemini-2.5-flash` mặc định) rồi bấm **💾 Lưu Key cục bộ** (hoặc **🧪 Kiểm tra**).
3. Key được lưu cục bộ tại `data/gemini_secret.json` — đường dẫn này đã được thêm vào `.gitignore` nên không bao giờ bị commit lên Git.
4. Khi bật Gemini, ảnh chụp từ `Ctrl + Shift + S` hoặc kéo-thả sẽ được gửi kèm `Mục tiêu hiện tại` tới Gemini Vision để đọc bảng biểu/chữ viết tay và phân loại 4 ngữ cảnh; nếu mất mạng hoặc hết quota, hệ thống tự động quay về OCR cục bộ (`local_ocr`).
