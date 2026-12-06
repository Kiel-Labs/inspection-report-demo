from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn
import os

FONT = '맑은 고딕'

# No. · 입고일자 · 품목 · Packing · 수량 · 단가 · 공급가액 · 부가세액 · 총액 · 사진
HEADERS = ['No.', '입고일자', '품목', 'Packing', '수량', '단가',
           '공급가액', '부가세액', '총액', '사진']
WIDTHS = [0.9, 2.05, 4.9, 1.5, 1.3, 1.85, 2.15, 1.85, 2.0, 9.5]   # 합 28.0cm
ALIGNS = ['C', 'C', 'L', 'C', 'C', 'R', 'R', 'R', 'R', 'C']

# 금액 세 칸과 사진 칸의 위치 (합계행에서 쓴다)
COL_SUPPLY, COL_VAT, COL_TOTAL, COL_PHOTO = 6, 7, 8, 9

HEAD_FILL = 'F2F4F6'
LINE = 'D1D6DB'


def _fmt(n):
    return f"{int(n or 0):,}"


def _set_borders(cell, color=LINE, sz='4'):
    tcPr = cell._tc.get_or_add_tcPr()
    borders = tcPr.makeelement(qn('w:tcBorders'), {})
    for edge in ('top', 'start', 'bottom', 'end'):
        borders.append(borders.makeelement(
            qn(f'w:{edge}'),
            {qn('w:val'): 'single', qn('w:sz'): sz,
             qn('w:color'): color, qn('w:space'): '0'}
        ))
    tcPr.append(borders)


def _shade(cell, color):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(tcPr.makeelement(
        qn('w:shd'), {qn('w:fill'): color, qn('w:val'): 'clear'}))


def _vcenter(cell):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(tcPr.makeelement(qn('w:vAlign'), {qn('w:val'): 'center'}))


def _fix_layout(table, widths):
    """컬럼 너비를 고정 (autofit만으로는 Word가 균등 분배해버린다)"""
    tblPr = table._tbl.tblPr
    tblPr.append(tblPr.makeelement(
        qn('w:tblLayout'), {qn('w:type'): 'fixed'}))

    grid = table._tbl.find(qn('w:tblGrid'))
    for col, cm in zip(grid.findall(qn('w:gridCol')), widths):
        col.set(qn('w:w'), str(int(cm * 567)))


def _row_height(row, cm, rule='atLeast'):
    trPr = row._tr.get_or_add_trPr()
    trPr.append(trPr.makeelement(
        qn('w:trHeight'),
        {qn('w:val'): str(int(cm * 567)), qn('w:hRule'): rule}))


def _write(cell, text, align='L', size=9, bold=False, color=None):
    cell.text = ''
    p = cell.paragraphs[0]
    p.alignment = {'L': WD_ALIGN_PARAGRAPH.LEFT,
                   'C': WD_ALIGN_PARAGRAPH.CENTER,
                   'R': WD_ALIGN_PARAGRAPH.RIGHT}[align]
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    run = p.add_run(str(text))
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)
    if color:
        run.font.color.rgb = color
    return p


