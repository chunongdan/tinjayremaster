---
title: Tín Jay Remaster
emoji: 🎧
colorFrom: cyan
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# Tín Jay Remaster — Võ Chánh Tín / Tín Jay Official MV AI

Ứng dụng web làm sạch và **Mastering tự động nhạc Suno AI** (chạy hoàn toàn bằng CPU trên Cloud, không tốn API trả phí), hỗ trợ **6 Preset 1-Chạm**, **AUTO 1-Chạm Thông Minh**, **Match Reference (`matchering`)**, **nghe thử A/B Loudness-Matched**, biểu đồ phổ tần EQ/Spectrum và xuất **WAV 24-bit 48kHz (CapCut PC)** + **MP3 320kbps**.

- **Giới hạn tải lên**: Tối đa `60 MB / file` (bảo vệ RAM/CPU server Cloud).
- **Quản lý bộ nhớ tạm**: Tự động xóa file upload gốc ngay sau khi xử lý và tự dọn toàn bộ file tạm sau **15 phút**.

---

## Cách 1: Triển khai lên Hugging Face Spaces (Miễn phí, khuyên dùng)

1. Đăng nhập tài khoản tại [huggingface.co](https://huggingface.co) và bấm **New Space**.
2. Điền thông tin:
   - **Space name**: `tin-jay-remaster`
   - **Select the Space SDK**: chọn **Docker** (Template: **Blank**)
   - **Hardware**: `CPU basic · 2 vCPU · 16 GB RAM` (miễn phí, chạy mượt `pedalboard` và `matchering`).
   - Chọn **Public** hoặc **Private** rồi bấm **Create Space**.
3. Tải toàn bộ thư mục `D:\TinJay-Remaster-Cloud` lên Space:
   - **Cách dễ nhất trên web**: Vào tab **Files** → **Add file** → **Upload files**, kéo thả toàn bộ file và thư mục (`app.py`, `Dockerfile`, `requirements.txt`, `README.md`, `backend/`, `frontend/`) rồi bấm **Commit changes to main**.
   - **Hoặc dùng Git**:
     ```bash
     git clone https://huggingface.co/spaces/<ten-user>/tin-jay-remaster
     # Copy toàn bộ nội dung trong D:\TinJay-Remaster-Cloud vào thư mục vừa clone
     git add .
     git commit -m "Deploy Tin Jay Remaster Cloud"
     git push
     ```
4. Hugging Face Spaces sẽ tự động build `Dockerfile` (cài sẵn `ffmpeg` + thư viện Python) và mở ứng dụng tại cổng `7860` sau vài phút.

---

## Cách 2: Triển khai lên Render.com (Docker Web Service)

1. Đẩy thư mục `D:\TinJay-Remaster-Cloud` lên một repository GitHub (Public hoặc Private).
2. Đăng nhập [render.com](https://render.com) → **New +** → **Web Service** → kết nối repository GitHub vừa tạo.
3. Cấu hình dịch vụ:
   - **Language / Runtime**: chọn **Docker** (Render tự đọc `Dockerfile`).
   - **Instance Type**: chọn gói phù hợp (lưu ý gói Free 512MB RAM có thể thiếu RAM khi chạy `matchering` với file dài; khuyên dùng gói 2GB RAM trở lên hoặc Hugging Face Spaces 16GB RAM miễn phí).
   - **Environment Variables** (tùy chọn): `PORT` được Render tự cấp, `Dockerfile` tự nhận `${PORT:-7860}`.
4. Bấm **Create Web Service** và chờ build hoàn tất.

---

## Cấu hình bộ đếm uy tín (Social Proof — lưu vĩnh viễn trên Render)

Ứng dụng hiển thị 2 nhãn nhỏ ở góc trên bên phải header:
- `👁 Lượt ghé thăm: [số]` (chỉ cộng `+1` mỗi phiên trình duyệt bằng `sessionStorage` để F5 không cộng ảo)
- `🎵 Đã xử lý: [số] bài` (chỉ cộng `+1` khi `POST /api/remaster` xử lý thành công)

Vì Render gói Free xóa ổ đĩa khi restart/sleep, bộ đếm **không lưu file local** mà gọi **Upstash Redis REST API** (miễn phí, lưu vĩnh viễn) với cơ chế **fail-safe** (lỗi mạng/chưa cấu hình sẽ giữ dấu `—`, không ảnh hưởng chức năng Remaster).

### Biến môi trường trên Render (Settings → Environment)
1. Tạo database miễn phí tại [console.upstash.com](https://console.upstash.com) (Redis → REST API).
2. Thêm các biến môi trường sau vào Web Service trên Render:
   - `UPSTASH_REDIS_REST_URL`: URL REST của Upstash (dạng `https://xxx.upstash.io`)
   - `UPSTASH_REDIS_REST_TOKEN`: Token REST của Upstash
   - `STATS_INITIAL_TRACKS`: Số bài khởi tạo cộng thêm (mặc định `3`)
   - `STATS_INITIAL_VISITS`: Số lượt ghé thăm khởi tạo cộng thêm (mặc định `0`)
   - `STATS_KEY_PREFIX`: *(tùy chọn)* tiền tố key Redis (mặc định `tinjay_remaster_cloud`)
   - `COUNTERAPI_NAMESPACE`: *(tùy chọn dự phòng nếu không dùng Upstash mà dùng CounterAPI)*

---

## Cách 3: Chạy thử bằng Docker trên máy cá nhân

```bash
docker build -t tin-jay-remaster-cloud .
docker run --rm -p 7860:7860 tin-jay-remaster-cloud
```

Sau đó truy cập `http://127.0.0.1:7860`.
