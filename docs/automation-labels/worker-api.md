# Worker: API in nhãn cho app automation (yêu cầu cho worker bản thử, 18/12/2026)

Repo bvubphache-worker, làm tiếp trên nhánh feature/automation-import-jobs (hoặc nhánh mới từ đó).
Chỉ deploy **staging** (bvubphache-worker-staging + D1 bvubphache-db-staging). Không deploy production.
Không đụng migration 0092 và ehospital-agent.ps1 chưa commit. Migration mới lấy số kế tiếp sau số lớn nhất đang có.
Không dùng dữ liệu bệnh nhân thật trong test.

Tất cả dưới `/integrations/automation`, `Authorization: Bearer <EHOSPITAL_AGENT_KEY>` (401/503 như import-jobs),
`Cache-Control: no-store`. Lỗi trả tiếng Việt. Không ghi tên bệnh nhân vào log.

## Ý anh Huy (đã chốt)
- App trên máy treo tự in thẳng ra máy in USB (không hàng đợi in của worker, không Chrome). In xong báo worker.
- Giữ chỗ từng đơn trên worker: một bên giữ một đơn, tự nhả sau 2 phút. Nút in tay trên web cũng phải tôn trọng chỗ giữ.
- Quy tắc chặn: trong một đơn có 2 thuốc **cùng hoạt chất, khác biệt dược** → không in, đánh dấu "bị chặn", báo Telegram
  ngay. Cùng biệt dược khác hàm lượng (Docetaxel EBEWE 20mg + 80mg) in bình thường.
- STT pha chế (TTphache) và dịch vụ/BHYT (dichvu) do khoa dược nhập, không lấy từ file eHospital.
- In lại từ điện thoại: web ghi yêu cầu, app trên máy treo lấy về và in.
- Telegram không có tên bệnh nhân.

## Nguyên tắc: dùng lại đúng đường "In nhãn nhanh" của web
App không tự tính nhãn. Mọi số trên nhãn (HSD, liều, dung môi, lô, lưu ý) lấy từ `evaluateQuickLabel` /
`printQuickLabelService` (src/services/donPhaCheQuickLabel.service.js) như trang In nhãn nhanh, để nhãn máy treo in
giống hệt nhãn in tay và lần in được ghi như in tay (TrangThai → Chuẩn bị, HSD, DonPhaChePrintLog, SoLanInNhan + 1).
Khác duy nhất: **app không bao giờ tự xác nhận cảnh báo**. Có cảnh báo (`needs_confirm`) hoặc bị chặn thì không ghi
gì, trả về cho app để DS xử lý trên web.

## 1. POST /labels/check (chỉ đọc)
Gửi `{"maDon","ttPhaChe"?,"dichVu"?,"ngayPha"? (YYYY-MM-DD, mặc định hôm nay VN)}`.
Trả `{"ok":true,"status":"ready"|"needs_confirm"|"blocked","alerts":[{"code","level","title","content"}],
"claim":{"by","until"}|null,"label":<payload>}`. Không có mã đơn: 404.
`label` = đúng dạng một phần tử của `buildLabelPayloadsForOrders` (MaDon, Khoa, NgayPha, DichVu, TTPhaChe, TrangThai,
GhiChu, HoTen, MaBN, NgaySinh, HanSuDungHienThi, các trường timeline, Labels[]), tính với printedAt = lúc gọi.
App dùng để xem trước nhãn.

## 2. Giữ chỗ
- `POST /labels/claim` `{"maDon","agent"}` (agent ví dụ "Q9BH1", 1–40 ký tự) → giữ 120 giây, một câu UPDATE nguyên
  tử (chưa ai giữ, hoặc hết hạn, hoặc chính agent đó). Trả `{"ok":true,"claimToken","until"}` hoặc
  `{"ok":false,"reason":"held","by","until"}` / `"already_printed"` (SoLanInNhan > 0) / `"blocked"` / 404.
- `POST /labels/release` `{"maDon","claimToken"}` → nhả. Gửi lại không sao.
- Lưu: bảng mới (ví dụ `DonPhaCheAutoPrint`: DonPhaCheId UNIQUE, ClaimBy, ClaimToken, ClaimUntil, BlockedAt,
  BlockedReason, BlockedDetailJson, LastResult, LastResultAt, LastError) — không thêm cột vào DonPhaChe nếu tránh được.
- Web: `/donphache/quick-label/print` (và in nhãn theo phiếu nếu dễ) gặp đơn đang bị máy treo giữ (chưa hết hạn) thì
  trả cảnh báo mức 3 "Máy treo đang in đơn này", không ghi. Đơn bị chặn thì thêm cảnh báo mức 3 như mục 4.

