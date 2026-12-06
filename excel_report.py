"""검수보고서를 엑셀(.xlsx)로 만든다.

금액은 값이 아니라 수식으로 넣어, 표에서 수량이나 단가를 고치면
공급가액·부가세액·총액과 합계가 그대로 다시 계산되게 한다.
"""
import os

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADERS = ['No.', '입고일자', '품목', 'Packing', '수량', '단가',
           '공급가액', '부가세액', '총액', '사진']
# 화면에서 보기 좋은 열 너비 (엑셀 문자 단위)
WIDTHS = [5, 12, 38, 10, 7, 12, 13, 12, 13, 30]

HEAD_FILL = PatternFill('solid', fgColor='F2F4F6')
TOTAL_FILL = PatternFill('solid', fgColor='E8F1FE')
LINE = Side(style='thin', color='D1D6DB')
BORDER = Border(left=LINE, right=LINE, top=LINE, bottom=LINE)

FONT = '맑은 고딕'
MONEY = '#,##0'

PHOTO_HEIGHT_CM = 5.0
PX_PER_CM = 37.8            # 96dpi 기준
PT_PER_CM = 28.35


def _cell(ws, row, col, value, *, align='center', bold=False, size=10,
          fill=None, number_format=None, wrap=False):
    c = ws.cell(row=row, column=col, value=value)
    c.font = Font(name=FONT, size=size, bold=bold)
    c.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap)
    c.border = BORDER
    if fill:
        c.fill = fill
    if number_format:
        c.number_format = number_format
    return c


def create_excel_report(month, supplier, rows, output_path, photo_base_dir=None,
                        inspector_name='', signature_path=None):
    """업체별 월간 검수보고서(.xlsx) 생성

    rows: date/name/packing/quantity/unit_price/photos 를 담은 품목 목록
    """
    wb = Workbook()
    ws = wb.active
    ws.title = f'{month} {supplier}'[:31]          # 시트 이름 길이 제한

    for i, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    last_col = len(HEADERS)
    year, mon = month.split('-')

    # ── 제목 ──
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    title = ws.cell(row=1, column=1, value='검 수 보 고 서')
    title.font = Font(name=FONT, size=18, bold=True)
    title.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 34

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last_col)
    sub = ws.cell(row=2, column=1, value=f'{year}년 {int(mon)}월   ·   {supplier}')
    sub.font = Font(name=FONT, size=11, color='4E5968')
    sub.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 22

    # ── 머리글 ──
    head_row = 4
    for i, name in enumerate(HEADERS, start=1):
        _cell(ws, head_row, i, name, bold=True, fill=HEAD_FILL)
    ws.row_dimensions[head_row].height = 24

    # ── 품목 ──
    first = head_row + 1
    for n, item in enumerate(rows):
        r = first + n
        _cell(ws, r, 1, n + 1)
        _cell(ws, r, 2, item.get('date', ''))
        _cell(ws, r, 3, item.get('name', ''), align='left', wrap=True)
        _cell(ws, r, 4, item.get('packing', ''))
        _cell(ws, r, 5, int(item.get('quantity') or 0))
        _cell(ws, r, 6, int(item.get('unit_price') or 0), align='right', number_format=MONEY)
        # 금액은 수식 — 수량·단가를 고치면 따라 바뀐다
        _cell(ws, r, 7, f'=E{r}*F{r}', align='right', number_format=MONEY)
        _cell(ws, r, 8, f'=ROUND(G{r}*0.1,0)', align='right', number_format=MONEY)
        _cell(ws, r, 9, f'=G{r}+H{r}', align='right', number_format=MONEY, bold=True)
        _cell(ws, r, 10, '')

        photos = item.get('photos') or []
        if photos and photo_base_dir:
            _put_photo(ws, r, os.path.join(photo_base_dir, photos[0]['filename']))
        else:
            ws.row_dimensions[r].height = 22

    last = first + len(rows) - 1 if rows else first

    # ── 합계 ──
    total_row = last + 1
    ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=6)
    _cell(ws, total_row, 1, f'합 계  ({len(rows)}건)', bold=True, fill=TOTAL_FILL)
    for col in (2, 3, 4, 5, 6):
        ws.cell(row=total_row, column=col).border = BORDER
        ws.cell(row=total_row, column=col).fill = TOTAL_FILL
    for col in (7, 8, 9):
        letter = get_column_letter(col)
        _cell(ws, total_row, col, f'=SUM({letter}{first}:{letter}{last})',
              align='right', bold=True, fill=TOTAL_FILL, number_format=MONEY)
    _cell(ws, total_row, 10, '', fill=TOTAL_FILL)
    ws.row_dimensions[total_row].height = 24

    # ── 검수자 ──
    sign_row = total_row + 2
    label = f'검수자 : {inspector_name}' if inspector_name else '검수자 :'
    ws.merge_cells(start_row=sign_row, start_column=7, end_row=sign_row, end_column=9)
    c = ws.cell(row=sign_row, column=7, value=label)
    c.font = Font(name=FONT, size=11)
    c.alignment = Alignment(horizontal='right', vertical='center')

    # '(인)' 글자는 서명 유무와 상관없이 항상 찍어 두고, 서명 그림이 있으면
    # 그 위에 겹쳐 그려서 도장 위에 직접 서명한 것처럼 보이게 한다.
    d = ws.cell(row=sign_row, column=10, value='(인)')
    d.font = Font(name=FONT, size=11)
    d.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[sign_row].height = 24

    if signature_path and os.path.exists(signature_path):
        _put_image(ws, signature_path, f'J{sign_row}', height_cm=1.4,
                   max_width_cm=_PHOTO_COL_MAX_WIDTH_CM)
        ws.row_dimensions[sign_row].height = max(
            ws.row_dimensions[sign_row].height, 1.4 * PT_PER_CM)

    # 인쇄: 가로 방향, 폭 한 장에 맞춤
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f'{head_row}:{head_row}'
    ws.freeze_panes = ws.cell(row=first, column=1)

    wb.save(output_path)
    return output_path


