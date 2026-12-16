# Nhập Excel eHospital từ app tự động (máy treo)

> Nguồn gốc: thư mục `docs/automation-import/` của repo worker BVUBphache. Các đường dẫn `scripts/...`, `src/...` và `bvubbaoche-project/...` bên dưới là của repo worker/FE, không phải repo này.

App tự động (repo `BVUBphache-automation`, `worker/ehos_rows.py`) tải báo cáo eHospital rồi gửi lên worker, đi đúng đường nhập nền của trang **Nhập liệu Excel**. Worker không đọc Excel: app phải đọc file và sinh dòng, `rowKey`, `contentHash`, lô **giống hệt trang web**, nếu không import tự động và import tay sẽ tạo trùng hoặc không nhận ra nhau.

- Nguồn chuẩn (FE): `bvubbaoche-project/src/services/importExcel/` — `importExcel.formats.js` (đọc file), `importExcel.utils.js` (chuẩn hóa, rowKey), `importExcel.batch.js` (kiểm, bỏ trùng), `importExcel.lots.js` (lô, contentHash).
- Bản Python tham chiếu đã đối chiếu: [`reference_parser.py`](reference_parser.py). `python3 docs/automation-import/reference_parser.py --check` phải in `KHỚP` cho cả hai vector. Đã chạy so với FE trên 3 file thật (420 và 889 dòng): cùng contentHash, cùng từng byte các lô.
- Test vector: [`vectors/`](vectors/) — file Excel GIẢ theo đúng bố cục báo cáo thật và JSON do chính code FE sinh. Sinh lại: `node scripts/automation-import/gen-vectors.mjs` (cần repo FE cạnh repo này).

## API

Cả hai route dùng `Authorization: Bearer <EHOSPITAL_AGENT_KEY>` (cùng khóa với agent eHospital), không cần đăng nhập app. Sai/thiếu khóa → `401`; worker chưa đặt khóa → `503`. Mọi response có `Cache-Control: no-store`, lỗi dạng `{ok:false,error}` (tiếng Việt).

### `POST /integrations/automation/import-jobs`

`Content-Type: application/json`, body tối đa 8 MB, **giống hệt** body trang web gửi `POST /import-jobs`:

```json
{
  "meta": { "fileName": "PHA00B01902.xlsx", "format": "DA_PHA", "totalRows": 17, "contentHash": "<sha256 hex>" },
  "lots": ["[{...dòng...},{...}]", "[...]"],
  "force": true
}
```

- `format`: `YEU_CAU_PHA` (PHA00B01903) hoặc `DA_PHA` (PHA00B01902). `totalRows` = số dòng gửi (sau khi bỏ dòng lỗi/trùng), 1–5000. `lots`: 1–400 chuỗi, mỗi chuỗi ≤ 1.000.000 ký tự.
- `force` (tùy chọn): chỉ gửi khi muốn nhập lại file đã nhập xong. App tự động không cần.
- Người tạo phiên: `CreatedByUserId = null`, `CreatedByName = "App tự động (máy treo)"` (hiện ở lịch sử phiên trên trang Nhập liệu Excel).
- Trả `202 {ok:true, duplicate:null, job}` khi tạo phiên mới; `200 {ok:true, duplicate:"active", job}` khi cùng nội dung đang chờ/chạy (kể cả do người bấm tay); `200 {ok:true, duplicate:"done", job}` khi nội dung đã nhập xong (không tạo phiên, không ghi gì).
- `400` dữ liệu sai (`Loại file không hợp lệ`, `Thiếu mã nội dung file`, `Số dòng không hợp lệ`, `Dữ liệu file không hợp lệ`, `Nội dung không hợp lệ`, `Yêu cầu phải là JSON.`), `413` quá 8 MB, `503` đang tắt nhập liệu (`IMPORT_JOBS_ENABLED=false`).

### `GET /integrations/automation/import-jobs/:id`

`200 {ok:true, job, result, newMaDon}`; `404` không có phiên.

