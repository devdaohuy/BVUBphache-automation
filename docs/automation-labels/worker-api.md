# Worker: báo "đã in nhãn từ app auto" (yêu cầu cho worker bản thử, 18/12/2026)

Flow anh Huy chốt (18/12 16:20): app in nhãn bằng mẫu nhãn của chính app. Trước khi in, app tra web (POST
/integrations/automation/orders/lookup, đã có). Đơn có `soLanInNhan > 0` thì không in. Đơn chưa in thì in, rồi báo
worker để web ghi đơn đã in nhãn, nguồn "app auto".

Phía worker chỉ cần sửa nhỏ. Chỉ làm và deploy **staging**, không deploy production. Không đụng migration 0092 và
ehospital-agent.ps1 chưa commit. Không dùng dữ liệu bệnh nhân thật trong test. Báo anh Huy trước khi deploy staging
(máy Q9BH1 đang nối staging).

## 1. POST /integrations/automation/printed: ghi lần in lên web
Hiện đường này chỉ xếp tin Telegram. Thêm: với mỗi mục, ghi lần in vào đơn giống một lần in nhãn trên web.

Gửi (thêm trường, cũ vẫn chạy):
```json
{"source": "automation_app", "agent": "Q9BH1",
 "items": [{"maDon": "1234567890", "printedAt": "2026-12-18T16:30:05+07:00", "labelCount": 1,
            "ttPhaChe": "96", "dichVu": true}]}
```
- `source = "automation_app"` thì worker ghi: `SoLanInNhan + 1`, `ThoiGianIn = printedAt`, một dòng
  `DonPhaChePrintLog` với `PrintSource = "automation_app"` (userId null, ghi agent), và `TTphache`/`dichvu` nếu đơn
  đang trống (không ghi đè số DS đã nhập trên web). Trạng thái đơn đổi như khi in nhãn trên web, nếu web đang làm vậy
  (Đợi → Chuẩn bị); nếu việc này phức tạp hoặc kéo theo HSD/timeline thì chỉ ghi lần in, báo lại anh.
- Gửi lại cùng `maDon` + `printedAt` không ghi thêm lần nữa (khóa idempotent).
- Trả thêm `recorded` (số đơn vừa ghi), `alreadyRecorded`, `missing`.
- Không có `source`: giữ như cũ (chỉ báo tin).

## 2. POST /integrations/automation/orders/lookup: thêm trường
Mỗi đơn trong `found` thêm `ttPhaChe`, `dichVu` và `printSource` của lần in gần nhất (ví dụ "automation_app",
"quick_label"), để app hiện "đã in trên web" hay "đã in từ app". Không thêm tên bệnh nhân.

## 3. POST /integrations/automation/alerts: thêm loại `label_blocked`
App gửi khi chặn một đơn có 2 thuốc cùng hoạt chất khác biệt dược:
```json
{"kind": "label_blocked", "title": "Chặn in nhãn: trùng hoạt chất",
 "detail": "Đơn 1234567890, khoa X: Docetaxel (Docetaxel EBEWE 80mg/8ml, Docetaxel Accord 20mg/1ml)",
 "maDon": "1234567890"}
```
Báo Telegram **ngay**, không gom, mỗi mã đơn một lần (không áp giới hạn 1 tin/5 phút theo loại cho loại này, chỉ
chống gửi lặp cùng mã đơn). Không có tên bệnh nhân. Thêm công tắc riêng trong notify-settings nếu dễ.
Thêm loại `label_print_failed` (máy in lỗi) theo cùng cách, giới hạn 1 tin/5 phút.

## Test và báo lại
printed: có/không source, gửi lại không ghi đôi, đơn không có, đơn đã có TTphache (không ghi đè); lookup trả trường
mới; alerts label_blocked một lần mỗi mã đơn. Deploy staging rồi báo commit, migration (nếu có), ví dụ gửi/nhận.
