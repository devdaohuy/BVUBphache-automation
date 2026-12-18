# BVUBphache-automation

Ứng dụng tự động hóa phòng pha chế, Khoa Dược, Bệnh viện Ung Bướu.
Chạy trên **một máy Windows treo 24/7** trong phòng pha chế, đi kèm app web BVUBphache.

Phiên bản hiện tại: **0.1.2** (xem [CHANGELOG.md](CHANGELOG.md)).

## Có gì trong 0.1.0

- **Màn hình điều khiển chính**: bảng chức năng (bật/tắt, trạng thái, lần chạy gần nhất, lần chạy tới, kết quả),
  nút *Chạy theo lịch*, *Tạm dừng*, *Chạy ngay*, nhật ký có lọc lỗi, mở nhanh thư mục log / file xuất / file cấu hình.
- **Bộ chạy một hàng việc**: các chức năng chạy lần lượt, không bao giờ chạy song song, vì cùng dùng một cửa sổ eHospital.
- **Log mỗi ngày một file** trong `logs/`, tự xóa log cũ. Trạng thái lưu trong `data/state.json`, mở lại app vẫn thấy.
- **Chỉ cho chạy một app cùng lúc** (hai app cùng bấm eHospital sẽ loạn).
- **Chức năng 1: Auto Export Excel Ehos**: theo lịch (mặc định 5 phút/lần, T2 đến T7, 7:00 đến 17:00) tự bấm nút xuất Excel
  trên màn hình *Yêu cầu* và *Đã pha* của FPT.eHospital, lưu vào `exports/` với tên theo giờ
  (`YeuCau_20261215_081500.xlsx`), kiểm tra file là Excel thật, bỏ file trùng nội dung với lần trước, thử lại và
  tự đóng hộp thoại kẹt khi lỗi, báo *Lỗi liên tiếp* khi hỏng nhiều lần, tự xóa file cũ sau 7 ngày.
- **Công cụ dò control `ehos-inspector.exe`**: ghi lại tên nút, tab của eHospital để điền vào cấu hình.

> Phần bấm eHospital **chưa chạy được ngay**: cần tên các nút trên màn hình xuất Excel, lấy bằng công cụ dò (mục bên dưới).
> Trước khi có, app báo trạng thái *Chưa cấu hình*.

## Cài trên máy BV

1. Tải bản đóng gói: trên GitHub mở tab **Actions** → lần chạy mới nhất của *Kiểm tra và đóng gói* → mục **Artifacts**
   → `BVUBphache-automation-windows`. (Bản đã gắn version thì ở tab **Releases**.)