- `job`: như `GET /import-jobs/:id` — `id, fileName, format, totalRows, processedRows, status (queued|running|paused|done|failed|canceled), createdByUserId, createdByName, createdAt, startedAt, finishedAt, resumeAt, errorText, summary, overview, integrityOk, position`.
- `result`: kết quả gộp như màn hình (`summary`, `visibilitySummary`, `integrityOk`), `null` khi chưa xử lý lô nào.
- `newMaDon`: mọi mã đơn **được tạo mới** trong phiên (không gồm đơn đã có mà chỉ thêm thuốc). Chỉ đủ khi `job.status = "done"`; lúc đang chạy là các đơn tạo tới lô hiện tại. Phiên trả `duplicate:"done"` thì `newMaDon` là của phiên cũ đó.
- Hỏi lại vài giây một lần tới khi `status` là `done`/`failed`/`canceled`. `paused` = hết hạn mức D1, tự chạy tiếp sau 7 giờ 05 sáng (`resumeAt`).

## Đặc tả đọc file (theo FE)

### 1. Nhận diện loại file

Trang tính **đầu tiên**, ô **E6** (`(v || w || '').toString().trim()`):

- bằng đúng `BÁO CÁO DANH SÁCH BỆNH NHÂN YÊU CẦU PHA THUỐC` → `YEU_CAU_PHA`;
- chứa `BÁO CÁO DANH SÁCH THUỐC ĐÃ THỰC HIỆN PHA` → `DA_PHA`;
- khác → trang web báo "Không nhận diện được loại file".

### 2. Dòng tiêu đề, vùng dữ liệu

- Tiêu đề cố định ở **dòng Excel 12**, dữ liệu từ **dòng 13**. Chỉ quét vùng `A1:AD2000` (cột A..AD, tới dòng 2000). Không tự dò dòng tiêu đề.
- Dừng khi ô **cột C** chứa `Tổng cộng`.
- Bỏ qua dòng mà mọi cột được map đều trống (giá trị ô `""`, `null`). Ô số `0` vẫn tính là có dữ liệu.
- `rawIndex` = số dòng Excel (đếm từ 1).

Bố cục file thật đo được (ô tiêu đề gộp, cột phụ là chuỗi rỗng):

| Báo cáo | Cột (dòng 12) |
| --- | --- |
| PHA00B01903 | B STT · C Ngày y lệnh (C:F) · G Ngày pha thuốc · H Mã đơn thuốc · I Bác sĩ kê đơn · J Khoa (J:L) · M Tên bệnh nhân (M:N) · O Mã bệnh nhân · P Năm sinh · Q Giới tính · R Đối tương BHYT (R:S) · T Mã dược (T:U) · V Tên thuốc · W Tên hoạt chất - hàm lượng · X Đơn vị tính · Y Số lô (Y:Z) · AA Hạn dùng (AA:AC) · AD Số lượng |
| PHA00B01902 | B STT · C Ngày y lệnh (C:E) · F Mã đơn thuốc · G Bác sĩ kê đơn · H Khoa · I Tên bệnh nhân (I:K) · L Mã bệnh nhân · M Năm sinh (M:N) · O Giới tính · P Đối tương BHYT · Q Mã dược · R Tên thuốc (R:S) · T Tên hoạt chất - hàm lượng (T:U) · V Đơn vị tính · W Số lô · X Hạn dùng · Y Số lượng xuất · Z Người duyệt đơn (Z:AA) · AB Ngày pha thuốc (AB:AD) |

Kiểu ô trên file thật: Ngày y lệnh là **số serial có phần giờ**, định dạng `[$-10409]dd/mm/yyyy`; Hạn dùng, Ngày pha thuốc (1902) cũng là serial định dạng ngày. Năm sinh là số nguyên. Mã đơn, Mã dược, Số lô phần lớn là chữ nhưng **có ô là số** (vd. Mã dược `40.10` lưu thành số `40.1`).

### 3. Tên cột → trường

