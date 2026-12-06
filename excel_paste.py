"""엑셀에서 복사한 시약/기자재 발주 표를 품목으로 바꾼다."""
import re

# 열 이름은 팀마다 조금씩 다르므로 여러 표기를 받아 준다
ALIASES = {
    'name':       ['품명', '품목', '제품명', '품목명', 'item', 'description'],
    'packing':    ['packing', '패킹', '규격', '용량', 'size'],
    'unit':       ['단위', 'unit'],
    'quantity':   ['수량', 'qty', 'quantity'],
    'maker':      ['제조사', '제조회사', '메이커', 'maker', 'brand', 'vendor'],
    'pn':         ['p/n', 'pn', '품번', '제품번호', 'cat no', 'cat.no', 'catalog'],
    'cas':        ['cas no', 'cas', 'cas번호'],
    'purchaser':  ['구매자', '요청자', '신청자', '주문자', '발주자'],
    'unit_price': ['단가', 'price'],
    'amount':     ['금액', '공급가액', '공급가'],
    'date':       ['입고일자', '입고일', '납품일자', '납품일'],
    'supplier':   ['거래처', '구매처', '업체', '업체명', '공급처', '구입처'],
}

# 발주 리스트에서 품목을 안전하게 등록하는 데 필요한 열.
# 구매자·단가는 빠질 때가 있어 필수로 두지 않는다 — 없으면 빈칸/0으로 넣고 나중에 고친다.
REQUIRED_KEYS = ('date', 'supplier', 'name', 'quantity')


def _norm(text):
    return re.sub(r'\s+', '', str(text or '')).strip().lower()


def _find_header(rows):
    """품명 열이 있는 줄을 헤더로 본다"""
    names = {_norm(a) for a in ALIASES['name']}
    for i, row in enumerate(rows[:8]):
        cells = {_norm(c) for c in row}
        if cells & names:
            return i
    return None


def _map_columns(header):
    """헤더 각 칸이 어떤 항목인지 알아낸다"""
    mapping = {}
    for idx, cell in enumerate(header):
        key = _norm(cell)
        if not key:
            continue
        for field, aliases in ALIASES.items():
            if field in mapping:
                continue
            if any(key == _norm(a) for a in aliases):
                mapping[field] = idx
                break
    return mapping


def _num(value):
    """'4.000' -> 4,  '1' -> 1,  '' -> 0"""
    text = re.sub(r'[^\d.]', '', str(value or ''))
    if not text:
        return 0
    try:
        f = float(text)
    except ValueError:
        return 0
    return int(f) if f == int(f) else f


def _packing(packing, unit):
    """'4.000' + 'L' -> '4L'"""
    size = _num(packing)
    unit = str(unit or '').strip()
    if size and unit:
        return f'{size}{unit}'
    if size:
        return str(size)
    return unit.upper()


def _normalize_date(text):
    """2026-07-31, 2026.7.31, 2026/07/31 -> 2026-07-31"""
    m = re.search(r'(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})', str(text or ''))
    return f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}' if m else ''


def parse(text):
    """붙여넣은 표를 품목 목록으로 바꾼다

    제목 줄의 이름으로 열 위치를 찾기 때문에 불필요한 열이 섞여 있어도 된다.
    거래처·입고일자별로 묶은 groups를 함께 돌려준다.
    """
    lines = [l for l in (text or '').replace('\r\n', '\n').split('\n') if l.strip()]
    if not lines:
        return {'items': [], 'error': '붙여넣은 내용이 없습니다', 'skipped': 0}

    rows = [l.split('\t') for l in lines]
    header_idx = _find_header(rows)
    if header_idx is None:
        return {'items': [], 'skipped': 0,
                'error': '‘품명’ 열을 찾지 못했습니다.\n'
                         '엑셀에서 제목 줄까지 함께 복사해 주세요.'}

    cols = _map_columns(rows[header_idx])
    missing = [key for key in REQUIRED_KEYS if key not in cols]
    if missing:
        labels = {'date': '입고일자', 'supplier': '거래처/구매처', 'name': '품목',
                  'quantity': '수량'}
        needed = ', '.join(labels[key] for key in missing)
        return {'items': [], 'skipped': 0,
                'error': f'필수 열을 찾지 못했습니다: {needed}\n'
                         '엑셀에서 제목 줄까지 함께 복사해 주세요.'}

    items, skipped = [], 0
    for row in rows[header_idx + 1:]:
        name = _cell(row, cols, 'name').strip()
        if not name:
            skipped += 1           # 합계 줄이나 빈 줄
            continue

        qty = int(_num(_cell(row, cols, 'quantity'))) or 1
        price = int(_num(_cell(row, cols, 'unit_price')))
        if not price:              # 단가가 없으면 금액(공급가액)을 수량으로 나눠 채운다
            price = round(_num(_cell(row, cols, 'amount')) / qty)
        item = {
            'name': name,
            'purchaser': _cell(row, cols, 'purchaser').strip(),
            'packing': _packing(_cell(row, cols, 'packing'), _cell(row, cols, 'unit')),
            'quantity': qty,
            'unit_price': price,
        }
        item['date'] = _normalize_date(_cell(row, cols, 'date'))
        item['supplier'] = _cell(row, cols, 'supplier').strip()
        if not item['date'] or not item['supplier']:
            skipped += 1
            continue
        items.append(item)

    if not items:
        return {'items': [], 'error': '가져올 품목이 없습니다', 'skipped': skipped}

    result = {'kind': 'order_list', 'items': items, 'error': None,
              'skipped': skipped, 'groups': _group(items)}
    return result


def _cell(row, cols, field):
    idx = cols.get(field)
    return row[idx] if idx is not None and idx < len(row) else ''


def _group(items):
    """거래처·입고일자별로 묶는다 (하나의 입고 건이 된다)"""
    buckets = {}
    for it in items:
        buckets.setdefault((it['supplier'], it['date']), []).append(it)

    groups = []
    for (supplier, date), rows in sorted(buckets.items()):
        supply = sum(r['quantity'] * r['unit_price'] for r in rows)
        groups.append({'supplier': supplier, 'date': date, 'items': rows,
                       'count': len(rows), 'supply': supply,
                       'total': supply + round(supply * 0.1)})
    return groups
