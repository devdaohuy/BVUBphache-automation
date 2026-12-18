"""Danh sách đơn pha chế app đã đọc từ file eHospital, lưu lâu dài trong data/don-pha-che.sqlite3.

- excel.py: đọc một file xuất (cách đọc của trang web + toàn bộ cột gốc để xem đầy đủ).
- store.py: kho SQLite (thư viện có sẵn trong Python, không cần cài thêm).
- ingest.py: tìm file mới trong thư mục exports, nạp vào kho, đánh dấu đơn đã gửi lên app web.
- view.py: chữ hiển thị cho trang Danh sách đơn pha chế và Thuốc pha chế.
"""
