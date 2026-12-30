# Nhật ký thay đổi

Ghi theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/), phiên bản theo [SemVer](https://semver.org/lang/vi/).

## [Chưa phát hành]

### Bản 0.9.5
- **Chuyển trang hiện ngay** (anh Huy 30/12: mỗi lần mở một trang app như dựng lại từ đầu, chờ lâu). Đo bằng
  `tools/bench/switch_pages.py`, nguyên nhân theo thứ tự nặng nhẹ:
  - Bảng bị xóa hết rồi thêm lại từng hàng ngay trên luồng màn hình. Mỗi lệnh vẽ phải chờ luồng nền nhường tới 5 ms,
    nên đúng lúc app đang đọc file Excel thì cả màn hình đứng nhiều giây.
  - Trang In nhãn đọc lại cả kho đơn một lần cho mỗi đơn (thiếu chỉ mục theo mã đơn), rồi dựng lại nhãn của mọi đơn.
  - Hiệu ứng trượt xếp lại bố cục cả trang ở từng khung hình trong 180 ms.
- Cách mới: các trang dựng sẵn lúc mở app và giữ nguyên, bỏ hiệu ứng trượt; dữ liệu nạp ở luồng riêng (`ui/loader.py`);
  bảng chỉ cập nhật phần thay đổi trong một lệnh (`ui/tree_sync.py`), giữ chỗ đang cuộn, hàng đang chọn, đơn đang đóng;
  luồng nền phải nhường màn hình nhanh hơn; kho đơn có thêm chỉ mục theo mã đơn.
- Trang In nhãn: khi bảng chưa kịp cập nhật thì đầu trang ghi "Đang cập nhật trạng thái in...", nạp lỗi thì ghi trạng
  thái có thể cũ; sang ngày mới thì bỏ ngay danh sách hôm qua. Khung bên phải đổi theo khi đơn đang chọn đổi trạng thái.
- Không đổi quy tắc nhập, quy tắc in, nội dung nhãn, bước giữ đơn, lịch chạy hay cài đặt mặc định.

### Bản 0.9.3
- **Đơn nhiều thuốc kèm dung môi (2 nhãn trở lên) in được** (anh Huy 23/12): app hỏi worker cách web chia nhãn và
  ghép dung môi cho đơn (`POST /integrations/automation/order-labels`, xem docs/automation-labels/order-labels.md),
  rồi in đúng theo đó: mỗi thuốc một nhãn, mỗi nhãn một chai/túi dung môi web đã chọn. Một lần giữ đơn, một lần in,
  báo web số nhãn đã in. Web chưa ghép chắc chắn (còn cảnh báo, chưa chọn dung môi), worker chưa có đường này, hoặc
  nhãn web không khớp dòng thuốc của app: không đoán, vẫn để DS in tay. App tra lại mỗi 5 phút.
- **Lưu ý quan trọng trên nhãn** lấy từ danh mục pha thuốc như nhãn web: dòng `[!]` = Thông tin nhãn, dòng `[*]` =
  Bảo quản sau pha chế, bỏ dòng nào danh mục tắt hiển thị. Cần worker trả thêm các trường này trong danh mục;
  chưa có thì để trống như trước.
- Trang In nhãn: bộ lọc **Tất cả, Yêu cầu, Đã pha, In nhãn, Không in nhãn**, có số đơn mỗi nhóm. "Không in nhãn" là
  đơn app không in: khoa không bật in, bị chặn, cần in tay, web đã in hoặc không ở trạng thái Đợi, máy in lỗi.

### Bản 0.9.2
- Lệnh `--check-worker`, `--list-printers`, `--print-test-label` chạy từ cửa sổ dòng lệnh thường giờ hiện chữ (bản .exe
  dạng app cửa sổ trước đây chỉ ghi vào log). Ghi ra file thì vẫn như cũ.
- Nhật ký dược sĩ (mục "Việc gần đây", file nhat-ky) không ghi mã đơn ở các dòng in nhãn nữa; mã đơn xem ở trang
  In nhãn.
- Trang In nhãn: thêm cột **STT** (số thứ tự đơn trong ngày, 1 = đơn đầu tiên), **Phân loại** ("Yêu cầu" khi đơn chỉ
  có trong file Yêu cầu pha, "Đã pha" khi đã có trong file Đã pha) và **Ngày y lệnh** đúng như trong file Excel
  (dd/mm/yyyy giờ:phút:giây). Cột STT cũ đổi tên thành "STT pha chế". Có thanh kéo ngang cho màn hình nhỏ.
- Quy tắc Yêu cầu / Đã pha (anh Huy 23/12) trong kho đơn của app: đơn Yêu cầu pha là hàng đợi, đơn Đã pha cập nhật chính
  đơn yêu cầu cùng mã đơn (chưa có thì thành đơn mới). Thông tin đơn (khoa, bệnh nhân, ngày y lệnh) lấy từ dòng Đã pha
  nếu có (ghi đè thông tin từ Yêu cầu pha). Nhập lại file Yêu cầu pha mà đơn đã có Đã pha thì không cập nhật, không
  thêm dòng vào đơn đó. Thuốc có trong Yêu cầu pha mà không có trong Đã pha của cùng đơn thì bỏ dòng đó (Đã pha là
  chuẩn, đã online trên eHospital).

### Bản 0.9.1
- Sửa lỗi bản 0.9.0: lệnh `--check-worker` (và `--list-printers`) dừng với UnicodeEncodeError khi in tiếng Việt ra
  console Windows (cp1252). App đổi console sang UTF-8 khi chạy, chữ không in được thì thay bằng dấu ?, không dừng lệnh.

### Bản 0.9.0
- **Không bao giờ in dư nhãn** (anh Huy 23/12: in dư thì pha hai lần, mất thuốc). Rà lại toàn bộ đường in:
  - App chỉ in khi app web vừa trả lời rõ ràng: đơn có trên web, trạng thái **Đợi**, số lần in nhãn = 0, chưa có giờ
    in. Trả lời thiếu số lần in, thiếu trạng thái, giá trị lạ, mất mạng, hết thời gian, lỗi: không in.
  - Web ở trạng thái khác "Đợi" (Chuẩn bị, Đang pha, Hủy...): không in, ghi "Web không ở trạng thái Đợi".
  - Tra web hai lần: một lần cho cả lượt, rồi tra lại riêng từng đơn ngay trước khi in đơn đó. Ngay trước khi in
    cũng xét lại khoa có bật in tự động không và DS có bấm Tạm dừng không.
  - Máy in lỗi: chỉ tự thử lại khi chắc chắn chưa gửi gì xuống máy in (lỗi trước khi mở lệnh in của nhãn đầu tiên).
    Lỗi giữa chừng (hoặc đơn nhiều nhãn lỗi ở nhãn thứ hai trở đi): đơn thành "Chưa rõ đã in chưa", báo Telegram,
    không tự in lại.
  - Nút "In lại / Xét lại" đổi thành **Xét lại** và không dùng được cho đơn app đã in (cần thêm nhãn thì in trên web).
    Với đơn "Chưa rõ", app hỏi DS đã xem máy in và chắc chắn chưa có nhãn chưa.
  - 29 test mới cho từng trường hợp: trả lời lạ của web, web đã in, web đổi trạng thái, mất mạng ở lượt tra đầu hay
    lượt tra lại, khoa tắt (kể cả tắt giữa lượt), khoa lạ, tạm dừng giữa lượt, app tắt mở lại, chạy lại theo lịch,
    gửi lại cùng file, in xong nhưng báo web lỗi, lỗi máy in giữa chừng, đơn nhiều nhãn in dở, hai lượt chạy chồng.
  - **Giữ đơn trên worker** ngay trước khi in (`require_claim = true`, mặc định): `POST /label-holds` với holdId
    app tự tạo; app chỉ in khi worker trả 200, `allowed: true` và đúng holdId. Báo in cùng tên máy thì worker tự nhả;
    app nhả (`/label-holds/release`) khi chắc chắn chưa in gì. Worker chưa có bước giữ
    đơn (404), lỗi, trả lời lạ: không in. Yêu cầu phía worker: `docs/automation-labels/worker-claim.md` (đang làm trên
    worker bản thử). Nút in trên web cũng phải tôn trọng việc giữ đơn thì mới đóng hẳn rủi ro in hai nhãn.
- **Số ml cần rút** trên nhãn = hàm lượng (mg) / nồng độ (mg/ml) của danh mục pha thuốc (anh Huy 23/12). Khớp thuốc
  theo mã dược giống web (DMThuoc.MaThuoc -> DmphathuocId -> dmphathuoc), hàm lượng một lọ lấy ở danh mục (đơn vị g
  đổi ra mg), làm tròn một chữ số như web. Thuốc không có trong danh mục, danh mục không có nồng độ, hoặc các lọ trong
  một nhãn khác nồng độ: để trống ô ml, không đoán. Hàm lượng ở danh mục khác tên thuốc: không in tự động (in tay).
  Danh mục lấy qua worker (`GET /integrations/automation/drug-catalog`, anh chốt 23/12: đồng bộ trực tiếp với web), tải lại
  mỗi 10 phút, lưu bản gần nhất ở `data/danh-muc-pha-thuoc.json`. Bản lưu quá 24 giờ thì không dùng (ô ml để trống).
  Khung Máy in nhãn ghi danh mục lấy từ web lúc nào.
- Sửa lỗi bản 0.8: eHospital ghi hàm lượng Docetaxel EBEWE là "10mg/ml" (nồng độ), app hiểu nhầm là 10 mg một lọ.
  Giờ cột hàm lượng dạng "mg/ml" được bỏ qua và đọc ở tên thuốc (80mg/8ml -> 80 mg). Bản 0.8 chưa in thật lần nào.
- Lệnh kiểm tra worker không in gì: `BVUBphache-automation.exe --check-worker TEST-DON-20` đọc danh mục, tra đơn, xin
  giữ rồi nhả ngay đơn đó bằng khóa thật của app (dùng với đơn [TEST] trên bản thử).
- **Chỉ in đơn đã có trong file Đã pha** (1902), để nhãn có số lô và hạn dùng (anh Huy 23/12, `only_da_pha = true`).
  Đơn mới có trong Yêu cầu pha thì ghi "Chờ file Đã pha", không tra web, không giữ đơn. App vẫn chỉ in khi web còn "Đợi".
- In luôn khi có đơn, **không chờ nhập STT pha chế và dịch vụ** (anh Huy 23/12). Chưa nhập thì hai ô đó để trống trên
  nhãn và không gửi lên web. Khóa `require_stt`, `require_dich_vu` cũ trong config.toml không còn dùng.
- Khung **Máy in nhãn** ở đầu trang In nhãn: chọn máy in trong danh sách máy in Windows, trạng thái Windows báo (Sẵn
  sàng, Mất kết nối, Hết giấy, Kẹt giấy, Nắp mở, Tạm dừng trong Windows, hàng đợi kẹt...), số lệnh trong hàng đợi,
  nút **Bật in tự động / Tạm dừng in tự động**, **In thử**, **Hàng đợi in**, **Làm mới**. Lựa chọn lưu trong
  `data/settings.json` và được ưu tiên hơn `printer_name`, `enabled` trong config.toml.
- Máy in mất kết nối, hết giấy, kẹt giấy hoặc hàng đợi có từ 3 lệnh chưa xong: app chưa in (lệnh in vẫn vào hàng đợi
  Windows mà nhãn không ra, app sẽ tưởng đã in), ghi một dòng nhật ký, máy in sẵn sàng lại thì in tiếp. Windows không
  phải lúc nào cũng biết máy USB bị rút cáp hay hết giấy, tùy driver.

### Bản 0.8.0
- In nhãn tự động theo đơn thật (giai đoạn 4), theo flow anh Huy chốt 18/12: in bằng mẫu nhãn của app, tra app web
  ngay trước khi in, đơn web đã in nhãn thì bỏ qua, đơn chưa in thì in rồi báo worker là đã in từ app auto
  (`POST /integrations/automation/printed`, `source = "automation_app"`).
  - Trang mới **In nhãn**: đơn hôm nay, ô STT pha chế và Dịch vụ / BHYT (khoa dược nhập), xem trước nhãn, nút
    "In lại / Xét lại". Mặc định chờ nhập đủ STT và dịch vụ mới in (`require_stt`, `require_dich_vu`).
  - Chặn đơn có hai thuốc cùng hoạt chất khác biệt dược: không in, ghi "Bị chặn", nhờ worker báo Telegram
    (`label_blocked`, không có tên bệnh nhân). Cùng biệt dược khác hàm lượng vẫn in.
  - Chỉ in đơn của khoa đang bật "In tự động". Đơn nhiều thuốc có dung môi, đơn không đọc được hàm lượng: ghi
    "Cần in tay trên web". Liều trên nhãn là tổng hàm lượng các lọ; lô, hạn dùng lấy từ file Đã pha nếu có.
  - Sổ in nhãn (bảng `label_jobs`, `label_input` trong `data/don-pha-che.sqlite3`) giữ đơn đã in để không in lại,
    kể cả khi chưa báo được web (lượt sau báo lại). App tắt ngang lúc đang in thì đơn thành "Chưa rõ đã in chưa",
    không tự in lại. Máy in lỗi 3 lần thì dừng đơn đó và báo (`label_print_failed`).
  - `[label_printer] enabled = false` (mặc định, Q9BH1 đang để vậy): chỉ dựng nhãn để xem trước, không in, không
    tra, không báo web. Cấu hình mới: `require_stt`, `require_dich_vu`, `poll_seconds`, `agent_name`.
  - Worker staging đã nhận báo in từ app từ 18/12 (migration 0095, xem `docs/automation-labels/worker-api.md`):
    tăng số lần in, ghi nguồn in `automation_app`, chỉ điền STT/dịch vụ khi web còn trống. Production chưa đổi.

### Bản 0.7.3
- Trang Danh sách đơn có nhãn **✓ Có trên web** / **✗ Chưa có trên web**. Khi đang gửi thật, sau mỗi lượt gửi app
  hỏi app web (`POST /integrations/automation/orders/lookup`, chỉ đọc) các đơn của 3 ngày y lệnh gần nhất: mỗi
  5 phút, và ngay sau khi gửi có đơn mới. Kết quả lưu trong bảng `web_status` của `data/don-pha-che.sqlite3`.
  Khung chi tiết đơn có ô "Trên app web" (trạng thái trên web, số lần in nhãn). Thêm công tắc "Chỉ đơn chưa có
  trên web". Đầu trang ghi lần tra gần nhất, hoặc "Không tra được" nếu app web lỗi (việc gửi vẫn chạy).
  Cấu hình `[worker_import] lookup_web`, `lookup_minutes`, `lookup_days`. Log chỉ ghi số đếm, không ghi mã đơn.
- Cuộn trang Danh sách đơn mượt hơn (anh Huy thấy lag, khựng 18/12). Đo trên Windows với 325 đơn, 985 dòng
  thuốc (`tools/bench/scroll.py`, chạy trong workflow chụp ảnh): mỗi bước cuộn từ khoảng 70 ms còn khoảng 16 ms.
  - Cột Trạng thái vẽ trên một Canvas phủ lên các hàng đang thấy, thay vì mỗi hàng một Label riêng.
  - Nền bảng và tiêu đề cột tô một màu thay vì ảnh của Sun Valley (ảnh này bị vẽ lại ở mỗi bước cuộn).
  - Lăn chuột cuộn 3 dòng mỗi nấc ở mọi chỗ trong bảng (trước đây có chỗ 1 dòng, có chỗ 3 dòng).
  - Đang cuộn, bấm hoặc gõ phím trong bảng thì app chờ 2 giây mới nạp lại bảng khi có dữ liệu mới.
- Nhật ký dược sĩ dễ đọc hơn (anh Huy thấy còn kiểu dev sau lần chạy thử 18/12):
  - Cửa sổ trạng thái nhỏ chỉ hiện dòng tiến độ viết cho dược sĩ ("Đang gửi file Yêu cầu pha lên app web bản
    thử", "Bước 3/23: ...") và các mục Nhật ký, không còn dòng JSON `[gui-worker]`, job, mã HTTP.
  - Kết quả gửi tính theo đơn: "Gửi đơn lên app BVUBphache: Yêu cầu pha có 3 đơn mới (gửi lên app web bản thử)".
    Không còn "dòng đã có", "xem trang Kỹ thuật". Lượt không có gì mới (file không đổi, app web đã có file)
    không ghi Nhật ký nữa.
  - Lưu ý của app web viết thành lời (thuốc dược sĩ đã sửa tay, cùng thuốc khác liều, dòng lặp trong file).
  - "Lấy file Excel từ eHospital: đã lấy file Yêu cầu pha, Đã pha". Bỏ tên file khỏi Nhật ký Danh sách đơn. Lỗi
    phím tắt không còn mã lỗi Windows.
- Log dev ghi "Đã bấm Save kiểu ..." ở mức INFO.

### Bản 0.7.2 (nhánh feature/bam-save-chac)
- Bấm nút Save trong hộp lưu file của eHospital chắc hơn. Trước đây app bấm chuột thật vào nút, nên trượt khi hộp
  nằm lệch khỏi màn hình (Q9BH1 ngày 18/12 tự hạ xuống 1024x768, mọi lần bấm Save đều không ăn). Giờ app bấm qua
  UI Automation trước (không cần chuột), hộp chưa đóng thì mới bấm chuột, cuối cùng bấm Enter. Log dev ghi vị trí
  hộp Save và cách bấm đã dùng.

### Bản 0.7.1 (nhánh feature/khong-gui-lap)
- Không gửi lại file có cùng dữ liệu với file đã gửi. eHospital mỗi lần xuất lại đổi phần đầu báo cáo (giờ in), nên
  bản 0.7.0 coi là file mới và gửi lại file Đã pha mỗi 5 phút (worker trả "đã import file này rồi", không trùng
  nhưng tốn đường truyền). Giờ app so dữ liệu các dòng, giống thì chuyển file vào `exports/da-gui/`, ghi sự kiện
  `khong_doi`. Máy lên từ 0.7.0 sẽ gửi lại một lần đầu để nhớ dữ liệu đã gửi.
- Danh sách đơn: ô "Ngày y lệnh" đi theo ngày mới nhất khi có ngày mới (trước đây giữ mãi ngày lúc mở app), trừ khi
  người dùng đã chọn một ngày cũ hơn. Danh sách ngày không còn tự đóng khi kho đơn đọc file mới lúc đang mở.

### Bản 0.7 (nhánh feature/bao-don-worker)
- Kiểm tra số lượng trước khi gửi lên app web: trong một đơn có hai dòng thuốc giống hệt nhau (app web chỉ giữ một
  dòng) hoặc cùng mã thuốc, cùng số lô mà khác liều (dòng sau đè dòng trước). Gặp thì **không gửi file đó**, ghi
  Nhật ký (bước "kiểm tra số lượng trước khi gửi", cách xử lý), ghi lịch sử gửi trạng thái `chan`, nhờ worker báo
  Telegram (`/integrations/automation/alerts`). Cùng file đó không báo lại lần hai. Tắt bằng
  `block_quantity_issues = false` trong `[worker_import]`. Chạy thử chỉ ghi cảnh báo, không chặn.
- Danh sách đơn: nhãn trạng thái có màu giống chú thích (trước đây Windows vẽ biểu tượng màu đen), cột
  "Trạng thái" nằm cuối bảng bên phải, tự giãn vừa nhãn dài nhất, hai cột tên và khoa chia phần còn lại; thêm nhãn "⚠ Số lượng" và ô lọc "Chỉ đơn cần xem lại (trường trống, số lượng)".
  Dòng thuốc chỉ hiện trạng thái gửi khi khác với đơn. "Gửi?" đổi thành "Đã gửi" (file gửi bằng bản cũ, chưa rõ
  gửi lên máy chủ nào). Dùng thư viện Pillow (giấy phép HPND, miễn phí) để vẽ nhãn.
- Không bao giờ gửi file cũ hơn file đã gửi gần nhất (máy đã nâng cấp thì lấy giờ file trong `exports/da-gui/`).
  Trước đây bật chạy theo lịch thì các file cũ còn trong `exports/` sẽ gửi đè số liệu mới hơn.
- Chạy thử không còn làm bản gửi thật bỏ qua file đó ("đã xử lý").
- Cảnh báo worker trả về (`warnings`) hiện số lượng trong kết quả, ghi sự kiện `worker_canh_bao`.
- Nút "Chạy ngay" đổi thành "✓ Đã nhận" 2,5 giây sau khi bấm, để biết app đã nhận lệnh.

### Thêm
- Phím tắt **Ctrl+Alt+E** bật/tắt tự xuất Excel từ eHospital, bấm được cả khi đang ở eHospital (phím tắt toàn
  máy của Windows). Tắt lúc đang xuất dở thì app dừng sau bước đang làm. Có thông báo góc màn hình, ghi Nhật ký.
  Đổi phím bằng `hotkey_export` trong mục `[app]`, `""` là tắt phím tắt.
- Cửa sổ nhỏ thêm dòng cuối hiện phím tắt và trạng thái tự xuất Excel (ĐANG BẬT / ĐANG TẮT), thanh chạy khi app
  đang thao tác, viền màu theo trạng thái, hiện "Đã BẬT/TẮT tự xuất Excel" 5 giây khi bấm phím.
- Giao diện mới: thanh bên màu tối, mỗi trang một màu và biểu tượng, thẻ chức năng có màu riêng, ô số liệu có
  biểu tượng, nhãn trạng thái nhấp nháy khi đang chạy, hiệu ứng chuyển trang, rê chuột và đếm số, thông báo góc
  màn hình.
- Danh sách đơn và Thuốc pha chế: mỗi giá trị một cột trên một hàng ngang, không xuống dòng; dòng đơn tô màu,
  dòng có trường trống tô vàng; chi tiết đơn hiện thành các ô nhỏ và bảng đủ cột của file Excel.
- Trang **Danh sách đơn pha chế**: các đơn app đã đọc từ file Yêu cầu pha và Đã pha, mỗi đơn một dòng (mã đơn, tên
  bệnh nhân, mã BN, khoa, ngày y lệnh, trạng thái), dòng phụ là từng thuốc và thông tin. Lọc theo ngày y lệnh, khoa,
  ô tìm, "chỉ đơn có trường trống". Bấm một dòng xem đủ mọi cột của file Excel. Biểu tượng có trong file Yêu cầu /
  Đã pha, đã gửi lên app web (bản thật hay bản thử), chưa gửi, app web tạo đơn mới, có trường trống; in nhãn hiện
  "chưa có". Trường trống hoặc ngày đọc không được ghi vào Nhật ký (chỉ số dòng) và log kỹ thuật (số dòng Excel).
- Trang **Thuốc pha chế**: gom theo mã dược, mỗi thuốc một dòng (số đơn, tổng số lượng yêu cầu và đã pha, số lô,
  ngày gần nhất), chi tiết từng lô và số đơn theo khoa.
- Kho đơn `data/don-pha-che.sqlite3`: tự đọc file mới trong `exports/` và `exports/da-gui/` mỗi 60 giây, kể cả khi
  tạm dừng; lần đầu đọc file mới nhất của mỗi ngày đã có.
- Lịch sử gửi `data/import-history.jsonl` ghi thêm máy chủ worker (`worker`) để phân biệt bản thật và bản thử.
- Giao diện mới kiểu Windows 11: theme Sun Valley (thư viện `sv-ttk`, giấy phép MIT), sidebar bên trái với các
  trang Tổng quan, Nhật ký, Cài đặt và Kỹ thuật (dành cho người phát triển). Không có `sv-ttk` thì app vẫn chạy
  với theme có sẵn của Windows.
- Trang Cài đặt, mục đầu tiên là in nhãn tự động theo khoa: mỗi khoa một công tắc, bật thì app tự in nhãn khi có
  đơn mới của khoa đó (phần in thật làm ở giai đoạn 4), tắt thì DS tự in trên app web. Danh sách khoa app tự lấy
  từ cột Khoa trong file eHospital mỗi lần đọc file, có nút "Quét khoa từ file eHospital", thêm tay được.
  Khoa mới mặc định tắt (có công tắc "khoa mới tự bật"). Lưu ở `data/settings.json`, giữ nguyên khi mở lại app
  hay giải nén bản mới đè lên.
- Nhật ký cho dược sĩ: lời dễ đọc, mỗi lỗi ghi bước nào lỗi và cách xử lý, file riêng `logs/nhat-ky-<ngày>.log`.
  Log kỹ thuật giữ ở `logs/app-<ngày>.log` và trang Kỹ thuật.
- Lệnh `--ui-smoke-test` mở màn hình, đi qua từng trang rồi tự tắt; GitHub Actions chạy lệnh này trên file .exe.
- Cấu hình máy in nhãn `[label_printer]`: tên máy in, tên khổ giấy trong driver, kích thước nhãn, lề, dịch lệch,
  phông chữ, số bản. Máy Q9BH1 dùng "SATO WS408 SZPL", khổ "LabelPhaChe" 77.5 x 100.1 mm, 203 dpi.
- In qua driver Windows (GDI, pywin32 có sẵn theo pywinauto), chọn khổ giấy theo tên, chữ tiếng Việt có dấu.
- Lệnh `--list-printers` (liệt kê máy in và khổ giấy) và `--print-test-label` (in một nhãn mẫu có khung và
  vạch thước 10 mm để đo, không có dữ liệu bệnh nhân), `--printer "Tên"` để thử máy khác.
- Mẫu nhãn pha chế theo nhãn đang dùng ở phòng pha chế: đầu nhãn "PHÒNG PHA CHẾ", số và loại, mã vạch Code 128
  của mã đơn; khoa, ngày pha; họ tên, mã BN, năm sinh; thuốc sử dụng và liều; thành phần pha chế (lô, hạn dùng);
  lưu ý quan trọng và HSD. Phông mặc định Consolas. `--print-test-label` giờ in mẫu này với dữ liệu giả ghi rõ
  "NHÃN IN THỬ"; nhãn đo cũ có khung và vạch thước chuyển sang `--print-test-label --calibration`.

## [0.2.1] - 2026-12-16

### Thêm
- Log chi tiết phần gửi lên worker, chuẩn bị cho báo Telegram: mỗi lần gọi worker ghi mã HTTP, thời gian,
  dung lượng gửi/nhận; mỗi file ghi các bước đọc file, gửi, worker nhận, trạng thái job, xong / lỗi / còn xử lý,
  kèm số đếm kết quả của worker và số đơn mới. Mỗi sự kiện có mức `info`, `canh_bao` hoặc `loi`, ghi vừa vào log
  ngày vừa vào `data/worker-upload-log.jsonl` (một dòng JSON, tự xoay vòng khi quá 5 MB).
  Không ghi agent key, tên bệnh nhân hay mã đơn; lượt rảnh (không có file mới) không ghi gì.

## [0.2.0] - 2026-12-16

### Thêm
- Chức năng 2 "Tự import lên worker": sau mỗi lần xuất, đọc file Yêu cầu pha / Đã pha mới nhất và gửi lên
  worker BVUBphache bằng agent key. Worker tự bỏ dòng đã có. Ghi lịch sử vào `data/import-history.jsonl`
  (chỉ tên file, số dòng, mã đơn mới), file đã gửi chuyển vào `exports/da-gui/<ngày>/`.
- Đọc file y như trang Nhập liệu Excel (bộ đọc tham chiếu, khớp vector của trang web): tên thuốc, khóa từng dòng,
  khóa cả file, lô gom theo đơn. App gửi và DS import tay cùng một file thì worker nhận ra, không tạo trùng.
- Hai chế độ: `dry_run` (chạy thử, chỉ đọc file và ghi log) và `send` (gửi thật). Mặc định tắt và chạy thử.
- Cần thêm thư viện `openpyxl`.
- Đọc agent key từ `data/agent_key.txt` chịu được BOM, dấu nháy, lỡ chép cả `EHOSPITAL_AGENT_KEY=`.
- Đã chạy thử trên máy Q9BH1 với worker bản thử (staging): 414 dòng Yêu cầu pha và 513 dòng Đã pha nhận đủ,
  gửi lại lần hai worker báo đã nhập, không tạo trùng.

## [0.1.2] - 2026-12-16

### Thêm
- Cửa sổ trạng thái nhỏ nằm trên cùng, mặc định ở góc trên phải dưới thanh tab eHospital (chỗ app không bấm).
  Mặc định chỉ hiện khi app đang thao tác: đang chạy gì, 4 dòng bước gần nhất, đồng hồ từng giây; chạy xong
  hiện "XONG lúc ... - OK / có lỗi" thêm 15 giây rồi ẩn. Chuột bấm xuyên qua được, không lấy focus.
  Cấu hình `status_window` (góc hoặc "off") và `status_window_only_running` trong `[app]`.
- Khi tự đóng hộp thoại kẹt, log ghi rõ tiêu đề và nội dung hộp đó.
- Bước có thể ghi `note = "..."` để đặt tên dễ hiểu, hiện trong cửa sổ trạng thái và log
  (log ghi dạng `Bước 3/18: ...`). Log ghi thêm đang xuất báo cáo nào, lần thứ mấy.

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
