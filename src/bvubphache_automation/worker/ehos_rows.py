"""Đọc file Excel eHospital thành gói gửi lên worker, GIỐNG HỆT trang Nhập liệu Excel.

Worker không tự đọc Excel: trang web đọc file, tính "rowKey" (khóa từng dòng) và "contentHash" (khóa cả file),
worker bỏ dòng có rowKey đã nhập và trả "duplicate" khi contentHash đã nhập. App phải đọc y như trang web thì
import tự động và import tay mới nhận ra nhau. Toàn bộ cách đọc nằm ở fe_parser.py (bản Python đã đối chiếu
với code trang web); file này chỉ gói lại cho chức năng tự import và tóm tắt để ghi log.

Đặc tả: docs/automation-import/README.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import fe_parser

# Đã đối chiếu với trang web qua hai bộ vector (tests/test_fe_parser.py). Chế độ gửi thật vẫn cần mode = "send".
SPEC_VERIFIED = True

FORMATS = ("YEU_CAU_PHA", "DA_PHA")
MAX_LOT_CHARS = 1_000_000  # giới hạn của worker
MAX_LOTS = 400
MAX_ROWS = 5000


class ExcelReadError(Exception):
    """File không đọc được hoặc không đúng mẫu báo cáo eHospital."""


@dataclass
class ParsedFile:
    format: str
    file_name: str
    content_hash: str
    rows: list[dict[str, Any]]
    header_row: int
    columns: dict[str, str]  # khóa thô -> tên cột trên file
    raw_count: int = 0
    invalid_rows: list[dict[str, Any]] = field(default_factory=list)  # {rawIndex, reason}
    duplicate_rows: list[dict[str, Any]] = field(default_factory=list)  # {rawIndex, rowKey}

    @property
    def skipped_rows(self) -> int:
        return len(self.invalid_rows) + len(self.duplicate_rows)

    def summary(self) -> dict[str, Any]:
        """Tóm tắt để ghi log: chỉ tên cột, số đếm, số dòng Excel; không có dữ liệu bệnh nhân."""
        reasons: dict[str, int] = {}
        for item in self.invalid_rows:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        return {
            "format": self.format,
            "file": self.file_name,
            "header_row": self.header_row,
            "raw_rows": self.raw_count,
            "rows": len(self.rows),
            "invalid": reasons,
            "invalid_excel_rows": [item["rawIndex"] for item in self.invalid_rows][:50],
            "duplicate_excel_rows": [item["rawIndex"] for item in self.duplicate_rows][:50],
            "columns": self.columns,
            "content_hash": self.content_hash,
        }


def parse_export(path: Path, fmt: str) -> ParsedFile:
    """Đọc một file xuất. fmt là loại file cấu hình cho màn hình đó; file phải đúng loại."""
    if fmt not in FORMATS:
        raise ExcelReadError(f"loại file không hỗ trợ: {fmt}")
    try:
        grid = fe_parser.read_grid(path)
        detected = fe_parser.detect_format(grid)
        if detected != fmt:
            raise ExcelReadError(f"file là loại {detected}, màn hình này cấu hình {fmt}")
        parsed = fe_parser.parse_file(path)
    except ExcelReadError:
        raise
    except ImportError as exc:  # pragma: no cover - thư viện có sẵn trong bản .exe
        raise ExcelReadError("thiếu thư viện openpyxl") from exc
    except ValueError as exc:
        raise ExcelReadError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - openpyxl ném nhiều loại lỗi khi file hỏng
        raise ExcelReadError(f"không mở được file Excel ({exc})") from exc
    columns = {
        key: fe_parser.js_trim(fe_parser.header_text(grid.get((fe_parser.HEADER_ROW, col))))
        for key, col in parsed["headerMap"].items()
    }
    rows = parsed["rows"]
    return ParsedFile(
        format=fmt,
        file_name=path.name,
        content_hash=fe_parser.content_hash(rows, fmt) if rows else "",
        rows=rows,
        header_row=fe_parser.HEADER_ROW,
        columns=columns,
        raw_count=parsed["rawCount"],
        invalid_rows=parsed["invalidRows"],
        duplicate_rows=parsed["duplicateRows"],
    )


def build_payload(parsed: ParsedFile, file_name: str | None = None) -> dict[str, Any]:
    """Body gửi POST /integrations/automation/import-jobs, giống body trang web gửi /import-jobs."""
    if not parsed.rows:
        raise ExcelReadError("file không có dòng hợp lệ nào")
    if len(parsed.rows) > MAX_ROWS:
        raise ExcelReadError(f"file có {len(parsed.rows)} dòng, vượt giới hạn {MAX_ROWS} dòng của worker")
    lots = [fe_parser.json_compact(lot) for lot in fe_parser.build_lots(parsed.rows)]
    if len(lots) > MAX_LOTS:
        raise ExcelReadError(f"chia ra {len(lots)} lô, vượt giới hạn {MAX_LOTS}")
    if any(len(lot) > MAX_LOT_CHARS for lot in lots):
        raise ExcelReadError("có lô vượt giới hạn 1.000.000 ký tự của worker")
    return {
        "meta": {
            "fileName": file_name or parsed.file_name,
            "format": parsed.format,
            "totalRows": len(parsed.rows),
            "contentHash": parsed.content_hash,
        },
        "lots": lots,
    }
