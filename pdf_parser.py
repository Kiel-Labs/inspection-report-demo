import re
import subprocess
import os
import sys


def _get_pdftotext_path():
    """pdftotext 실행 파일 경로 반환 (번들 또는 시스템)"""
    # PyInstaller 번들 내 poppler
    if getattr(sys, 'frozen', False):
        bundle_dir = os.path.join(sys._MEIPASS, 'poppler')
        if os.name == 'nt':
            candidate = os.path.join(bundle_dir, 'pdftotext.exe')
        else:
            candidate = os.path.join(bundle_dir, 'pdftotext')
        if os.path.exists(candidate):
            return candidate
    return 'pdftotext'  # 시스템 PATH에서 찾기


def extract_text_from_pdf(pdf_path):
    """PDF에서 텍스트 추출 (pdftotext 우선, pdfplumber fallback)"""
    # 1차: pdftotext 시도
    try:
        pdftotext = _get_pdftotext_path()
        kwargs = {}
        if os.name == 'nt':
            # windowed 빌드에서 콘솔 창이 깜빡이지 않도록
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        result = subprocess.run(
            [pdftotext, '-layout', '-enc', 'UTF-8', pdf_path, '-'],
            capture_output=True, encoding='utf-8', errors='replace', **kwargs
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
    except Exception:
        pass  # 어떤 이유로든 실패하면 pdfplumber로 넘어감

    # 2차: pdfplumber fallback
    import pdfplumber
    with pdfplumber.open(pdf_path) as pdf:
        pages = []
        for page in pdf.pages:
            deduped = page.dedupe_chars()
            text = deduped.extract_text(layout=True) or ''
            pages.append(text)
        return '\n'.join(pages)


def detect_format(lines):
    """거래명세서 양식 판별

    'A': No. | 품명/규격 | 수량(단위포함) | 단가 | 합계   (예: 샘플상사A)
    'B': 번호 | 품명 | 규격 | 단위 | 수량 | 단가 | 공급가액
    """
    for line in lines[:40]:
        if re.search(r'규\s*격', line) and re.search(r'단\s*위', line):
            return 'B'
    return 'A'


def normalize_packing(unit):
    """단위를 Packing 표기로 정규화: 'pk' -> 'PK'"""
    return (unit or '').strip().upper()


def parse_transaction_statement(pdf_path):
    """거래명세서 PDF에서 구조화된 데이터 추출"""
    text = extract_text_from_pdf(pdf_path)
    lines = text.split('\n')

    fmt = detect_format(lines)
    items = extract_items_b(lines) if fmt == 'B' else extract_items(lines)

    for item in items:
        item['packing'] = normalize_packing(item.get('unit'))

    # 합계는 명세서 표기 대신 품목에서 산출 (항상 일관되게)
    supply = sum(it['quantity'] * it['unit_price'] for it in items)
    vat = round(supply * 0.1)

    return {
        'date': extract_date(lines),
        'supplier': extract_supplier(lines),
        'biz_no': extract_biz_no(lines),
        'format': fmt,
        'items': items,
        'supply_amount': supply,
        'vat': vat,
        'total_amount': supply + vat,
        'stated_totals': extract_totals(lines),
    }


def extract_items_b(lines):
    """양식 B 파싱: 번호 | 품명 | 규격 | 단위 | 수량 | 단가 | 공급가액

    규격이 데이터 줄의 위/아래 줄에 나뉘어 배치되므로 인접 줄에서 모은다.
    """
    ROW = re.compile(
        r'^\s*(\d{1,2})\s+(.*?)\s{2,}([A-Za-z]{1,4})\s+(\d+)\s+([\d,]+)\s+([\d,]+)\s*$'
    )

    # 1단계: 데이터 줄 위치 찾기
    rows = {}
    for i, line in enumerate(lines):
        m = ROW.match(line)
        if m:
            rows[i] = m

    # 2단계: 각 데이터 줄의 위/아래 인접 줄을 규격으로 수집
    items = []
    for i in sorted(rows):
        m = rows[i]
        spec = []
        for j in (i - 1, i + 1):
            if j in rows or not (0 <= j < len(lines)):
                continue
            text = lines[j].strip()
            if text and text != '-' and not re.match(r'^[-\d,\s]+$', text):
                spec.append(text)

        name = m.group(2).strip()
        if spec:
            name = f"{name} {' '.join(spec)}".strip()

        items.append({
            'no': int(m.group(1)),
            'name': name,
            'quantity': int(m.group(4)),
            'unit': m.group(3).lower(),
            'unit_price': parse_number(m.group(5)),
            'subtotal': parse_number(m.group(6)),
        })

    return items


def extract_date(lines):
    """날짜 추출: 2026年 08月 26日, 2026-08-26, 2026.08.26 등"""
    for line in lines:
        # 한자 형식: 2026年 08月 26日
        m = re.search(r'(\d{4})\s*[年년]\s*(\d{1,2})\s*[月월]\s*(\d{1,2})\s*[日일]', line)
        if m:
            return f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}"
        # 점/하이픈 형식: 2026.08.26 또는 2026-08-26
        m = re.search(r'(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})', line)
        if m:
            return f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}"
    return ""