2. Giải nén vào một thư mục cố định, ví dụ `C:\BVUBphache-automation\`. Trong đó có:
   - `BVUBphache-automation.exe`: app chính
   - `ehos-inspector.exe`: công cụ dò control
   - `config.toml`: file cấu hình (mở bằng Notepad)
3. Chạy `BVUBphache-automation.exe`. Windows có thể hiện *Windows protected your PC* vì file chưa ký số:
   bấm **More info** → **Run anyway**.
4. Cho app tự mở khi bật máy: bấm `Win + R`, gõ `shell:startup`, Enter, rồi kéo *shortcut* của
   `BVUBphache-automation.exe` vào thư mục vừa mở.

### Máy treo cần

- Không ngủ, không tắt màn hình, **không khóa màn hình** (bấm nút cần màn hình đang mở):
  *Settings → System → Power & sleep* đặt *Never*; tắt màn hình chờ khóa.
- Tự đăng nhập Windows khi khởi động lại, eHospital mở sẵn và đã đăng nhập.
- Không ai dùng chuột trên máy này lúc app đang bấm.

## Công cụ dò control (việc cần làm trước)

1. Trên máy BV, mở eHospital tới **màn hình có nút xuất Excel** (màn hình *Yêu cầu*). Nên để màn hình chưa mở hồ sơ
   bệnh nhân nào.
2. Chạy `ehos-inspector.exe`, chọn:
   - **1** để liệt kê cửa sổ: tìm dòng của eHospital, nhớ số thứ tự.
   - **2** rồi gõ số đó: ghi toàn bộ nút của cửa sổ eHospital.
   - **3** để bắt nút dưới chuột: đưa chuột lên nút cần bấm (tab *Yêu cầu*, nút *Xuất Excel*...), **không bấm**,
     gõ tên đặt cho nút ở cửa sổ công cụ rồi Enter. Làm lần lượt từng nút, cả hộp thoại hiện ra sau khi bấm xuất Excel.
     Lặp lại cho màn hình *Đã pha*.
   - **4** để nén kết quả thành file `ket-qua-do_....zip`.
3. Gửi file `.zip` đó. Công cụ không đọc nội dung bảng dữ liệu (danh sách bệnh nhân, đơn), chỉ ghi tên nút; anh vẫn nên
   mở file `.txt` bên trong xem qua trước khi gửi.

Từ kết quả dò sẽ điền vào `config.toml`: `ehospital.main_window_title_re` và `steps` của từng màn hình.

## Cấu hình các bước bấm

Mỗi màn hình cần xuất là một mục `[[ehos_export.targets]]` trong `config.toml`. Ví dụ:

```toml
[[ehos_export.targets]]
key = "yeu_cau"
name = "Yêu cầu"
file_prefix = "YeuCau"
file_ext = ".xlsx"
steps = [
    { action = "focus" },
    { action = "select", title = "Yêu cầu", control_type = "TabItem" },
    { action = "click", auto_id = "btnXuatExcel", control_type = "Button" },
    { action = "save_dialog" },
    { action = "dismiss", window_title_re = "Thông báo", button_title_re = "OK|Không|No" },
]
```

Danh sách loại bước có ghi chú ngay trong `config.toml`. Sửa xong thì tắt app và mở lại.
Nếu file cấu hình sai, app báo dòng sai và không chạy.

Thêm `note = "..."` vào một bước để đặt tên dễ hiểu (ví dụ `note = "Bấm nút Xuất excel"`).
Tên này hiện trong cửa sổ trạng thái nhỏ và trong log.

## Cửa sổ trạng thái nhỏ

Từ 0.1.2, khi app đang thao tác eHospital sẽ hiện một cửa sổ nhỏ nằm trên cùng ở góc trên bên phải,
ngay dưới thanh tab của eHospital (vùng app không bấm vào). Lúc app chờ hoặc tạm dừng thì cửa sổ ẩn đi.

- dòng trên: tên app, đồng hồ chạy từng giây (đứng yên nghĩa là app bị treo);
- dòng giữa: **ĐANG CHẠY** (chấm xanh dương nhấp nháy); chạy xong hiện **XONG lúc HH:MM:SS - OK** (xanh lá)
  hoặc **- có lỗi** (đỏ) thêm 15 giây rồi ẩn;
- 4 dòng dưới: các bước gần nhất, ví dụ `10:05:31 Bước 9/23: Gõ mã báo cáo vào ô Tìm`.

Cửa sổ này không lấy focus, không hiện trên taskbar và cho chuột bấm xuyên qua, nên không cản app bấm eHospital
(kể cả nút Save của hộp lưu file nằm ở góc dưới phải). Đổi góc hoặc tắt bằng `status_window` trong mục `[app]`
của `config.toml`: `"top-right"`, `"bottom-right"`, `"top-left"`, `"bottom-left"` hoặc `"off"`.
Muốn cửa sổ luôn hiện (kể cả lúc chờ: **ĐANG CHỜ - lần chạy tới HH:MM**, **TẠM DỪNG**) thì đặt
`status_window_only_running = false`.
- dòng cuối (từ 0.6.0): phím tắt và trạng thái tự xuất Excel, ví dụ `⌨ Ctrl+Alt+E bật/tắt tự xuất Excel · ĐANG BẬT`.

## Phím tắt bật/tắt tự xuất Excel (từ bản 0.6.0)

Bấm **Ctrl+Alt+E** ở bất kỳ đâu trên máy (kể cả đang đứng trong eHospital) để bật hoặc tắt chức năng
"Lấy file Excel từ eHospital". App hiện thông báo ở góc màn hình và cửa sổ nhỏ hiện "Đã BẬT/TẮT tự xuất Excel"
trong 5 giây. Tắt khi app đang xuất dở thì app dừng sau bước đang làm, đưa eHospital về màn hình đầu rồi thôi.
Trạng thái bật/tắt được giữ khi mở lại app. Ghi vào Nhật ký: "Đã tắt chức năng: ... (bằng phím tắt Ctrl+Alt+E)".

Ctrl+Alt+E được chọn vì Windows (bàn phím US) không dùng tổ hợp này, và ít chương trình dùng phím có cả Ctrl lẫn Alt.
Nếu thấy trùng phím của chương trình nào trên máy, hoặc muốn đổi phím, sửa `hotkey_export` trong mục `[app]`
của `config.toml` (phải có Ctrl, Alt hoặc Win; phím chữ, số hoặc F1-F24, ví dụ `"ctrl+shift+f9"`); để `""` là tắt
phím tắt. Nếu phím đã bị chương trình khác giữ, app ghi cảnh báo vào Nhật ký và phím chỉ chạy khi cửa sổ app đang mở.

## Màn hình chính (từ bản 0.4.0)

Theme Sun Valley kiểu Windows 11 ([sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme), giấy phép MIT).
Sidebar bên trái có sáu trang:

- **Tổng quan**: trạng thái, lần chạy tới, số lỗi hôm nay, số khoa in tự động; mỗi chức năng một thẻ có nút
  Chạy ngay và công tắc Bật; vài việc gần đây. Nút Tạm dừng / Chạy theo lịch ở góc trên.
- **Danh sách đơn pha chế** (từ 0.5.0): các đơn app đã đọc từ file Yêu cầu pha và Đã pha. Mỗi đơn một dòng (mã đơn,
  tên bệnh nhân, mã BN, khoa, ngày y lệnh, trạng thái), dòng phụ là từng thuốc (tên, số lượng, hoạt chất, mã dược,
  lô, hạn dùng). Lọc theo ngày y lệnh, khoa, ô tìm; công tắc "Chỉ đơn có trường trống". Bấm một dòng để xem đủ mọi
  cột của file Excel. Biểu tượng: ✓ YC / ✓ ĐP có trong file Yêu cầu / Đã pha, ☁ Gửi đã gửi lên app web,
  ☁ Thử gửi lên bản thử (staging), ○ Chưa gửi, ★ Mới app web tạo đơn mới, ⚠ có trường trống. In nhãn hiện
  "chưa có" vì app chưa in theo đơn (giai đoạn 4). Trường trống hoặc đọc không được ghi vào Nhật ký (chỉ đếm số dòng,
  không ghi tên bệnh nhân) và log kỹ thuật (ghi số dòng Excel).
- **Thuốc pha chế** (từ 0.5.0): mỗi thuốc một dòng, gom theo mã dược (không có mã thì theo tên): số đơn, tổng số
  lượng yêu cầu, đã pha, số lô, ngày gần nhất; bấm để xem tên trong eHospital, từng lô và số đơn theo khoa.
- **Nhật ký**: dành cho dược sĩ, lời dễ đọc. Lỗi ghi rõ bước nào lỗi và cách xử lý. Cũng ghi ra file
  `logs/nhat-ky-<ngày>.log`.
- **Cài đặt**: in nhãn tự động theo khoa. Bật khoa nào thì đơn của khoa đó app tự in nhãn (khi phần in thật xong,
  giai đoạn 4, và `[label_printer] enabled = true`); khoa tắt thì DS tự in trên app web. Danh sách khoa app tự lấy
  từ cột Khoa của file eHospital mỗi lần đọc file, bấm "Quét khoa từ file eHospital" để lấy ngay, hoặc thêm tay
  (tên phải viết giống eHospital). Khoa mới mặc định tắt. Lưu ở `data/settings.json` (không nằm trong file .zip
  nên cài bản mới đè lên vẫn giữ).
- **Kỹ thuật**: log chi tiết cho người phát triển, như file `logs/app-<ngày>.log`.

## Kho đơn pha chế (từ bản 0.5.0)

`data/don-pha-che.sqlite3` (SQLite có sẵn trong Python, không cài gì thêm). App tự đọc file mới trong `exports/`
và `exports/da-gui/<ngày>/` mỗi 60 giây, kể cả khi đang tạm dừng; dòng thuốc trùng (cùng khóa như app web) chỉ
lưu một lần. Lần đầu chạy, mỗi ngày chỉ đọc file mới nhất. Trạng thái đã gửi lấy từ `data/import-history.jsonl`.
Dữ liệu bệnh nhân chỉ nằm trên máy này. File hỏng thì app đổi tên thành `don-pha-che.hong-<giờ>.sqlite3` và đọc lại
từ file Excel còn giữ.

## Tự import lên worker (từ bản 0.2.0)

Phần `[worker_import]` trong `config.toml`. Bật `enabled = true`, để `mode = "dry_run"` chạy thử trước:
app đọc file xuất mới nhất và ghi vào log tên các cột nhận được, số dòng, không gửi gì.
Chạy thử ổn thì điền `base_url` của worker, chép agent key vào `data/agent_key.txt` (một dòng, không đưa
lên GitHub) và đổi `mode = "send"`.

App đọc file y như trang Nhập liệu Excel (`worker/fe_parser.py`, chép từ `docs/automation-import/reference_parser.py`),
nên file app gửi và file DS import tay có cùng khóa, worker không tạo trùng. Đặc tả và API ở
`docs/automation-import/README.md`. Trang web đổi cách đọc thì sửa bản tham chiếu, sinh lại vector, rồi chép lại.

Trước khi gửi (từ bản 0.7) app kiểm tra số lượng: trong một đơn có hai dòng thuốc giống hệt nhau, hoặc cùng mã
thuốc, cùng số lô mà khác liều, thì không gửi file, ghi Nhật ký và nhờ worker báo Telegram. Tắt bằng
`block_quantity_issues = false`. App cũng không gửi file cũ hơn file đã gửi gần nhất.

Nhật ký gửi: `data/import-history.jsonl` (mỗi file một dòng: kết quả, mã đơn mới) và
`data/worker-upload-log.jsonl` (từng bước: `doc_file`, `gui`, `worker_nhan`, `xong`, `trung_file`, `con_xu_ly`,
`worker_bao_loi`, `worker_canh_bao`, `khong_doi`, `kiem_tra_so_luong`, `bao_telegram`, `loi_goi_worker`, `loi_doc_file`, `chua_cau_hinh`, `ket_qua_luot`; trường `muc` là
`info` / `canh_bao` / `loi`, dùng để chọn việc báo Telegram). Không có agent key hay thông tin bệnh nhân.

## Cấu trúc mã nguồn

```
src/bvubphache_automation/
  main.py             khởi động app
  config.py           đọc và kiểm tra config.toml
  paths.py            thư mục cạnh file .exe
  logs.py             log kỹ thuật theo ngày + nhật ký dược sĩ + log cho màn hình
  userlog.py          nhật ký dược sĩ: loại, bước lỗi, cách xử lý, đổi lỗi kỹ thuật ra lời dễ hiểu
  settings.py         cài đặt người dùng (data/settings.json): in nhãn tự động theo khoa
  khoa_scan.py        lấy danh sách khoa từ file eHospital mới nhất
  state.py            lưu trạng thái lần chạy
  instance_lock.py    chỉ một app chạy cùng lúc
  fileutils.py        đặt tên, chờ ghi xong, kiểm tra file Excel, dọn file cũ
  core/schedule.py    lịch chạy (phút, ngày, khung giờ)
  core/feature.py     khung chung của một chức năng
  core/runner.py      bộ chạy một hàng việc
  ehos/driver.py      bấm FPT.eHospital bằng pywinauto (UIA), theo tên control
  features/           các chức năng (đăng ký trong features/__init__.py)
    ehos_export.py    Auto Export Excel Ehos
    worker_import.py  Tự import lên worker
  worker/client.py    gọi worker BVUBphache (agent key)
  worker/ehos_rows.py đọc file Excel eHospital thành các dòng gửi worker
  ui/main_window.py   cửa sổ chính: sidebar, chuyển trang, cập nhật mỗi giây
  ui/pages.py         các trang Tổng quan, Nhật ký, Cài đặt, Kỹ thuật
  ui/orders_pages.py  trang Danh sách đơn pha chế và Thuốc pha chế
  orders/             kho đơn: excel.py đọc file, store.py SQLite, ingest.py tự đọc file mới, view.py chữ hiển thị
  ui/theme.py         theme Sun Valley, màu, phông chữ
  ui/widgets.py       thẻ, nhãn trạng thái, mục sidebar
  ui/viewmodel.py     chữ và số hiển thị (không cần tkinter, có test)
  resources/config.example.toml
