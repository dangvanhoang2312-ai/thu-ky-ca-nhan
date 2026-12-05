---
description: Quy trình nâng cấp chuẩn 4 bước cho Thư ký của Hoàng
---

Thực hiện nghiêm ngặt 4 bước dưới đây cho mỗi lần nâng cấp dự án **Thư ký của Hoàng**:

1. **Commit Git bản hiện tại:**
   - Kiểm tra `git status --short`. Nếu đang có lỗi dở dang từ phiên tắt đột ngột trước, khôi phục về commit sạch gần nhất hoặc dọn sạch trạng thái lỗi.
   - Đảm bảo có commit Git baseline sạch trước khi chỉnh sửa bất kỳ file nào.

2. **Sửa code theo yêu cầu:**
   - Đọc `ARCHITECTURE.md` và tuân thủ `.agent/rules/project-rules.md`.
   - Sửa đổi tối giản, đúng module (`core/`, `modules/`, `web/`), giữ nguyên dữ liệu hiện có trong `data/assistant.db` và `data/gemini_secret.json`.

3. **Tự chạy kiểm thử & sửa lỗi:**
   - Bổ sung/cập nhật test case tương ứng trong `tests/test_end_to_end.py`.
   - Chạy toàn bộ bộ kiểm thử `.\.venv\Scripts\python.exe -m pytest -v`.
   - Chạy kiểm thử HTTP server cô lập (`main.py --headless` với `LPA_DB_PATH` tạm trong `%TEMP%`) để xác nhận endpoint và HTML/JS thực tế hoạt động trơn tru, tự sửa mọi lỗi cho đến khi 100% pass.

4. **Cập nhật `ARCHITECTURE.md` & Commit bản mới:**
   - Cập nhật lại các thay đổi kiến trúc, API, UI và workflow mới vào `ARCHITECTURE.md`.
   - Stage toàn bộ thay đổi, commit vào nhánh `master` kèm tag phiên bản mới và báo cáo kết quả đã kiểm chứng.