def _col_width_px(width_units):
    """엑셀 열 너비(문자 단위)를 대략적인 픽셀로 바꾼다 (Calibri 11 기준 근사값)."""
    return width_units * 7 + 5


# '사진' 열(J열) 너비를 넘지 않는 최대 폭 — 가로로 긴 사진이 옆 칸을
# 침범하지 않게 이 값으로 제한한다.
_PHOTO_COL_MAX_WIDTH_CM = _col_width_px(WIDTHS[9]) / PX_PER_CM


def _put_photo(ws, row, path):
    """품목 줄에 사진을 넣고 행 높이를 맞춘다"""
    if not os.path.exists(path):
        ws.row_dimensions[row].height = 22
        return
    ws.row_dimensions[row].height = PHOTO_HEIGHT_CM * PT_PER_CM
    _put_image(ws, path, f'J{row}', height_cm=PHOTO_HEIGHT_CM,
               max_width_cm=_PHOTO_COL_MAX_WIDTH_CM)


def _put_image(ws, path, anchor, height_cm, max_width_cm=None):
    """사진을 셀에 겹쳐 넣는다.

    세로만 맞추면 가로로 긴 사진이 옆 칸까지 튀어나온다. max_width_cm을
    주면 그 폭을 넘지 않도록 필요한 만큼 세로도 함께 줄인다(가로세로 비율은
    유지) — 사진이 셀 밖으로 삐져나오지 않게 하려는 것.
    """
    try:
        img = XLImage(path)
        ratio = img.width / img.height if img.height else 1
        h = height_cm * PX_PER_CM
        w = h * ratio
        if max_width_cm is not None:
            max_w = max_width_cm * PX_PER_CM
            if w > max_w:
                w = max_w
                h = w / ratio if ratio else h
        img.height = int(h)
        img.width = int(w)
        img.anchor = anchor
        ws.add_image(img)
    except Exception:
        pass          # 사진 하나 때문에 보고서를 못 만들지는 않는다


def report_filename(month, supplier, ext='xlsx'):
    """'2026-08 샘플상사A_검수보고서.xlsx'"""
    safe = ''.join(c for c in supplier if c not in '\\/:*?"<>|').strip()
    return f'{month} {safe}_검수보고서.{ext}'
