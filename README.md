# Thư ký của Hoàng (Local-Only Personal Assistant)

Ứng dụng trợ lý cá nhân chạy **100% cục bộ trên Windows**, chỉ lắng nghe tại `127.0.0.1`, lưu trữ toàn bộ dữ liệu bằng **SQLite**, hỗ trợ khóa **PIN cục bộ**, **Giọng nói tiếng Việt (Voice-to-Plan)**, **Dán ảnh `Ctrl + V` lưu Kho ghi chú**, **Hỏi nhanh Google Search Grounding**, **Tổng kết ngày**, **System Tray** và **Windows Toast Notification**.

---

## 1. Cách khởi động nhanh

- **Cách đơn giản nhất:** Nhấp đúp [Thư ký của Hoàng.lnk](Thư%20ký%20của%20Hoàng.lnk) (hoặc [ThuKyCuaHoang.lnk](ThuKyCuaHoang.lnk) / [launch_silent.vbs](launch_silent.vbs)) — ứng dụng sẽ mở ngay dưới dạng **cửa sổ phần mềm Windows độc lập (`1050x700`)** bằng `pythonw.exe` (không hiện cửa sổ dòng lệnh đen). Khi bấm nút đóng `[X]`, app thu gọn chạy ngầm dưới **System Tray**.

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
   - Nhấn `Ctrl + V` dán ảnh vào ô nhập rồi bấm **Chèn ảnh** để Gemini Vision phân tích và lưu vào Kho ghi chú (tự fallback về `local_ocr` nếu offline).
   - Bấm **Mic** ở thanh nhập chính để nói kế hoạch — hệ thống tự động phân tích và xếp thẳng vào lịch hôm nay chỉ trong 1 bước.
   - Hoặc bấm **Hỏi nhanh** để tra cứu trực tiếp qua **Google Search Grounding** (hỗ trợ cả văn bản lẫn ảnh vừa dán) và tự động gom nhóm theo bản chất lĩnh vực.
5. Trong hộp thoại **Mục tiêu**, có thể nhập tay hoặc bấm nút **Mic** / **Nói mục tiêu** để thêm mục tiêu & khung giờ cố định bằng giọng nói tiếng Việt.
6. Cuối ngày, bấm **Tổng kết ngày** trên khung lịch trình để tổng hợp toàn bộ việc đã làm, việc còn dang dở, câu hỏi và ghi chú trong ngày.
