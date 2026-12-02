import csv
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO, StringIO
import re
from typing import Dict, List, Optional, Tuple
from openpyxl import load_workbook
from ...core.exceptions import BadRequestException

DATE_AR_RE = re.compile(r"^(\d{1,2})[\/\-](\d{1,2})[\/\-](\d{2,4})$")
DATE_ISO_RE = re.compile(r"^(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})$")


@dataclass
class ParsedCalendarEntry:
    row_index: int
    producto: str
    ente: str
    titulo: str
    descripcion: str
    fecha_target_iso: Optional[str]
    fecha_cobro_display: Optional[str]
    fecha_impacto_display: Optional[str]
    fecha_tope_display: Optional[str]
    error: Optional[str] = None


def normalize_cell_value(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%d/%m/%Y")
    if isinstance(val, date):
        return val.strftime("%d/%m/%Y")
    return str(val).strip()


def parse_flexible_date(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Convierte fechas en formato DD/MM/YYYY, D/M/YYYY, DD-MM-YYYY o YYYY-MM-DD
    en una tupla (iso_yyyy_mm_dd, display_dd_mm_yyyy).
    """
    clean = str(raw or "").strip()
    if not clean:
        return None, None

    if " " in clean:
        clean = clean.split(" ")[0]

    iso_match = DATE_ISO_RE.match(clean)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        try:
            dt = date(y, m, d)
            return dt.isoformat(), dt.strftime("%d/%m/%Y")
        except ValueError:
            return None, None

    ar_match = DATE_AR_RE.match(clean)
    if ar_match:
        d, m, y = int(ar_match.group(1)), int(ar_match.group(2)), int(ar_match.group(3))
        if y < 100:
            y += 2000
        try:
            dt = date(y, m, d)
            return dt.isoformat(), dt.strftime("%d/%m/%Y")
        except ValueError:
            return None, None

    return None, None


def parse_spreadsheet_bytes(data: bytes, filename: str) -> List[List[str]]:
    lower_name = (filename or "").lower()
    if lower_name.endswith(".xlsx") or lower_name.endswith(".xlsm"):
        return _parse_xlsx_bytes(data)
    if lower_name.endswith(".csv") or lower_name.endswith(".tsv") or lower_name.endswith(".txt"):
        text = _decode_bytes(data)
        return parse_pasted_text(text)
    raise BadRequestException(
        "Formato no soportado. Subí un archivo .xlsx, .csv o .tsv (o pegá la tabla directo desde Excel)."
    )


def _decode_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _parse_xlsx_bytes(data: bytes) -> List[List[str]]:
    try:
        wb = load_workbook(filename=BytesIO(data), data_only=True)
    except Exception as exc:
        raise BadRequestException(f"No se pudo leer el archivo Excel (.xlsx): {exc}")

    ws = wb.active
    if ws is None:
        return []

    # Resolver celdas combinadas (ej. columna 'producto' combinada verticalmente)
    merged_values: Dict[Tuple[int, int], object] = {}
    for merged_range in ws.merged_cells.ranges:
        top_left = ws.cell(row=merged_range.min_row, column=merged_range.min_col).value
        for r in range(merged_range.min_row, merged_range.max_row + 1):
            for c in range(merged_range.min_col, merged_range.max_col + 1):
                merged_values[(r, c)] = top_left

    rows: List[List[str]] = []
    max_row = min(ws.max_row or 0, 1000)
    max_col = min(ws.max_column or 0, 30)
    for r in range(1, max_row + 1):
        row_vals: List[str] = []
        for c in range(1, max_col + 1):
            raw_val = merged_values.get((r, c), ws.cell(row=r, column=c).value)
            row_vals.append(normalize_cell_value(raw_val))
        if any(cell != "" for cell in row_vals):
            rows.append(row_vals)
    wb.close()
    return rows


def parse_pasted_text(text: str) -> List[List[str]]:
    raw_lines = [line for line in (text or "").splitlines() if line.strip()]
    if not raw_lines:
        return []

    sample = "\n".join(raw_lines[:10])
    delimiter = "\t" if "\t" in sample else (";" if ";" in sample else ",")
    reader = csv.reader(StringIO("\n".join(raw_lines)), delimiter=delimiter)
    rows: List[List[str]] = []
    for row in reader:
        cleaned = [cell.strip() for cell in row]
        if any(cell != "" for cell in cleaned):
            rows.append(cleaned)
    return rows


def _detect_header_mapping(first_row: List[str]) -> Optional[Dict[str, int]]:
    normalized = [c.strip().lower() for c in first_row]
    mapping: Dict[str, int] = {}

    for idx, col in enumerate(normalized):
        if not col:
            continue
        if "producto" in col or "grupo" in col:
            mapping.setdefault("producto", idx)
        elif (
            "ente" in col
            or "digito" in col
            or "dígito" in col
            or "evento" in col
            or "titulo" in col
            or "título" in col
        ):
            mapping.setdefault("ente", idx)
        elif "tope" in col or "present" in col:
            mapping.setdefault("tope", idx)
        elif "impacto" in col:
            mapping.setdefault("impacto", idx)
        elif "cobro" in col:
            mapping.setdefault("cobro", idx)
        elif "nota" in col or "detalle" in col or "desc" in col:
            mapping.setdefault("notas", idx)
        elif "fecha" in col:
            mapping.setdefault("fecha_generica", idx)

    if mapping:
        return mapping
    return None


def _get_col(row: List[str], idx: Optional[int]) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx].strip()


def extract_calendar_entries(
    raw_rows: List[List[str]],
    date_column: str = "tope",
) -> List[ParsedCalendarEntry]:
    if not raw_rows:
        return []

    header_map = _detect_header_mapping(raw_rows[0])
    data_rows = raw_rows[1:] if header_map is not None else raw_rows

    if header_map is None:
        sample_width = max(len(r) for r in data_rows) if data_rows else 0
        if sample_width >= 5:
            header_map = {"producto": 0, "ente": 1, "cobro": 2, "impacto": 3, "tope": 4}
        elif sample_width >= 2:
            first_c0_iso, _ = parse_flexible_date(data_rows[0][0])
            first_c1_iso, _ = parse_flexible_date(data_rows[0][1])
            if first_c0_iso:
                header_map = {"fecha_generica": 0, "ente": 1, "notas": 2 if sample_width >= 3 else -1}
            elif first_c1_iso:
                header_map = {"ente": 0, "fecha_generica": 1, "notas": 2 if sample_width >= 3 else -1}
            else:
                header_map = {"producto": 0, "ente": 1, "notas": 2 if sample_width >= 3 else -1}
        else:
            header_map = {"ente": 0}

    entries: List[ParsedCalendarEntry] = []
    last_producto = ""

    for i, row in enumerate(data_rows, start=1):
        producto_raw = _get_col(row, header_map.get("producto"))
        if producto_raw:
            last_producto = producto_raw
        producto = producto_raw or last_producto

        ente = _get_col(row, header_map.get("ente"))
        extra_nota = _get_col(row, header_map.get("notas"))

        cobro_raw = _get_col(row, header_map.get("cobro"))
        impacto_raw = _get_col(row, header_map.get("impacto"))
        tope_raw = _get_col(row, header_map.get("tope"))
        generic_raw = _get_col(row, header_map.get("fecha_generica"))

        cobro_iso, cobro_disp = parse_flexible_date(cobro_raw)
        impacto_iso, impacto_disp = parse_flexible_date(impacto_raw)
        tope_iso, tope_disp = parse_flexible_date(tope_raw)
        generic_iso, _ = parse_flexible_date(generic_raw)

        if date_column == "cobro":
            target_iso = cobro_iso or tope_iso or generic_iso
        elif date_column == "impacto":
            target_iso = impacto_iso or tope_iso or generic_iso
        else:
            target_iso = tope_iso or generic_iso or impacto_iso or cobro_iso

        if producto and ente:
            titulo = f"{producto} · {ente}"
        else:
            titulo = ente or producto or f"Fila {i}"

        notes_parts: List[str] = []
        if cobro_disp:
            notes_parts.append(f"Cobro: {cobro_disp}")
        if impacto_disp:
            notes_parts.append(f"Impacto: {impacto_disp}")
        if tope_disp and date_column != "tope":
            notes_parts.append(f"Tope: {tope_disp}")
        if extra_nota:
            notes_parts.append(extra_nota)

        error_msg: Optional[str] = None
        if not target_iso:
            error_msg = "No se encontró una fecha válida en la fila."
        elif len(titulo.strip()) < 2:
            error_msg = "El título resultante es demasiado corto."

        entries.append(
            ParsedCalendarEntry(
                row_index=i,
                producto=producto,
                ente=ente,
                titulo=titulo[:150],
                descripcion=" · ".join(notes_parts)[:2000],
                fecha_target_iso=target_iso,
                fecha_cobro_display=cobro_disp or (cobro_raw or None),
                fecha_impacto_display=impacto_disp or (impacto_raw or None),
                fecha_tope_display=tope_disp or (tope_raw or None),
                error=error_msg,
            )
        )

    return entries