tools/ehos_inspector.py   công cụ dò control
scripts/build.ps1         đóng gói .exe
tests/                    kiểm tra tự động (pytest)
```

Thêm chức năng mới: viết một lớp kế thừa `Feature` trong `features/`, có `key`, `name`, `run()` trả về
`FeatureResult`, rồi thêm vào `build_features()`. Màn hình điều khiển tự hiện chức năng mới.

## Phát triển

Cần Python 3.11 trở lên (bản đóng gói dùng 3.12, chạy trên Windows 10/11).

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"
pytest
python -m bvubphache_automation          # mở app (config.toml tạo ở thư mục đang đứng)
python -m bvubphache_automation --headless
```

Đóng gói trên máy Windows: `powershell -ExecutionPolicy Bypass -File scripts\build.ps1`.
Đẩy lên nhánh `main` thì GitHub Actions tự kiểm tra và đóng gói.

## Quy ước phiên bản

Theo [SemVer](https://semver.org/lang/vi/): `MAJOR.MINOR.PATCH`.

- Sửa lỗi: tăng PATCH (0.1.0 → 0.1.1). Thêm chức năng: tăng MINOR (0.1.0 → 0.2.0).
- Số phiên bản nằm duy nhất ở `src/bvubphache_automation/__init__.py`.
- Mỗi lần phát hành: ghi vào `CHANGELOG.md`, commit, gắn tag `vX.Y.Z` và đẩy lên; Actions tự tạo bản phát hành.

## Lộ trình

- 0.2.0: gửi file Excel lên worker BVUBphache (import, chống trùng dòng).
- 0.3.0: bắt đơn mới và in nhãn qua máy in USB.
- Sau đó: tự tạo phiếu, online đơn eHospital (thay agent PowerShell cũ), báo lỗi qua Telegram, AI agent.

Kế hoạch tổng: tài liệu *Kế hoạch tự động hóa phòng pha chế*.
