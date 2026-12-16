# Nhật ký thay đổi

Ghi theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/), phiên bản theo [SemVer](https://semver.org/lang/vi/).

## [Chưa phát hành]

### Thêm
- Chức năng 2 "Tự import lên worker": sau mỗi lần xuất, đọc file Yêu cầu pha / Đã pha mới nhất và gửi lên
  worker BVUBphache bằng agent key. Worker tự bỏ dòng đã có. Ghi lịch sử vào `data/import-history.jsonl`
  (chỉ tên file, số dòng, mã đơn mới), file đã gửi chuyển vào `exports/da-gui/<ngày>/`.
- Hai chế độ: `dry_run` (chạy thử, chỉ đọc file và ghi log) và `send` (gửi thật). Đang khóa ở chạy thử cho tới
  khi cách đọc Excel được đối chiếu với trang web, để khóa chống trùng giống hệt lúc DS import tay.
- Cần thêm thư viện `openpyxl`.

## [0.1.1] - 2026-12-16

### Sửa
- Mã phím như `{DOWN}`, `{ENTER}` trong bước `key` / `type` nay viết thẳng được (trước phải viết `{{DOWN}}`;
  cách viết cũ vẫn chạy). `{today}` không ghi định dạng thì ra ngày kiểu 16/12/2026.
- Hộp lưu file "Save file:" của eHospital: tìm được ô File name dạng Pane / ComboBox, có cách dự phòng Alt+N;
  không thấy nút Save thì bấm Enter.
- Khi mở 2 cửa sổ eHospital, app chọn cửa sổ đang hiện và lớn nhất.

### Thêm
- Mỗi phiên bản mới tự có bản phát hành trên trang Releases của GitHub, tải `.zip` không cần đăng nhập.

## [0.1.0] - 2026-12-15

### Thêm
- Khung app Python chạy trên máy Windows treo: cấu hình `config.toml`, log mỗi ngày một file, lưu trạng thái,
  chỉ cho chạy một app cùng lúc.
- Màn hình điều khiển chính: trạng thái từng chức năng, chạy theo lịch / tạm dừng / chạy ngay, bật tắt chức năng,
  nhật ký có lọc lỗi.
- Bộ chạy một hàng việc với lịch chạy theo phút, ngày và khung giờ.
- Chức năng Auto Export Excel Ehos: tự bấm xuất Excel trên FPT.eHospital (màn hình Yêu cầu, Đã pha), lưu file theo
  giờ, kiểm tra file, bỏ file trùng, thử lại và tự phục hồi, dọn file cũ. Các bước bấm khai báo trong cấu hình.
- Công cụ dò control `ehos-inspector.exe`.
- Đóng gói `.exe` bằng PyInstaller qua GitHub Actions.

### Chưa xong
- Chưa có tên các nút eHospital: chờ kết quả công cụ dò trên máy BV.