def create_inspection_report(month, supplier, rows, output_path, photo_base_dir=None,
                             inspector_name='', signature_path=None):
    """업체별 월간 검수보고서 생성

    Args:
        month: 'YYYY-MM'
        supplier: 업체명
        rows: 품목 행 목록 (date/name/packing/quantity/unit_price/
              supply_amount/vat/total_amount/photos)
        output_path: 저장할 .docx 경로
        photo_base_dir: 사진 파일이 있는 폴더
        inspector_name: 검수자 이름 (비우면 빈칸으로 인쇄)
        signature_path: 서명 그림 경로 (없으면 '(인)' 표기)
    """
    doc = Document()

    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21.0)
    section.top_margin, section.bottom_margin = Cm(1.6), Cm(1.6)
    section.left_margin, section.right_margin = Cm(0.8), Cm(0.8)

    style = doc.styles['Normal']
    style.font.name = FONT
    style.font.size = Pt(9)
    style._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)

    # ── 제목 ──
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(2)
    run = title.add_run('검 수 보 고 서')
    run.font.size = Pt(20)
    run.font.bold = True
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)

    y, m = month.split('-')
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_after = Pt(10)
    run = sub.add_run(f'{y}년 {int(m)}월   ·   {supplier}')
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor(0x4E, 0x59, 0x68)
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)

    # ── 품목 표 ──
    table = doc.add_table(rows=1 + len(rows) + 1, cols=len(HEADERS))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    head = table.rows[0]
    _row_height(head, 0.85)
    for i, text in enumerate(HEADERS):
        cell = head.cells[i]
        _write(cell, text, 'C', size=9, bold=True)
        _shade(cell, HEAD_FILL)
        _set_borders(cell, sz='6')
        _vcenter(cell)

    for r, item in enumerate(rows, start=1):
        row = table.rows[r]
        # 사진이 붙은 행만 사진 높이(5cm)에 맞춰 키운다
        _row_height(row, 5.4 if item.get('photos') else 0.9)
        values = [
            r,                                  # 품목 번호 (1부터)
            item.get('date', ''),
            item.get('name', ''),
            item.get('packing', ''),
            item.get('quantity', 0),
            _fmt(item.get('unit_price')),
            _fmt(item.get('supply_amount')),
            _fmt(item.get('vat')),
            _fmt(item.get('total_amount')),
        ]
        for i, (val, align) in enumerate(zip(values, ALIGNS)):
            cell = row.cells[i]
            _write(cell, val, align, size=9, bold=(i == COL_TOTAL))
            _set_borders(cell)
            _vcenter(cell)

        photo_cell = row.cells[COL_PHOTO]
        _set_borders(photo_cell)
        _vcenter(photo_cell)
        _insert_photos(photo_cell, item.get('photos', []), photo_base_dir)

    # ── 합계 행 ──
    # 셀을 먼저 합친 뒤 글자를 넣는다. 순서가 반대면 각 셀의 빈 문단이
    # 그대로 합쳐져 합계 칸에 빈 줄이 남는다.
    total_row = table.rows[-1]
    _row_height(total_row, 0.85, rule='exact')
    total_row.cells[0].merge(total_row.cells[COL_SUPPLY - 1])

    sums = [sum(int(it.get(k) or 0) for it in rows)
            for k in ('supply_amount', 'vat', 'total_amount')]
    cells = total_row.cells
    # 앞쪽은 병합돼 같은 셀을 가리키므로 금액 칸을 인덱스로 직접 지정한다
    filled = [(cells[0], f'합 계  ({len(rows)}건)', 'C'),
              (cells[COL_SUPPLY], _fmt(sums[0]), 'R'),
              (cells[COL_VAT], _fmt(sums[1]), 'R'),
              (cells[COL_TOTAL], _fmt(sums[2]), 'R'),
              (cells[COL_PHOTO], '', 'C')]
    for cell, val, align in filled:
        _write(cell, val, align, size=9.5, bold=True)
        _shade(cell, HEAD_FILL)
        _set_borders(cell, sz='6')
        _vcenter(cell)

    _fix_layout(table, WIDTHS)
    for row in table.rows:
        for i, w in enumerate(WIDTHS):
            row.cells[i].width = Cm(w)

    # ── 검수자 ──
    sign = doc.add_paragraph()
    sign.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    sign.paragraph_format.space_before = Pt(14)

    label = f'검수자 : {inspector_name}   ' if inspector_name else '검수자 :                    '
    run = sign.add_run(label)
    run.font.size = Pt(11)
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)

    if signature_path and os.path.exists(signature_path):
        sign.add_run().add_picture(signature_path, height=Cm(1.4))
    else:
        tail = sign.add_run('(인)')
        tail.font.size = Pt(11)
        tail.font.name = FONT
        tail._element.rPr.rFonts.set(qn('w:eastAsia'), FONT)

    doc.save(output_path)
    return output_path


PHOTO_HEIGHT_CM = 5.0


def _insert_photos(cell, photos, base_dir):
    """사진 칸에 이미지 배치 (세로 5cm 통일, 최대 2장)"""
    if not photos or not base_dir:
        return
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run()
    for photo in photos[:2]:
        path = os.path.join(base_dir, photo['filename'])
        if os.path.exists(path):
            run.add_picture(path, height=Cm(PHOTO_HEIGHT_CM))
            run.add_text(' ')


def report_filename(month, supplier):
    """'2026-08 샘플상사A_검수보고서.docx'"""
    safe = ''.join(c for c in supplier if c not in '\\/:*?"<>|').strip()
    return f'{month} {safe}_검수보고서.docx'
