# Worker: giữ đơn trước khi in nhãn (yêu cầu cho worker bản thử, 23/12/2026)

> Cập nhật 23/12 10:00: worker bản thử đang làm theo hợp đồng dưới đây (nhánh feature/label-print-hold, migration 0096,
> biến LABEL_HOLD_ENABLED chỉ bật ở staging). App 0.9 gọi đúng hợp đồng này:
> - `POST /integrations/automation/label-holds` `{maDon, agent, holdId}`: holdId do app tạo (16-64 ký tự
>   `A-Za-z0-9_-`), agent chỉ gồm `A-Za-z0-9_.-`. Được giữ: HTTP 200 `{ok: true, allowed: true, holdId, expiresAt,
>   remainingSeconds}`. Không: 409/404/503/400 `{allowed: false, reason}` với reason `printed`, `not_printable`, `held`,
>   `unknown_result`, `not_held`, `not_found`, `disabled`, `invalid`, `error`.
> - `POST /integrations/automation/label-holds/release` `{maDon, agent, holdId}`: nhả khi chắc chắn chưa in.
> - `/printed` với cùng agent: worker tự nhả lần giữ trong cùng batch ghi lần in.
> - App chỉ in khi HTTP 200, `allowed === true` và `holdId` trùng holdId app gửi. Mọi trường hợp khác: không in.
> Các mục 1-3 bên dưới là đề xuất ban đầu (đường /orders/claim), giữ lại để đối chiếu.

Lý do (anh Huy 23/12): **không bao giờ in dư nhãn**, in dư thì pha hai lần, mất thuốc. App 0.9 đã tra web ngay trước
khi in, nhưng giữa lúc tra và lúc in vẫn có vài giây hở: nếu DS bấm in trên web đúng lúc đó thì ra hai nhãn. Cần một
bước "giữ đơn" nguyên tử trên worker, cả app lẫn nút in trên web đều tôn trọng.

Chỉ làm và deploy **staging**. Không đụng production, không đụng migration 0092 và ehospital-agent.ps1 chưa commit.
Migration trên D1 staging và deploy staging: hỏi anh Huy trước. Test không dùng dữ liệu bệnh nhân thật.

## 1. POST /integrations/automation/orders/claim
Gửi: `{"maDon": "1234567890", "agent": "Q9BH1-DUOCHC15", "ttlSeconds": 120}` (ttl tối đa 120).

Worker làm **một câu UPDATE nguyên tử** (D1), chỉ thành công khi cùng lúc:
- đơn có trên web, `TrangThai = 'Đợi'`, `COALESCE(SoLanInNhan, 0) = 0`, `ThoiGianIn` trống;
- chưa ai giữ, hoặc lần giữ đã hết hạn, hoặc chính agent này đang giữ.

Thành công: ghi `PrintClaimBy`, `PrintClaimUntil` (now + ttl), `PrintClaimToken` (chuỗi ngẫu nhiên), trả
`{"claimed": true, "claimToken": "...", "until": "2026-12-23T09:40:00+07:00"}`.

Không thành công: `{"claimed": false, "reason": "printed" | "not_waiting" | "held" | "missing"}`
(`printed` = đã in, `not_waiting` = trạng thái khác Đợi, `held` = đang có người khác giữ, `missing` = không có đơn).

## 2. POST /integrations/automation/orders/release
Gửi: `{"maDon": "...", "claimToken": "..."}`. Bỏ giữ nếu token khớp. App gọi khi chắc chắn chưa in gì (lỗi máy in
trước khi gửi lệnh in). Lỗi giữa chừng thì app KHÔNG release: để hết hạn, DS kiểm tra.

## 3. POST /integrations/automation/printed: nhận claimToken
Mỗi mục thêm `claimToken`. Ghi lần in như hiện nay (8bc92dd) và xóa giữ. Token không khớp hay đã hết hạn vẫn ghi lần
in (nhãn đã ra thật), kèm cờ cảnh báo trong kết quả.

## 4. Nút in nhãn trên web (in nhanh, in từ Chrome, in lại)
Trước khi in: nếu đơn đang được agent khác giữ và chưa hết hạn, không in, báo "Máy treo đang in nhãn đơn này, chờ
2 phút hoặc xem máy in". Nên dùng cùng câu UPDATE giữ đơn (agent = tên người dùng web) để hai bên loại trừ nhau.

## 5. Phía app (bản 0.9, đã làm)
Sau khi tra web thấy đơn "Đợi" và chưa in, app gọi `claim`. Chỉ in khi trả lời rõ ràng `claimed: true` kèm
`claimToken`. Lỗi, hết thời gian, 404 (worker chưa có đường này), trả lời thiếu hay lạ: **không in**.
`[label_printer] require_claim = false` chỉ để chạy thử khi worker chưa có bước giữ đơn; mặc định là true.

> Cập nhật 23/12 10:15: worker staging ecbabcb làm đường `GET /integrations/automation/drug-catalog`, trả mỗi thuốc
> một dòng `{id, maThuoc: [...], tenThuongMai, loai, hamLuongMg (đã ra mg, chỉ Active), nongDoMgMl (chỉ Active)}`.
> App 0.9 đọc đúng dạng này. Mục 6 dưới là đề xuất ban đầu.

## 6. GET /integrations/automation/catalog: danh mục pha thuốc cho app tính ml (anh chốt 23/12)
Công thức anh Huy: ml rút = hàm lượng (mg) / nồng độ (mg/ml). App lấy danh mục qua worker để đồng bộ trực tiếp với web.
Trả về (chỉ đọc, không có dữ liệu bệnh nhân), nối giống web: `DMThuoc.MaThuoc -> DMThuoc.DmphathuocId -> dmphathuoc`:
```json
{"generatedAt": "2026-12-23T09:40:00+07:00",
 "items": [{"maThuoc": "25.00943", "dmPhaThuocId": 9, "tenThuongMai": "Docetaxel EBEWE 80mg/8ml",
            "hamLuongMg": 80, "donViHamLuong": "mg", "nongDo": 10, "dangBaoChe": "Dung dịch"}]}
```
Chỉ các mã dược có DmphathuocId. Giữ nguyên giá trị như bảng (đơn vị "g" app tự đổi ra mg, NongDo trống / null để
nguyên). App tải lại mỗi 10 phút; bản tải quá 24 giờ thì app không dùng (ô ml để trống).

Bản thử: danh mục pha thuốc trên D1 staging đang trống. Chép từ production (production chỉ đọc) sang staging hai phần:
bảng `dmphathuoc` (giữ nguyên id) và cột `DMThuoc.DmphathuocId` theo `MaThuoc`. Ghi vào staging thì hỏi anh Huy trước.