Map theo **tên tiêu đề**, không theo vị trí: tiêu đề ô (trim, viết thường) **chứa** một trong các chuỗi (viết thường) thì gán cột đó; nhiều ô khớp thì ô bên phải thắng. Cột không có trong bảng bị bỏ (vd. YCP bỏ Ngày pha thuốc/Số lô/Hạn dùng; DA_PHA bỏ Người duyệt đơn).

| Khóa thô | Tiêu đề chứa | Kiểu | Loại file |
| --- | --- | --- | --- |
| NgayYLenh | `Ngày y lệnh` | date | cả hai |
| MaDon | `Mã đơn thuốc`, `Mã đơn` | text | cả hai |
| BacSi | `Bác sĩ kê đơn` | text | cả hai |
| Khoa | `Khoa` | text | cả hai |
| HoTen | `Tên bệnh nhân`, `Họ tên` | text | cả hai |
| MaBN | `Mã bệnh nhân`, `Mã BN` | text | cả hai |
| DoiTuongBHYT | `Đối tương BHYT` (đúng chính tả trên file) | text | cả hai |
| NgaySinh | `Năm sinh`, `Ngày sinh` | text | cả hai |
| GioiTinh | `Giới tính` | text | cả hai |
| MaThuoc | `Mã dược`, `Mã thuốc` | text | cả hai |
| TenThuoc | `Tên thuốc` | text | cả hai |
| HoatChat | `Tên hoạt chất`, `Tên hoạt chất - hàm lượng` | text | cả hai |
| DonViTinh | `Đơn vị tính`, `ĐVT` | text | cả hai |
| SoLo | `Số lô`, `Số LO` | text | DA_PHA |
| HanDung | `Hạn dùng` | date | DA_PHA |
| SoLuong | `Số lượng` (khớp cả `Số lượng xuất`) | number | cả hai |
| NgayPha | `Ngày pha thuốc` | date | DA_PHA |

Giá trị ô lấy như SheetJS mặc định: ô ngày là **số serial** (openpyxl trả `datetime` → đổi lại serial, xem `cell_value`), chữ giữ nguyên, số giữ là số. Kiểu đọc:

- **text**: giữ nguyên giá trị (số vẫn là số), ô trống → `""`.
- **number**: `Number(String(v ?? '').replace(',', '.'))` (chỉ thay dấu phẩy **đầu tiên**); không hữu hạn → `null`. **Ô rỗng ra `0`**, không phải `null`.
- **date**: `toISODate` dưới đây.

`toISODate(v)`: `""`/`null` → `""`. Nếu `Number(v)` hữu hạn và `> 60`: ngày UTC của `1899-12-30 + v ngày` (cắt phần lẻ mili giây, bỏ giờ) → `yyyy-mm-dd`. Ngược lại `s = String(v).trim()`: khớp `^\d{4}-\d{2}-\d{2}$` → giữ; khớp `^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$` → `yyyy-mm-dd` (năm 2 chữ số thêm `20`, không kiểm ngày hợp lệ); khác → **giữ nguyên chuỗi** (vd. `"16/12/2026 08:30"` không đổi được và đi thẳng vào rowKey).

Mọi chỗ "chuỗi hóa số" dùng `String(number)` của JavaScript: `2` → `"2"`, `1.5` → `"1.5"`, `40.10` → `"40.1"`, `1e-7` → `"1e-7"` (`js_num_str`). `trim()` là trim của JS (`js_trim`). Không chuẩn hóa Unicode (NFC/NFD), không bỏ dấu.

### 4. Chuẩn hóa từng dòng → trường gửi lên

`a || b` theo JS: `""`, `0`, `null`, `NaN`, `false` coi là trống. `safeText(v)` = `""` nếu null, ngược lại `String(v).trim()`.

