# Project Rules — Thư ký của Hoàng (Local-Only Personal Assistant)

## 1. An toàn cục bộ & Quyền riêng tư
- **100% Local-Only:** Server FastAPI chỉ được phép bind `127.0.0.1` (`ALLOWED_HOST`), tuyệt đối không mở `0.0.0.0` hay cổng mạng bên ngoài.
- **Không lưu file âm thanh/ảnh gốc xuống ổ cứng:**
  - Âm thanh micro chỉ xử lý thuần trên **RAM** (`/api/voice/transcribe-ram`), giải phóng bộ nhớ ngay sau khi chuyển văn bản; chỉ lưu văn bản đã bóc tách.
  - Ảnh dán (`Ctrl+V`) xử lý trên RAM / xóa file tạm ngay lập tức sau khi trích xuất nội dung; tuyệt đối không giữ file ảnh gốc lâu dài trên đĩa.

## 2. Bảo vệ dữ liệu & Luật cứng không tự động xóa
- **LUẬT CỨNG KHÔNG TỰ ĐỘNG XÓA DỮ LIỆU:** Giữ nguyên **100%** dữ liệu người dùng và mọi bản ghi SQLite (`schedule_items`, `goals`, `fixed_routines`, `daily_routine_overrides`, `free_time_activities`, `notes`, `captures`, `qa_categories`, `qa_items`, `daily_knowledge_reviews`, `daily_summaries`, `activity_logs`, `time_checkins`, `daily_morning_logs`).
- **Tuyệt đối không tự ý xóa bất kỳ thứ gì:** Không chạy cron/startup auto-delete, auto-purge, hay xóa file/bản ghi nào nếu người dùng không trực tiếp bấm xóa hoặc yêu cầu thủ công.
- **Tuyệt đối không làm hỏng hay thay thế:**
  - Cơ sở dữ liệu SQLite cục bộ: `data/assistant.db`
  - File cấu hình khóa API: `data/gemini_secret.json`
- Khi chạy kiểm thử hoặc probe server thực tế, luôn dùng DB tạm qua biến môi trường `LPA_DB_PATH` (ví dụ trong `%TEMP%`) để không chạm vào dữ liệu thật của người dùng.

## 3. Quy chuẩn Giao diện (UI/UX)
- **Ngôn ngữ & Bố cục:** Giao diện tiếng Việt tối giản, bố cục **1 cột duy nhất** chia **3 tab chính**:
  1. `Lịch trình` (mặc định)
  2. `Hiệu suất & Thời gian`
  3. `Phản hồi AI`
- **Thanh cuộn & Không gian thoáng:** Ẩn toàn bộ thanh cuộn màu trắng thô (`scrollbar-width: none` / `::-webkit-scrollbar` 0px) trên mọi cột và danh sách, vẫn giữ khả năng cuộn bằng con lăn chuột. Không nhồi nhét widget phụ vào khoảng trống tự nhiên.
- **Định dạng ngày giờ & Năm:** Ẩn số năm thừa trên giao diện ngày/tuần/tháng và cột `Phản hồi AI` (`DD/MM • HH:MM`); chỉ hiển thị thông tin năm gọn gàng trong bộ chọn `Hôm nay / Tuần này / Tháng này / Năm này`.
- **Tự động phân loại 4 mức gấp theo ngày còn lại & 2 nhóm riêng:** Dùng tự động 4 mức (`Cứ từ từ` > 15 ngày, `Chuẩn bị dần đi` 8–15 ngày, `Sắp tới rồi, sắp tới rồi` 4–7 ngày, `Em nhắc anh` ≤ 3 ngày) và 2 nhóm tự chọn (`Deadline`, `Hàng ngày`); không dùng `P1..P5`, không chèn chữ giải thích màu trong ngoặc (`(Tím)`, `(Đỏ)`).
- **Hoàn tác toàn diện (`Ctrl + Z`):** Mọi thao tác người dùng (`+30p`, `+60p`, `+90p`, lưu giờ ngủ, tick hoàn thành, chỉnh trên trục `00:00 – 24:00`, thêm/sửa/dời/xóa việc, mục tiêu) phải đẩy vào Undo stack để nhấn `Ctrl + Z` là khôi phục ngay.

## 4. Quy trình Kỹ thuật Bắt buộc
- **Luôn đọc `ARCHITECTURE.md` trước khi sửa code** để nắm đúng cấu trúc module, endpoint và schema.
- **Cập nhật lại `ARCHITECTURE.md` ngay sau khi hoàn tất nâng cấp**, kèm bổ sung test case và chạy pass `pytest` trước khi bàn giao.

## 5. Tối ưu Token & Quota
1. **Đọc đúng chỗ:** Chỉ đọc các file/hàm liên quan trực tiếp đến yêu cầu (dùng search/grep trước, không đọc tràn lan cả repo).
2. **Test mục tiêu:** Chỉ chạy đúng file `pytest` liên quan (`pytest <file> -q`) trong lúc sửa; chỉ chạy full `pytest -q` **đúng 1 lần cuối cùng** trước khi commit (luôn trên CSDL tạm `%TEMP%`).
3. **Hạn chế mở trình duyệt/chụp ảnh:** Không tự ý mở headless browser hay chụp screenshot trừ khi prompt yêu cầu rõ kiểm tra giao diện/kéo-thả. Báo cáo kết quả ngắn gọn dưới 6 dòng.