def extract_supplier(lines):
    """공급업체명 추출: 은행/예금주 정보에서"""
    for line in lines:
        m = re.search(r'예금주\s*[:\s]\s*(.+?)[\s(]', line)
        if m:
            return m.group(1).strip()
    return ""


BIZ_NO = re.compile(r'(?<![\d-])(\d{3}-\d{2}-\d{5})(?![\d-])')


def extract_biz_no(lines):
    """공급자 사업자등록번호 추출

    계좌번호(예: XXXXXX-XX-XXXXXX) 안에서 같은 모양이 잡히지 않도록
    앞뒤에 숫자·하이픈이 붙은 경우는 제외하고, '등록번호'가 적힌 줄을
    우선한다. 받는 쪽(귀하/귀중/貴下) 상호가 있는 줄은 건너뛴다.
    """
    labeled, plain = [], []
    for line in lines:
        if re.search(r'귀하|귀중|貴下|貴中', line):
            continue
        for m in BIZ_NO.finditer(line):
            (labeled if re.search(r'등록\s*번호|사업자', line) else plain).append(m.group(1))
    for group in (labeled, plain):
        if group:
            return group[0]
    return ''


def extract_items(lines):
    """품목 리스트 추출"""
    items = []
    in_table = False
    table_lines = []

    # 1단계: 테이블 영역 라인만 추출
    for line in lines:
        stripped = line.strip()
        if re.search(r'No\.\s+품', stripped):
            in_table = True
            continue
        if not in_table:
            continue
        if '이 하 여 백' in stripped or '이하여백' in stripped:
            break
        if re.search(r'은행명|공급가액|합계금액', stripped):
            break
        if stripped and stripped != '-':
            table_lines.append(line)

    # 2단계: 각 라인에서 데이터 추출
    # 수량+단위+단가+합계가 한 묶음으로 라인 끝에 위치하는 패턴
    UNITS = r'ea|pk|kg|g|ml|l|set|box|개|병|봉|통|장|매|롤|본|캔|roll|pcs|bag|can'
    DATA_PATTERN = re.compile(
        r'\s{2,}(\d+)\s*(' + UNITS + r')\s+([\d,\s]+?)\s{2,}([\d,\s]+)\s*$',
        re.IGNORECASE
    )

    parsed_lines = []
    for line in table_lines:
        info = {'raw': line, 'no': None, 'name': '', 'qty': None, 'unit': None, 'unit_price': None, 'subtotal': None}

        # 번호 추출 (라인 시작 부분)
        no_match = re.match(r'^\s*(\d{1,3})\s', line)
        if no_match:
            info['no'] = int(no_match.group(1))

        # 수량+단위+단가+합계를 라인 끝에서 한 번에 추출
        data_match = DATA_PATTERN.search(line)
        if data_match:
            info['qty'] = int(data_match.group(1))
            info['unit'] = data_match.group(2).lower()
            info['unit_price'] = parse_number(data_match.group(3))
            info['subtotal'] = parse_number(data_match.group(4))

        # 품명 추출: 번호 끝 ~ 데이터 시작 사이의 텍스트
        start_pos = no_match.end() if no_match else 0
        end_pos = data_match.start() if data_match else len(line)
        info['name'] = line[start_pos:end_pos].strip()
        parsed_lines.append(info)

    # 3단계: 파싱된 라인을 품목으로 조합
    current_item = None
    pending_names = []

    for pl in parsed_lines:
        has_data = pl['qty'] is not None and pl['subtotal'] is not None

        if pl['no'] is not None and has_data:
            # 번호 + 데이터 있는 줄
            if current_item:
                items.append(current_item)
            name_parts = [n for n in pending_names if n] + ([pl['name']] if pl['name'] else [])
            current_item = {
                'no': pl['no'],
                'name': ' '.join(name_parts) if name_parts else '',
                'quantity': pl['qty'],
                'unit': pl['unit'],
                'unit_price': pl['unit_price'],
                'subtotal': pl['subtotal'],
            }
            pending_names = []

        elif pl['no'] is not None and not has_data and pl['name']:
            # 번호 + 품명만 (데이터 없음) → 다음 줄에 데이터 올 예정
            if current_item:
                items.append(current_item)
            current_item = {
                'no': pl['no'],
                'name': ' '.join([n for n in pending_names if n] + [pl['name']]),
                'quantity': 0, 'unit': 'ea', 'unit_price': 0, 'subtotal': 0,
            }
            pending_names = []

        elif pl['no'] is not None and not has_data and not pl['name']:
            # 번호만 있는 줄 → pending_names를 이 품목 이름으로
            if current_item:
                items.append(current_item)
            current_item = {
                'no': pl['no'],
                'name': ' '.join(pending_names) if pending_names else '',
                'quantity': 0, 'unit': 'ea', 'unit_price': 0, 'subtotal': 0,
            }
            pending_names = []

        elif pl['no'] is None and has_data:
            # 데이터만 있는 줄 → 현재 품목에 데이터 채우기
            if current_item and current_item['quantity'] == 0:
                current_item['quantity'] = pl['qty']
                current_item['unit'] = pl['unit']
                current_item['unit_price'] = pl['unit_price']
                current_item['subtotal'] = pl['subtotal']

        elif pl['no'] is None and not has_data and pl['name']:
            # 품명만 있는 줄
            if current_item and current_item['quantity'] > 0:
                # 현재 품목이 완성된 상태 → 다음 품목의 이름으로 대기
                pending_names.append(pl['name'])
            elif current_item:
                # 현재 품목 이름 연장
                current_item['name'] += ' ' + pl['name']
            else:
                pending_names.append(pl['name'])

    if current_item:
        items.append(current_item)

    return items