| Trường | Cách tính |
| --- | --- |
| `rowKey` | mục 5 |
| `sourceFormat` | `YEU_CAU_PHA` / `DA_PHA` |
| `rawIndex` | số dòng Excel |
| `MaDon`, `MaBN`, `Khoa`, `MaThuoc`, `BacSi`, `NgaySinh`, `GioiTinh`, `DoiTuongBHYT` | `safeText(giá trị || null)` (ô số → `String(number)`) |
| `TenBenhNhan` | `safeText(HoTen)` |
| `DonVi` | `safeText(DonViTinh)` |
| `NgayYLenh` | `toISODate` |
| `NgayPha` | DA_PHA: `toISODate(NgayPha)`; YEU_CAU_PHA: luôn `""` |
| `DichVu` | luôn `null` |
| `TenThuoc` | `normalizeDrugName(TenThuoc, DonVi, HoatChat)` dưới đây |
| `LieuDung` | số từ cột Số lượng (đã đọc kiểu number); `null` nếu không có cột |
| `TrangThai` | luôn `"Đợi"` |
| `HoatChat`, `HamLuong` | nếu HoatChat là chuỗi khác rỗng: tách ở dấu `-` **đầu tiên**, trim hai phía; không có `-` → `HoatChat` = cả chuỗi, `HamLuong` = `""`; khác → cả hai `""` |
| `DuongDung` | luôn `"IV"` |
| `SoLo` (DA_PHA) | `String(v).trim()`, gộp khoảng trắng liên tiếp thành 1; giữ hoa/thường; null → `""` |
| `HanDung` (DA_PHA) | `toISODate` |

`normalizeDrugName(ten, donVi, hoatChat)` — **chỉ dùng 2 cột của file, không tra danh mục DMThuoc**:

1. `ten` null → `""`. `raw = String(ten)`, `value = raw.trim()`.
2. `donVi.trim().toLowerCase()` là `chai` hoặc `túi` → trả **nguyên `raw`** (không trim, giữ ngoặc). Đây là lý do một số rowKey có ngoặc (trên file thật: mọi khóa có ngoặc đều là ĐVT Chai/Túi).
3. `hoatChat` trống → cách cũ: bỏ cụm `(...)` ở **cuối** (`/\s*(\([^()]*\)\s*)+$/`), gộp khoảng trắng.
4. `anchor` = phần trước dấu `-` đầu tiên của hoatChat (trim); rỗng → cách cũ.
5. Lấy các cụm trong ngoặc đơn không lồng `(...)` (trim, bỏ rỗng). Không có cụm → `value`. Có: cụm **đầu tiên không chứa anchor** (so viết thường) → lấy; không có thì cụm đầu tiên **có chữ số** → lấy; không có thì bỏ mọi cụm ngoặc, lấy phần ngoài (rỗng thì `value`).
6. Thay `;` bằng khoảng trắng, gộp khoảng trắng, trim. Rỗng → cách cũ.

Lưu ý: regex chỉ bắt ngoặc **không lồng**. `Natri clorid (Sodium Chloride 0,9% 250ml (PC))` được giữ nguyên chỉ vì ĐVT là Chai/Túi; nếu ĐVT khác, cụm duy nhất bắt được là `PC` và tên ra `PC`. App phải làm y như vậy (đây là hành vi của trang web, muốn đổi thì sửa trang web trước).

Trên D1 còn khóa cũ (vd. `EBEWE 20MG/2ML` bên cạnh `DOCETAXEL EBEWE 20MG/2ML`) do quy tắc tên thuốc của trang web từng đổi; đặc tả này là quy tắc **hiện tại**. Khóa cũ không chặn trùng với khóa mới.

Ví dụ: `Docetaxel EBEWE 20mg/2ml (Docetaxel)` → `Docetaxel EBEWE 20mg/2ml`; `Docetaxel (Taxotere 80mg/4ml)` + `Docetaxel - 80mg/4ml` → `Taxotere 80mg/4ml`; `Gemcitabin (Gemcitabine 1000mg)` + `Gemcitabine - 1000mg` → `Gemcitabine 1000mg`; `Anzatax 30mg/5ml (Paclitaxel)` → `Anzatax 30mg/5ml`; `Glucose 5% 500ml (Glucose)` ĐVT Túi → giữ nguyên.

### 5. Kiểm, rowKey, bỏ trùng

