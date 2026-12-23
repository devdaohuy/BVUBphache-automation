# Nhãn web cho app tự động (đề xuất cho worker, bản app 0.9.3)

Anh Huy (23/12/2026): đơn pha chế có 2 nhãn (nhiều thuốc kèm dung môi) phải in được, và nhãn phải có phần
"Lưu ý quan trọng" giống nhãn web. App không tự đoán dung môi nào đi với thuốc nào: web đã có cách ghép
(`aggregateLabels` trong `src/services/donPhaCheLabelGrouping.js`: LabelGroup, PreferredVehicleKey, VehicleCatalog,
DungDichPhaLong). App chỉ in theo đúng cách web ghép.

Chỉ làm trên staging. Không có tên bệnh nhân trong trả lời.

## 1. Danh mục pha thuốc: thêm 4 trường

`GET /integrations/automation/drug-catalog`, mỗi item thêm:

| Trường | Lấy từ dmphathuoc |
|---|---|
| `thongTinNhan` | `ThongTinNhan` (nhãn web in dòng `[!]...`) |
| `hienThiThongTinNhan` | `HienThiThongTinNhan` (0 = không in dòng `[!]`) |
| `baoQuanSauPhaChe` | `BaoQuanSauPhaChe` (nhãn web in dòng `[*]...`) |
| `hienThiBaoQuanSauPhaChe` | `HienThiBaoQuanSauPhaChe` (0 = không in dòng `[*]`) |

App chưa nhận được các trường này thì phần Lưu ý để trống như trước.

## 2. Nhãn web của một đơn

`POST /integrations/automation/order-labels`, thân `{"maDon": "..."}` (POST để mã đơn không nằm trên đường dẫn
trong log). Xác thực như các đường automation khác.

Trả lời 200:

```json
{
  "ok": true,
  "maDon": "9912160007",
  "labels": [
    {
      "labelIndex": 1,
      "actives": [{"maThuoc": "4.101"}],
      "vehicle": {"maThuoc": "4.103"},
      "additives": [],
      "decisionMode": "score",
      "warnings": []
    }
  ]
}
```

- Một phần tử `labels` cho mỗi nhãn web, đúng thứ tự web in (sau khi sắp theo IsMainDrug, MainPriority).
- `actives[].maThuoc`: mã dược (DMThuoc.MaThuoc) của các dòng DonPhaCheChiTiet là thuốc chính trên nhãn.
- `vehicle.maThuoc`: mã dược của dung môi web đã chọn cho nhãn (mỗi nhãn một chai/túi), `null` nếu chưa chọn.
- `additives[].maThuoc`: thuốc thêm (Loai = Additive) nếu có.
- `decisionMode`, `warnings`: giữ nguyên như `aggregateLabels` trả.
- Đơn không có trên web: 404 `{"ok": false, "reason": "not_found"}`.

App in nhãn web chỉ khi mọi nhãn có `decisionMode` là `auto` hoặc `score`, `warnings` rỗng, có dung môi, mỗi thuốc
chính của đơn nằm trên đúng một nhãn và số chai/túi web dùng không quá số trong đơn. Không thì đơn vẫn để DS in tay.
App tra lại mỗi 5 phút cho đơn còn chờ. Giữ đơn (label-holds) và báo đã in (`labelCount` = số nhãn) không đổi.

## Đối chiếu với worker staging (23/12, commit a2a9935)

- Danh mục trả `thongTinNhan`, `baoQuanSauPhaChe` và hai cờ `hienThi...` dạng true/false (trống coi là bật như
  aggregateLabels). App bỏ dòng có cờ false.
- `order-labels` trả đúng `labels[].actives[].maThuoc`, `vehicle.maThuoc` (kèm tenThuoc, soLuong, donViTinh, soLo,
  hanDung, volumeMl), `additives`, `decisionMode`, `warnings`; thêm `warnings` và `unmatched` cấp đơn. Cảnh báo cấp
  đơn đã gộp vào từng nhãn: `DrugNotInCatalog` (thuốc chưa nối danh mục), `UnusedVehicle` (dung môi không lên nhãn
  nào), `DoseReview` (đơn chờ chỉnh liều). 404 khi không có đơn, 503 khi chưa đọc được.
- Theo phiên Mac: app giữ đơn trước rồi mới hỏi order-labels để in (app 0.9.3 hỏi lại ngay sau khi giữ đơn, không in
  theo bản tra cũ); chỉ in khi mọi nhãn đều đạt; không có nhãn thì không in; không in thì nhả giữ.
