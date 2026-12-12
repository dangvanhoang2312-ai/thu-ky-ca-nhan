# Hướng dẫn gửi Thư ký cá nhân cho bạn bè

## 1. Gửi bạn dùng Windows (chạy thẳng, không cần cài Python)
- Lấy đúng 1 file: `release/ThuKyCaNhan_Windows.zip` (sạch 100% dữ liệu cá nhân).
- Bạn bè giải nén vào 1 thư mục rồi nhấp đúp **`ThuKyCaNhan.exe`** (hoặc `Chay_Thu_Ky.bat` nếu dùng bản portable).
- Lần mở đầu tiên, app tự tạo DB trống và hiện màn hình nhập Tên, Xưng hô & Gemini API Key riêng.

## 2. Gửi bạn dùng iPhone / iPad (GitHub Pages PWA miễn phí)
Chạy đúng 3 lệnh Git sau để đẩy bản `mobile/` lên GitHub Pages (`https://<username>.github.io/<repo>/`):
```bash
git add .
git commit -m "release: publish mobile PWA and Android APK workflow"
git push origin master
```
*(Bật **Settings → Pages → Source: GitHub Actions** 1 lần trên repo GitHub.)*
Bạn bè mở link trên **Safari** → bấm **Chia sẻ (Share)** → **Thêm vào Màn hình chính**.

## 3. Tải file `.apk` cho bạn dùng Android
- Sau khi `git push`, vào tab **Actions** trên GitHub → chọn workflow **Build Android APK (Thư ký cá nhân)**.
- Kéo xuống mục **Artifacts** → tải **`ThuKyCaNhan_Android`** (chứa `ThuKyCaNhan_Android.apk`) gửi bạn cài trực tiếp.