## 3. In
- `POST /labels/print` `{"maDon","claimToken","ttPhaChe"?,"dichVu"?,"ngayPha"?}` → claim phải còn hiệu lực và đúng
  token (sai: 409 `claim_lost`). Chạy như printQuickLabelService với `PrintSource = "automation_app"`, userId null,
  **không truyền confirmToken**. Kết quả:
  - đã ghi: `{"ok":true,"status":"printed","printedAt","soLanInNhan","label":<payload sau khi ghi>}`
  - chưa ghi: `{"ok":true,"status":"needs_confirm"|"blocked","alerts":[...]}` (app nhả chỗ, để DS in trên web)
- `POST /labels/result` `{"maDon","claimToken","ok":true|false,"labelCount","errorCode"?}` → nhả chỗ, ghi
  LastResult. ok=true: xếp vào tin Telegram "đã in" có sẵn (như POST /printed). ok=false (máy in lỗi sau khi worker đã
  ghi lần in): ghi LastError, báo Telegram ngay "máy treo chưa in được nhãn đơn <mã đơn>, khoa <khoa>, DS in lại trên
  web" (giới hạn tần suất như /alerts).

## 4. Đánh dấu bị chặn
- `POST /labels/blocked` `{"maDon","rule":"trung_hoat_chat","detail":{"hoatChat","thuoc":["tên biệt dược 1","tên 2"]}}`
  → ghi BlockedAt/Reason/Detail, báo Telegram **ngay** (không gom, mỗi đơn một lần): mã đơn, khoa, hoạt chất, tên
  thuốc. Không tên bệnh nhân.
- `POST /labels/unblock` `{"maDon"}` (cho sau này, khi DS sửa đơn).
- Worker cũng tự kiểm quy tắc này trong evaluateQuickLabel: thêm cảnh báo `SAME_ACTIVE_DIFF_BRAND` mức 3 khi trong đơn
  có 2 dòng thuốc (không hủy) cùng hoạt chất (DMThuoc.HoatChat chuẩn hóa: bỏ dấu, chữ thường, bỏ hàm lượng; hoặc
  dmphathuoc.HoatChatChuan) mà khác biệt dược (tên thuốc bỏ hàm lượng/quy cách khác nhau). Cùng biệt dược khác hàm
  lượng không báo. Test với Docetaxel EBEWE 20mg + 80mg (không báo) và Docetaxel EBEWE + Docetaxel hãng khác (báo).

## 5. Tra đơn: thêm trường cho POST /orders/lookup
Mỗi đơn trong `found` thêm: `ttPhaChe`, `dichVu`, `ngayPha`, `trongPhieu` (đã vào phiếu yêu cầu/giao),
`autoPrint`: `{"claimBy","claimUntil","blockedAt","blockedReason","lastResult","lastResultAt"}` hoặc null.
Không thêm tên bệnh nhân.

## 6. In lại từ điện thoại (làm sau 1–5)
- Web có nút "In lại ở máy treo" trên đơn (quyền như in nhãn). Worker ghi yêu cầu (dùng lại PrintCommand với một
  PrintAgent dành cho app automation, hoặc bảng mới), hết hạn sau 10 phút.
- `POST /labels/requests/claim` `{"agent"}` → lấy 1 yêu cầu đang chờ: `{"request":{"id","maDon","requestedAt"}}|null`.
- App in qua `/labels/print` với `"reprintRequestId"`: với yêu cầu này worker chấp nhận đúng cảnh báo `PRINTED`
  (DS đã chủ động bấm in lại), các cảnh báo khác vẫn trả needs_confirm.
- `POST /labels/requests/{id}/result` `{"ok","labelCount","errorCode"?}` → web hiện kết quả cho người bấm.

## Test và báo lại
Mỗi đường: đúng/sai khóa, thiếu trường, đơn không có; claim tranh chấp hai agent, hết hạn 2 phút, token sai; print
với cảnh báo không ghi gì; print ghi đúng PrintSource và SoLanInNhan; result ok/lỗi; blocked gửi Telegram một lần;
quy tắc trùng hoạt chất. Deploy staging (báo trước vì máy Q9BH1 đang nối staging), rồi báo: commit, migration, ví dụ
gửi/nhận của từng đường.

Staging đang có dmphathuoc 0 dòng nên mọi đơn ra NO_LABELS. Để thử in thật trên staging cần chép danh mục pha thuốc
(dmphathuoc, liên kết DMThuoc.DmphathuocId, danh mục dịch truyền) từ production sang staging — chỉ danh mục, không
dữ liệu bệnh nhân. Hỏi anh Huy trước khi đọc production.
