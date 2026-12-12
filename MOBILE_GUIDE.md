# Hướng dẫn cài Thư ký của Hoàng lên iPhone & Android (3 bước)

## Bước 1: Mở hoặc tải bản Mobile
- **iPhone & Android (PWA — dùng chung 1 link):** Đẩy thư mục `mobile/` lên GitHub Pages / Cloudflare Pages (hoặc chạy `python -m http.server 8080 -d mobile` trong mạng Wi-Fi nội bộ).
- **Android (file `.apk` riêng):** Đẩy repo lên GitHub → vào tab **Actions** → chọn **Build Android APK** → tải **`ThuKyCuaHoang-Android-APK`** về máy và bấm cài đặt.

## Bước 2: Ghim lên Màn hình chính (Chạy full-screen & Offline 100%)
- **Trên iPhone (Safari):** Mở link PWA bằng **Safari** → bấm nút **Chia sẻ (Share)** ở thanh dưới → chọn **Thêm vào MH chính (Add to Home Screen)** → **Thêm**.
- **Trên Android (Chrome):** Mở link PWA bằng **Chrome** → bấm menu **⋮** → chọn **Cài đặt ứng dụng (Add to Home screen)** (hoặc mở trực tiếp app từ file `.apk`).

## Bước 3: Nhập Gemini Key & Đồng bộ JSON 2 chiều với Laptop
1. Mở app trên điện thoại → bấm **⚙️ (Cài đặt)** → dán **Gemini API Key** (chỉ lưu cục bộ trong `IndexedDB` của điện thoại).
2. **Laptop → Điện thoại:** Trên Laptop vào **Cài đặt → Xuất bản sao lưu JSON**, gửi file sang điện thoại rồi bấm **⇄ JSON → ⬆ Nhập JSON**.
3. **Điện thoại → Laptop:** Trên điện thoại bấm **⇄ JSON → ⬇ Xuất JSON**, mở bản Laptop chọn **Khôi phục từ tệp JSON** (tự gộp thông minh, giữ nguyên 100% dữ liệu cũ).