Bỏ dòng (không gửi) theo thứ tự: `TenThuoc` rỗng → "Thiếu tên thuốc"; `LieuDung` không phải số → "Liều dùng không hợp lệ"; thiếu cả `MaDon` lẫn `MaBN` → "Thiếu MaDon hoặc MaBN"; thiếu cả `NgayPha` lẫn `NgayYLenh` → "Thiếu ngày pha / ngày y lệnh".

`rowKey` (nối bằng `|`):

- Có `MaDon`: `FORMAT | MaDon | TÊN THUỐC | liều | ĐVT | ngày` và với DA_PHA có số lô thì thêm `| SỐ LÔ`.
  - `TÊN THUỐC` = `TenThuoc.trim().toUpperCase()` (giữ dấu: `LỌ`, `TÚI`); `ĐVT` = `DonVi.trim().toUpperCase()`; `liều` = `String(LieuDung)` (số thực in ngắn nhất: ô `1.1000000000000001` là cùng số double với `1.1` nên ra `1.1`); `SỐ LÔ` = `SoLo.trim().toUpperCase()`.
  - `ngày` = `toISODate(NgayPha) || toISODate(NgayYLenh)`: DA_PHA dùng **Ngày pha thuốc**, ô trống thì ngày y lệnh; YEU_CAU_PHA luôn là ngày y lệnh.
- Không có `MaDon`: `FORMAT | MaBN | ngày y lệnh | TÊN THUỐC | liều | ĐVT` (thứ tự khác).

Ví dụ: `DA_PHA|9912160001|ANZATAX 100MG/16,7ML|1|LỌ|2026-12-17|ANZ2301`, `YEU_CAU_PHA|9912160001|GEMCITABINE 1000MG|1.5|LỌ|2026-12-16`.

Bỏ trùng trong file theo `rowKey`: giữ dòng gặp **trước**, giữ thứ tự xuất hiện.

### 6. contentHash

`sha256_hex(utf8(JSON.stringify([format, rowKeys.sort()])))` trên các dòng gửi (sau bỏ trùng). `sort()` mặc định của JS (so theo mã UTF-16); `JSON.stringify` không khoảng trắng, giữ nguyên tiếng Việt (Python: `json.dumps(..., ensure_ascii=False, separators=(",", ":"))`). **Không** băm byte file và không gồm tên file: hai máy tải cùng báo cáo, hay app và người bấm tay, ra cùng mã → worker trả `duplicate`.

### 7. Lô

- `IMPORT_LOT_SIZE = 50`. Gom dòng theo `MaDon || rowKey`, theo thứ tự lần gặp đầu (dòng sau của cùng đơn dù nằm cuối file vẫn về nhóm đó).
- Lần lượt đặt cả nhóm vào lô hiện tại; nếu lô đang có dòng và thêm nhóm sẽ vượt 50 thì đóng lô, mở lô mới. Một đơn không bao giờ bị tách; đơn > 50 dòng đi nguyên một lô.
- Mỗi lô = `JSON.stringify(mảng dòng)`, dòng là object mục 4 (không có `raw`). Thứ tự khóa không ảnh hưởng worker; số nguyên ghi không có `.0`.

## Đối chiếu với `ehos_rows.py` (nhánh `feature/tu-import-worker`, commit `c166005`)

Đo bằng cách chạy `parse_export` + `build_payload` trên hai file `vectors/*.xlsx` và so với JSON của trang web:

| | Dòng gửi (app / web) | rowKey khớp | contentHash |
| --- | --- | --- | --- |
| 1903 Yêu cầu pha | 65 / 66 | 19 | lệch |
| 1902 Đã pha | 18 / 17 | 4 | lệch |

Đã khớp trang web từ commit `a0de5c4`/`c166005`: tìm đúng dòng tiêu đề 12 trên file mẫu, Đã pha dùng Ngày pha thuốc, liều 1902 lấy Số lượng xuất, chữ trong khóa viết HOA giữ dấu, số in giống JavaScript.

Còn 10 chỗ phải sửa:

