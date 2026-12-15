# Nhật ký thay đổi

Ghi theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/), phiên bản theo [SemVer](https://semver.org/lang/vi/).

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
