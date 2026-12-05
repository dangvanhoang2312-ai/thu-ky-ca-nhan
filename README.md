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

## 3. Hướng dẫn kết nối luồng xử lý ảnh/văn bản với mô hình Gemini trong Antigravity

Mặc định ứng dụng sử dụng `LocalAutoInferenceAnalyzer` (hoạt động 100% offline bằng RapidOCR/WinRT OCR + BeautifulSoup + NLP quy tắc). Khi bạn muốn nâng cấp khả năng suy luận bằng **Gemini trong Antigravity** (hoặc Gemini API cá nhân do bạn chủ động cấu hình):

1. Mở `modules/capture/analyzer.py`, tạo lớp kế thừa `BaseCaptureAnalyzer`:
   ```python
   class GeminiAntigravityAdapter(BaseCaptureAnalyzer):
       def analyze(self, raw_text, user_prompt, goals_ctx, existing_items, table_rows=None):
           # Gửi raw_text + user_prompt + goals_ctx["goals"] tới Gemini
           # (hoặc truyền đường dẫn file ảnh chụp từ data/captures/ cho model đa phương thức)
           # Trả về dict chuẩn: {"category": "schedule|exercise|note|unclear", ...}
           ...
   ```
2. Trong `modules/capture/__init__.py` (hàm `on_register`), gọi:
   ```python
   self.service.set_analyzer(GeminiAntigravityAdapter())
   ```
3. Với **Antigravity IDE / Agent**: bạn có thể trỏ workspace vào thư mục dự án này; Antigravity có thể đọc trực tiếp ảnh chụp mới nhất trong `data/captures/` hoặc gọi API cục bộ `http://127.0.0.1:8765/api/capture/recent` và ghi ngược kết quả phân tích thông qua `POST /api/capture/{id}/confirm` hoặc `POST /api/scheduler/items` mà không cần mở cổng mạng ra ngoài.