def parse_quantity(qty_str):
    """수량 문자열에서 숫자와 단위 분리: '20pk' → (20, 'pk')"""
    m = re.match(r'(\d+)\s*(.*)', qty_str.strip())
    if m:
        return int(m.group(1)), m.group(2).strip() or 'ea'
    return 1, 'ea'


def parse_number(num_str):
    """금액 문자열을 정수로 변환: '12,000' → 12000"""
    cleaned = re.sub(r'[^\d]', '', num_str)
    return int(cleaned) if cleaned else 0


def extract_totals(lines):
    """공급가액, 부가가치세, 합계금액 추출"""
    totals = {}
    for line in lines:
        if '공급가액' in line:
            m = re.search(r'공급가액\s*([\d,]+)', line)
            if m:
                totals['supply_amount'] = parse_number(m.group(1))
        if '부가가치세' in line or '부가세' in line:
            m = re.search(r'(?:부가가치세|부가세)\s*([\d,]+)', line)
            if m:
                totals['vat'] = parse_number(m.group(1))
        if '합계금액' in line:
            m = re.search(r'합계금액\s*([\d,]+)', line)
            if m:
                totals['total_amount'] = parse_number(m.group(1))
    return totals


if __name__ == '__main__':
    import sys
    import json

    if len(sys.argv) < 2:
        print("사용법: python pdf_parser.py <거래명세서.pdf>")
        sys.exit(1)

    result = parse_transaction_statement(sys.argv[1])
    print(json.dumps(result, ensure_ascii=False, indent=2))