1. **Tên thuốc** (lệch nhiều nhất): đang lấy nguyên cột Tên thuốc (`PACLITAXEL (ANZATAX 100MG/16,7ML)`); trang web chuẩn hóa theo `normalizeDrugName` mục 4 (`ANZATAX 100MG/16,7ML`), giữ nguyên với ĐVT Chai/Túi. Trường `TenThuoc` gửi lên cũng phải là tên đã chuẩn hóa.
2. **Số lô rỗng**: khóa Đã pha đang có `|` cuối khi không có số lô (`...|2026-12-17|`); trang web chỉ thêm `|SỐ LÔ` khi có số lô.
3. **Dòng thiếu mã đơn**: đang bỏ; trang web dùng khóa dự phòng `FORMAT|MaBN|ngày y lệnh|TÊN THUỐC|liều|ĐVT` và vẫn gửi. Điều kiện bỏ dòng phải đúng mục 5 (không bắt buộc `MaBN`, `TenBenhNhan`, `DonVi`). Dòng trang web gửi mà thiếu `MaDon`/`MaBN`/`TenBenhNhan`/`DonVi` sẽ bị worker báo lỗi dòng trong `result` (vẫn tính vào `totalRows`), nên app phải gửi y như trang web để số dòng khớp.
4. **Bỏ trùng trong file**: chưa bỏ (1902 gửi 18 dòng, trang web 17). Giữ dòng gặp trước theo `rowKey`.
5. **Dò tiêu đề, tên cột**: đang dò 30 dòng đầu, so bằng tên đã bỏ dấu. Trang web cố định dòng 12, so "chứa", giữ dấu, ô bên phải thắng; cột ngoài bảng mục 3 không đọc. `Mã dược` vào `MaThuoc` (không gửi `MaDuoc`); không đọc `SoLo`/`HanDung`/`NgayPha` ở 1903.
6. **Hoạt chất, hàm lượng**: tách từ cột "Tên hoạt chất - hàm lượng" ở dấu `-` đầu tiên thành `HoatChat` + `HamLuong` (đang gửi nguyên chuỗi vào `HoatChat`, thiếu `HamLuong`).
7. **Ô số / ô ngày**: `cell_text` in `datetime` thành `yyyy-mm-dd HH:MM:SS`; trang web coi ô ngày là số serial rồi `toISODate`, chuỗi ngày có giờ thì giữ nguyên, năm 2 chữ số thêm `20`. Ô Số lượng rỗng ra `0`. Dùng `cell_value`, `to_iso_date`, `parse_number` của `reference_parser.py`.
8. **contentHash**: đang là SHA-256 byte file; phải là mục 6 (băm danh sách rowKey đã sắp xếp), để app và người bấm tay nhận ra cùng một file.
9. **Lô**: đang cắt đều 50 dòng; phải gom theo đơn (mục 7).
10. **Trường cố định**: thiếu `rawIndex`, `TrangThai: "Đợi"`, `DuongDung: "IV"`, `DichVu: null`, `NgayPha: ""` cho 1903; không gửi `MaDuoc`, `SoLo`, `HanDung` ở 1903.

Cách nhanh nhất: dùng lại các hàm trong `reference_parser.py`, rồi viết test so với hai file `vectors/*.json` (dòng, `invalidRows`, `duplicateRows`, `requestBody`). Khớp hết thì đặt `SPEC_VERIFIED = True`.

## Worker bản thử và bản thật

| | URL | D1 |
| --- | --- | --- |
| Bản thử (staging) | `https://bvubphache-worker-staging.bvubphache.workers.dev` | `bvubphache-db-staging` (riêng, không có dữ liệu thật) |
| Bản thật (production) | `https://bvubphache-worker-production.bvubphache.workers.dev` | `bvubphache-db` |

Bản thử có khóa agent riêng, khác bản thật; khóa không nằm trong repo nào, nhận riêng rồi đặt vào file khóa của app. Trong repo worker: `npm run db:migrate:staging`, `npm run deploy:staging`, smoke `scripts/smoke-automation-import.http`.
