"""검수보고서 자동 생성기 - pywebview 기반 데스크톱 앱"""
import os
import sys
import base64
import io
import json
import re
import shutil
import subprocess
import time
import traceback
import uuid
from datetime import date as _date, datetime

# 어느 단계에서 시간이 드는지 재 둔다 (부팅이 느릴 때 확인용)
_BOOT = {'start': time.time()}

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import webview
_BOOT['libs'] = time.time() - _BOOT['start']

# 아래 모듈들은 무겁거나(PIL) 저장 폴더 확인을 포함해(database, 공유 폴더 접속)
# 시간이 걸린다. 그동안 화면이 텅 비어 보이지 않도록 로딩창을 먼저 띄운 뒤
# _load_backend()에서 순서대로 불러온다. main() 참고.
Image = None
db = None
excel_paste = None
reconcile = None
parse_transaction_statement = None
create_excel_report = None
excel_filename = None
create_inspection_report = None

IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp')


def _load_backend(report):
    """무거운 모듈을 불러오며 report(퍼센트, 안내문)로 진행 상태를 알린다.

    엑셀(openpyxl)·워드(python-docx) 작성 모듈은 여기서 빼 뒀다 — 실제로
    재 보면 이 둘을 불러오는 데만 0.5초 넘게 걸리는데, 내보내기를 누르기
    전에는 전혀 안 쓰인다. 시작할 때마다 그 값을 치르지 않도록
    _ensure_report_writers()에서 내보내기 순간에만 불러온다.
    """
    global Image, db, excel_paste, reconcile, parse_transaction_statement

    report(15, '프로그램 파일 불러오는 중…')
    from PIL import Image as _Image
    Image = _Image
    _BOOT['libs'] = time.time() - _BOOT['start']

    report(35, '저장 공간 확인하는 중… (공유 폴더 연결)')
    import database as _db          # 이 시점에 저장 폴더(공유 폴더 포함)를 확인한다
    db = _db
    _BOOT['storage'] = time.time() - _BOOT['start']

    report(80, '화면 준비하는 중…')
    import excel_paste as _excel_paste
    import reconcile as _reconcile
    from pdf_parser import parse_transaction_statement as _parse_transaction_statement
    excel_paste = _excel_paste
    reconcile = _reconcile
    parse_transaction_statement = _parse_transaction_statement
    _BOOT['ready'] = time.time() - _BOOT['start']


def _ensure_report_writers():
    """엑셀/워드 내보내기 모듈을 처음 내보낼 때 딱 한 번만 불러온다."""
    global create_excel_report, excel_filename, create_inspection_report
    if create_excel_report is not None:
        return
    from excel_report import (create_excel_report as _create_excel_report,
                               report_filename as _excel_filename)
    from report_generator import create_inspection_report as _create_inspection_report
    create_excel_report = _create_excel_report
    excel_filename = _excel_filename
    create_inspection_report = _create_inspection_report

try:
    from version import APP_VERSION      # 빌드 시 CI가 태그로 생성
except ImportError:
    APP_VERSION = 'dev'


def _ui_dir():
    """UI 리소스 폴더 (PyInstaller 번들 대응)"""
    base = sys._MEIPASS if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, 'ui')


def _open_native(path):
    """파일이나 폴더를 OS 기본 방식으로 연다 (탐색기, 또는 연결된 프로그램)"""
    if os.name == 'nt':
        os.startfile(path)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path])
    else:
        subprocess.Popen(['xdg-open', path])


def _thumbnail_data_url(path, size=(320, 320)):
    """이미지를 축소해 data URL로 변환 (webview에 직접 전달용)"""
    with Image.open(path) as img:
        img = img.convert('RGB')
        img.thumbnail(size)
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=82)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def _signature_data_url(path, size=(360, 160)):
    """서명 미리보기 (투명 배경 유지)"""
    with Image.open(path) as img:
        img = img.convert('RGBA')
        img.thumbnail(size)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def _with_amounts(item):
    supply, vat, total = db.amounts(item['quantity'], item['unit_price'])
    item['supply_amount'] = supply
    item['vat'] = vat
    item['total_amount'] = total
    return item


class Api:
    """프론트엔드(JS)에서 호출하는 백엔드 API"""

    def __init__(self):
        self._window = None
        self._pending = {}      # 중복 확인을 기다리는 명세서 (token -> 파일 경로)

    # ── 조회 ─────────────────────────────────────────

    def get_months(self):
        return db.get_months()

    def get_suppliers(self, month):
        return db.get_suppliers(month)

    def get_transactions(self, month, supplier=None):
        if supplier:
            return db.get_supplier_transactions(month, supplier)
        return db.get_transactions_by_month(month)

    def get_items(self, txn_id):
        # photo_count는 get_items가 함께 가져온다
        return [_with_amounts(item) for item in db.get_items(txn_id)]

    def get_items_for(self, month, supplier, txn_id=None):
        """그 달에 입고된 품목을 한 번에 반환

        거래마다 따로 부르면 네트워크 폴더에서 왕복이 쌓여 화면이 멈춘다.
        """
        return [_with_amounts(item)
                for item in db.get_month_items(month, supplier, txn_id)]

    def get_budget_dashboard(self):
        """재료비 예산·전체 집행액·월별 집행액을 반환한다."""
        return db.get_budget_dashboard()

    def set_research_material_budget(self, amount):
        """재료비 참고 예산을 수정한다. 음수와 문자는 0으로 처리한다."""
        clean = self._to_int(amount)
        saved = db.set_research_material_budget(clean)
        return {'ok': True, 'budget': saved}

    def get_photos(self, item_id):
        """품목의 사진 목록 (썸네일 data URL 포함)"""
        result = []
        for photo in db.get_photos(item_id):
            try:
                thumb = _thumbnail_data_url(db.get_photo_path(photo['filename']))
            except Exception:
                thumb = None
            result.append({'id': photo['id'], 'thumb': thumb})
        return result

    def today(self):
        _BOOT.setdefault('window_shown', time.time() - _BOOT['start'])
        return _date.today().isoformat()

    def mark_ready(self):
        """화면이 처음 뜬 시각을 기록한다

        화면 코드가 실제로 돌기 시작해야만 불린다. CI는 이 표시를 보고
        '창은 떴지만 화면이 죽어 있는' 상태를 잡아낸다.
        """
        _BOOT.setdefault('window_shown', time.time() - _BOOT['start'])
        try:
            with open(os.path.join(db._local_default_dir(), 'ui_ready'), 'w') as f:
                f.write(str(time.time()))
        except Exception:
            pass
        return {'ok': True}

    def app_info(self):
        """버전과 데이터 저장 위치 (문제가 생겼을 때 확인용)"""
        status = db.storage_status()
        db_path = status['db_path']
        exists = os.path.exists(db_path)
        status.update(
            version=APP_VERSION,
            db_exists=exists,
            db_size=os.path.getsize(db_path) if exists else 0,
            # 저장이 실제로 되고 있는지 눈으로 확인할 수 있도록
            saved_at=(datetime.fromtimestamp(os.path.getmtime(db_path))
                      .strftime('%Y-%m-%d %H:%M') if exists else None),
            boot=self.boot_timing(),
        )
        return status

    @staticmethod
    def boot_timing():
        """시작 단계별 소요 시간 (초). 부팅이 느릴 때 원인을 가른다."""
        first = _BOOT.get('window_shown')
        return {
            '프로그램 읽기': round(_BOOT.get('libs', 0), 1),
            '저장 폴더 연결': round(_BOOT.get('storage', 0) - _BOOT.get('libs', 0), 1),
            '창 열기': round((first or 0) - _BOOT.get('ready', 0), 1) if first else None,
            '전체': round(first, 1) if first else None,
        }

    def pick_data_dir(self):
        """저장 폴더 선택 (공유 폴더를 고를 때 사용)"""
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return {'ok': True, 'cancelled': True}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        return self.set_data_dir(path)

    def set_data_dir(self, path):
        try:
            result = db.set_data_dir(path)
        except Exception as e:
            return {'ok': False,
                    'error': f'그 폴더에는 저장할 수 없습니다.\n{path}\n({e})'}
        return {'ok': True, **result}

    def default_shared_dir(self):
        return db.DEFAULT_SHARED_DIR

    # ── 검수자 ───────────────────────────────────────

    def get_inspector(self):
        info = db.get_inspector()
        if info['signature_path']:
            try:
                info['preview'] = _signature_data_url(info['signature_path'])
            except Exception:
                info['preview'] = None
        return info

    def set_inspector_name(self, name):
        db.set_inspector_name(name)
        return {'ok': True}

    # ── 업데이트 ─────────────────────────────────────

    def check_update(self):
        """공유 폴더에 새 설치 파일이 올라와 있는지 본다"""
        try:
            found = db.find_update(APP_VERSION)
        except Exception:
            return {'available': False}
        if not found:
            return {'available': False}
        return {'available': True, 'version': found['version'],
                'path': found['path'], 'current': APP_VERSION}

    def run_update(self):
        """설치 프로그램을 띄운다 (설치가 끝나면 새 버전으로 열린다)"""
        found = db.find_update(APP_VERSION)
        if not found:
            return {'ok': False, 'error': '설치 파일을 찾지 못했습니다'}
        try:
            if os.name == 'nt':
                os.startfile(found['path'])
            else:
                subprocess.Popen(['open', found['path']])
        except OSError as e:
            # 설치에는 관리자 권한이 필요하다 (installer.iss 참고)
            if getattr(e, 'winerror', None) == 1223:
                return {'ok': False, 'error': '설치가 취소되었습니다. 관리자 확인 창에서 "예"를 눌러야 설치됩니다'}
            return {'ok': False, 'error': f'새 버전({found["version"]}) 설치에는 관리자 권한이 필요합니다. '
                                          f'전산 담당자에게 설치를 요청해 주세요\n({e})'}
        except Exception as e:
            return {'ok': False, 'error': f'설치 프로그램을 열지 못했습니다\n({e})'}
        return {'ok': True}

    def get_export_options(self):
        return {'exclude_no_photo': db.load_config().get('exclude_no_photo', True)}

    def set_exclude_no_photo(self, on):
        cfg = db.load_config()
        cfg['exclude_no_photo'] = bool(on)
        db.save_config(cfg)
        return {'ok': True}

    def pick_signature(self):
        picked = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            file_types=('이미지 파일 (*.png;*.jpg;*.jpeg)',))
        if not picked:
            return {'ok': True, 'cancelled': True}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        try:
            db.set_signature(path)
        except Exception as e:
            return {'ok': False, 'error': f'서명 그림을 읽지 못했습니다\n({e})'}
        return {'ok': True, **self.get_inspector()}

    def set_signature_from_data(self, data_url):
        """캡처하거나 복사한 서명 그림을 Ctrl+V로 바로 등록한다"""
        try:
            raw = base64.b64decode(data_url.split(',', 1)[1])
            db.set_signature_bytes(raw)
        except Exception as e:
            return {'ok': False, 'error': f'서명 그림을 읽지 못했습니다\n({e})'}
        return {'ok': True, **self.get_inspector()}

    def clear_signature(self):
        db.clear_signature()
        return {'ok': True}

    def use_local_dir(self):
        try:
            return {'ok': True, **db.use_local_dir()}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def open_help(self):
        """사용법을 기본 브라우저로 연다 (인터넷 없이 열린다)

        번들 안의 파일은 앱을 끄면 사라지므로 사용자 폴더로 복사해 둔다.
        """
        src = os.path.join(_ui_dir(), 'help.html')
        if not os.path.exists(src):
            return {'ok': False, 'error': '사용법 파일을 찾지 못했습니다'}

        dest = os.path.join(db._local_default_dir(), '검수보고서 사용법.html')
        try:
            if not os.path.exists(dest) or os.path.getmtime(src) > os.path.getmtime(dest):
                shutil.copy2(src, dest)
            if os.name == 'nt':
                os.startfile(dest)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', dest])
            else:
                subprocess.Popen(['xdg-open', dest])
        except Exception as e:
            return {'ok': False, 'error': f'사용법을 열지 못했습니다\n({e})'}
        return {'ok': True}

    def open_data_dir(self, sub=None):
        """데이터 폴더를 탐색기로 열기"""
        path = db._get_data_dir()
        if sub:
            path = os.path.join(path, sub)
            os.makedirs(path, exist_ok=True)
        try:
            if os.name == 'nt':
                os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def open_export_file(self, path):
        """방금 내보낸 검수보고서 파일을 기본 프로그램(엑셀 등)으로 연다"""
        try:
            _open_native(path)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def open_export_folder(self, path):
        """방금 내보낸 검수보고서가 든 폴더를 탐색기로 연다"""
        try:
            _open_native(os.path.dirname(path) or path)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # ── PDF 가져오기 ─────────────────────────────────

    def import_pdf(self, supplier=None):
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=True,
            file_types=('PDF 파일 (*.pdf)',)
        )
        if not paths:
            return {'ok': True, 'imported': 0}
        return self._import_paths(paths, supplier)

    def import_pdf_data(self, files):
        """창에 끌어다 놓은 PDF 처리. 브라우저는 경로를 주지 않으므로
        내용을 받아 임시 파일로 저장한 뒤 파싱한다."""
        import tempfile
        tmp_dir = tempfile.mkdtemp(prefix='inspection_')
        paths = []
        for f in files:
            name = os.path.basename(f.get('name', 'dropped.pdf'))
            if not name.lower().endswith('.pdf'):
                continue
            try:
                raw = base64.b64decode(f['data'].split(',', 1)[1])
            except Exception:
                continue
            path = os.path.join(tmp_dir, name)
            with open(path, 'wb') as fp:
                fp.write(raw)
            paths.append(path)

        if not paths:
            return {'ok': False, 'imported': 0, 'error': 'PDF 파일만 가져올 수 있어요'}

        result = self._import_paths(paths, None)
        # 중복 확인을 기다리는 파일이 있으면 임시 폴더를 남겨 둔다
        if not result.get('duplicate_token'):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return result

    def _import_paths(self, paths, supplier, force=False):
        imported, month, errors, needs_name = 0, None, [], []
        dup_names, dup_paths = [], []

        for path in paths:
            name = os.path.basename(path)
            try:
                data = parse_transaction_statement(path)
                if not data.get('items'):
                    errors.append(f"{name}: 품목을 찾지 못했습니다")
                    continue
                if not data.get('date'):
                    errors.append(f"{name}: 거래일자를 찾지 못했습니다")
                    continue

                # 업체 결정: 사용자 지정 > 등록번호로 기억해 둔 업체 > 명세서의 상호
                data['supplier'] = (supplier
                                    or db.lookup_supplier(data.get('biz_no'))
                                    or data.get('supplier', ''))

                # 같은 내용이 이미 있으면 막지 않고 사용자에게 물어본다
                if not force and db.find_duplicate(
                        data['date'], data['supplier'], data['total_amount']):
                    dup_names.append(name)
                    dup_paths.append(path)
                    continue

                txn_id = db.save_transaction(data)
                if data.get('biz_no') and data['supplier']:
                    db.remember_supplier(data['biz_no'], data['supplier'])
                if not data['supplier']:
                    needs_name.append({'id': txn_id, 'biz_no': data.get('biz_no', '')})
                imported += 1
                month = month or data['date'][:7]
            except Exception as e:
                errors.append(f"{name}: {e}")

        result = {'ok': not errors, 'imported': imported, 'month': month,
                  'needs_name': needs_name,
                  'error': '\n'.join(errors) if errors else None}

        if dup_paths:
            token = uuid.uuid4().hex
            self._pending[token] = dup_paths
            result['duplicate_token'] = token
            result['duplicates'] = dup_names

        return result

    def import_confirm(self, token):
        """중복 확인 후 그래도 추가하기"""
        paths = self._pending.pop(token, [])
        if not paths:
            return {'ok': True, 'imported': 0}
        result = self._import_paths(paths, None, force=True)
        self._cleanup_temp(paths)
        return result

    def import_cancel(self, token):
        self._cleanup_temp(self._pending.pop(token, []))
        return {'ok': True}

    @staticmethod
    def _cleanup_temp(paths):
        for path in paths:
            parent = os.path.dirname(path)
            if os.path.basename(parent).startswith('inspection_'):
                shutil.rmtree(parent, ignore_errors=True)

    # ── 거래 ─────────────────────────────────────────

    @staticmethod
    def _check_txn(date, supplier):
        if not date or not supplier.strip():
            return '입고일자와 업체명을 모두 입력하세요'
        try:
            _date.fromisoformat(date)
        except ValueError:
            return f'입고일자가 올바르지 않습니다: {date}'
        return None

    def create_transaction(self, date, supplier):
        err = self._check_txn(date, supplier)
        if err:
            return {'ok': False, 'error': err}
        return {'ok': True, 'id': db.create_transaction(date, supplier.strip())}

    def update_transaction(self, txn_id, date, supplier):
        err = self._check_txn(date, supplier)
        if err:
            return {'ok': False, 'error': err}
        db.update_transaction(txn_id, date, supplier.strip())
        return {'ok': True}

    def delete_transaction(self, txn_id):
        db.delete_transaction(txn_id)
        return {'ok': True}

    # ── 시약/기자재 발주 리스트 업로드 ─────────────

    def preview_order_list(self, text):
        """발주 리스트를 읽고 새 등록/업데이트 여부를 미리 보여준다."""
        parsed = excel_paste.parse(text)
        if parsed.get('error') or parsed.get('kind') != 'order_list':
            return parsed

        # 한 번에 붙여넣은 표는 전부 한 달(마감월)로 묶는다 — 표 안의 날짜가
        # 제각각이어도 마찬가지다. 대표 월은 표에서 가장 늦은 입고일자로 정하되,
        # 25일부터는 다음 달 마감으로 본다("7월 28일"로 찍혀 있어도 실제로는
        # 8월 마감 물건).
        #
        # (예전엔 각 건을 자기 날짜의 달로 따로 쪼갰다가, "한 리스트는 같은
        # 달에 들어가야 한다"는 요청으로 다시 하나로 묶었다 — 월 구분 규칙이
        # 뒤집힌 두 번째 사례다. database.py의 "월 구분 규칙" 주석도 참고.)
        batch_month = self._closing_month(max(g['date'] for g in parsed['groups']))
        parsed['month'] = batch_month

        pools = {}
        counts = {'add': 0, 'update': 0, 'same': 0}

        for g in parsed['groups']:
            supplier = g['supplier']
            g['month'] = batch_month
            pool_key = (supplier, g['month'])
            if pool_key not in pools:
                existing = db.get_supplier_items(supplier, g['month'])
                pools[pool_key] = reconcile.build_pool(existing)

            for it in g['items']:
                found = reconcile.take_match(pools[pool_key], it['name'])
                if not found:
                    it['action'] = 'add'
                elif (found['date'] == it['date']
                      and (found.get('name') or '').strip() == it['name'].strip()
                      and (found.get('purchaser') or '').strip() == it['purchaser'].strip()
                      and (found.get('packing') or '').strip().upper() == it['packing'].strip().upper()
                      and found['quantity'] == it['quantity']
                      and found['unit_price'] == it['unit_price']):
                    it['action'] = 'same'
                    it['existing_id'] = found['id']
                else:
                    it['action'] = 'update'
                    it['existing_id'] = found['id']
                    it['existing_name'] = found['name']
                    it['existing_date'] = found['date']
                counts[it['action']] += 1

            for key in counts:
                g[key] = sum(1 for it in g['items'] if it['action'] == key)

        parsed.update(counts)
        parsed['duplicates'] = counts['same'] + counts['update']
        return parsed

    def import_order_list(self, text, keep_duplicates=False):
        preview = self.preview_order_list(text)
        if preview.get('error'):
            return {'ok': False, 'error': preview['error']}
        return self._import_order_groups(preview['groups'], preview['month'],
                                         keep_duplicates)

    def _import_order_groups(self, groups, nav_month, keep_duplicates=False):
        """발주 리스트를 담는다. 이미 있는 물건은 리스트 값으로 고친다.

        keep_duplicates=True면 이미 있는 것도 새 줄로 한 번 더 넣는다.
        nav_month는 preview_order_list()가 정한 이 표 전체의 마감월이고,
        모든 건이 이 달(g['month'])에 저장된다 — 표 안의 날짜가 여러 달에
        걸쳐 있어도 한 번에 붙여넣은 표는 전부 한 달로 묶는다.
        """
        added, updated, same, suppliers = 0, 0, 0, set()
        first_id = None

        for g in groups:
            to_add = []
            for it in g['items']:
                action = it.get('action', 'add')

                if keep_duplicates or action == 'add':
                    to_add.append(it)
                    continue

                if action == 'update':
                    # 발주 리스트 값이 우선 — 이름과 구매자까지 표 기준으로 맞춘다
                    db.update_item(it['existing_id'],
                                   date=it['date'], name=it['name'],
                                   purchaser=it['purchaser'],
                                   packing=it['packing'], unit=it['packing'].lower(),
                                   quantity=it['quantity'], unit_price=it['unit_price'])
                    updated += 1
                else:
                    same += 1

            if not to_add:
                continue

            txn_id = db.create_transaction(g['date'], g['supplier'], month=nav_month)
            first_id = first_id or txn_id
            for item in to_add:
                db.add_item(txn_id, date=g['date'],
                            name=item['name'], purchaser=item['purchaser'],
                            packing=item['packing'],
                            unit=item['packing'].lower(),
                            quantity=item['quantity'], unit_price=item['unit_price'])
            added += len(to_add)
            suppliers.add(g['supplier'])

        suppliers = suppliers or {g['supplier'] for g in groups}
        return {'ok': True, 'kind': 'order_list', 'id': first_id,
                'count': added, 'updated': updated, 'same': same,
                'groups': len(groups), 'month': nav_month,
                'supplier': sorted(suppliers)[0], 'suppliers': sorted(suppliers)}

    # ── 품목 ─────────────────────────────────────────

    @staticmethod
    def _to_int(value):
        """'1,234' '3개' '5,000원' 처럼 적어도 숫자만 뽑아낸다.

        수량·금액에 음수는 없으므로 부호는 무시한다.
        """
        digits = re.sub(r'[^\d]', '', str(value or ''))
        return int(digits) if digits else 0

    @staticmethod
    def _closing_month(date_str):
        """그 날짜가 속하는 마감월(YYYY-MM). 25일부터는 다음 달 마감으로 본다.

        예: 2026-07-28은 '2026-08'. 관리팀 발주 리스트에 "7월"로 보이는
        날짜가 섞여 있어도, 실제로는 그다음 달 마감 물건인 경우가 있어서다.
        """
        y, m, d = int(date_str[:4]), int(date_str[5:7]), int(date_str[8:10])
        if d >= 25:
            m += 1
            if m > 12:
                m, y = 1, y + 1
        return f'{y:04d}-{m:02d}'

    def _clean(self, fields):
        out = {}
        for key in ('quantity', 'unit_price'):
            if key in fields:
                out[key] = self._to_int(fields[key])
        for key in ('name', 'purchaser', 'packing', 'unit', 'date'):
            if key in fields:
                out[key] = str(fields[key]).strip()

        date = out.get('date')
        if date:
            try:
                _date.fromisoformat(date)
            except ValueError:
                raise ValueError(f'입고일자가 올바르지 않습니다: {date}')
        return out

    def add_item(self, txn_id, fields):
        try:
            clean = self._clean(fields)
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        if not clean.get('name'):
            return {'ok': False, 'error': '품목명을 입력하세요'}
        clean.setdefault('unit', clean.get('packing', 'EA').lower() or 'ea')
        return {'ok': True, 'id': db.add_item(txn_id, **clean)}

    def update_item(self, item_id, fields):
        try:
            db.update_item(item_id, **self._clean(fields))
        except ValueError as e:
            return {'ok': False, 'error': str(e)}
        return {'ok': True}

    def delete_item(self, item_id):
        db.delete_item(item_id)
        return {'ok': True}

    def delete_items(self, item_ids):
        """선택한 품목 여러 개를 한 번에 삭제"""
        for item_id in item_ids:
            db.delete_item(item_id)
        return {'ok': True, 'deleted': len(item_ids)}

    def set_items_date(self, item_ids, date):
        """선택한 품목의 입고일자를 한 번에 지정

        월말 마감 명세서는 한 달치가 한 장에 담겨 있어 명세서 날짜가
        실제 입고일과 다르다. 같은 날 들어온 품목끼리 골라 한 번에 고친다.
        """
        try:
            _date.fromisoformat(date)
        except ValueError:
            return {'ok': False, 'error': f'입고일자가 올바르지 않습니다: {date}'}

        for item_id in item_ids:
            db.update_item(item_id, date=date)
        return {'ok': True, 'updated': len(item_ids)}

    def known_suppliers(self):
        return db.known_suppliers()

    def remember_supplier(self, biz_no, supplier):
        db.remember_supplier(biz_no, supplier)
        return {'ok': True}

    # ── 사진 ─────────────────────────────────────────

    def add_photos_dialog(self, item_id):
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=True,
            file_types=('이미지 파일 (*.jpg;*.jpeg;*.png;*.bmp;*.gif;*.webp)',)
        )
        if not paths:
            return {'ok': True, 'added': 0}
        for path in paths:
            db.add_photo(item_id, path)
        return {'ok': True, 'added': len(paths)}

    def add_photo_from_data(self, item_id, filename, data_url):
        """드롭된 사진을 base64로 등록 (브라우저는 원본 경로를 주지 않는다)"""
        ext = os.path.splitext(filename)[1].lower()
        if ext not in IMAGE_EXTS:
            ext = '.jpg'
        try:
            raw = base64.b64decode(data_url.split(',', 1)[1])
        except Exception as e:
            return {'ok': False, 'error': f'이미지를 읽지 못했습니다 ({e})'}
        db.add_photo_bytes(item_id, raw, ext)
        return {'ok': True}

    def remove_photo(self, photo_id):
        db.remove_photo(photo_id)
        return {'ok': True}

    # ── 내보내기 ─────────────────────────────────────

    def export_word(self, month, supplier, item_ids=None):
        """월별 보고서를 만든다. item_ids를 주면 그 품목만 담는다."""
        _ensure_report_writers()
        if not supplier:
            return {'ok': False,
                    'error': '업체명이 비어 있습니다. “입고 정보”에서 먼저 지정하세요'}
        rows = db.get_supplier_report_rows(month, supplier)
        if not rows:
            return {'ok': False, 'error': f'{supplier}의 {month} 품목이 없습니다'}

        picked = None
        if item_ids:
            picked = set(item_ids)
            rows = [r for r in rows if r['id'] in picked]
            if not rows:
                return {'ok': False, 'error': '고른 품목이 이 달에 없습니다'}

        # 사진이 증빙이므로, 사진이 없는 품목은 기본적으로 보고서에서 뺀다
        skipped = 0
        if db.load_config().get('exclude_no_photo', True):
            with_photo = [r for r in rows if r.get('photos')]
            skipped = len(rows) - len(with_photo)
            if not with_photo:
                where = '고른 품목' if picked else f'{supplier}의 {month} 품목'
                return {'ok': False,
                        'error': f'{where}에 사진이 하나도 없습니다.\n'
                                 '사진을 붙이거나, 설정에서 “사진 없는 품목 빼기”를 끄세요.'}
            rows = with_photo

        path = self._window.create_file_dialog(
            webview.SAVE_DIALOG,
            save_filename=excel_filename(month, supplier),
            file_types=('Excel 파일 (*.xlsx)', 'Word 문서 (*.docx)')
        )
        if not path:
            return {'ok': True, 'cancelled': True}
        if isinstance(path, (list, tuple)):
            path = path[0]
        if not path.lower().endswith(('.xlsx', '.docx')):
            path += '.xlsx'

        try:
            photo_dir = os.path.join(db._get_data_dir(), 'photos')
            inspector = db.get_inspector()
            build = (create_inspection_report if path.lower().endswith('.docx')
                     else create_excel_report)
            build(month, supplier, rows, path, photo_dir,
                  inspector_name=inspector['name'],
                  signature_path=inspector['signature_path'])
            return {'ok': True, 'path': path, 'count': len(rows), 'skipped': skipped}
        except Exception:
            return {'ok': False, 'error': traceback.format_exc(limit=2)}


def main():
    # 실제 화면을 그릴 준비(공유 폴더 연결 등)가 끝날 때까지는 몇 초 걸릴 수 있다.
    # 그동안 창이 아예 없으면 "켜지긴 한 건가" 싶으므로, 로딩 화면을 먼저 보여주고
    # 뒤에서 순서대로 불러온 뒤 같은 창에서 진짜 화면으로 넘어간다.
    #
    # 창을 두 개(로딩창 + 본 창) 만들면 WebView2를 두 번 띄우는 셈이라 오히려
    # 시작이 더 느려지고, 그동안 "응답 없음"으로 보일 수 있다. 창 하나만 만들고
    # load_url()로 내용만 바꾼다 — js_api는 그대로 이어진다.
    api = Api()
    window = webview.create_window(
        '검수보고서 생성기',
        os.path.join(_ui_dir(), 'splash.html'),
        js_api=api,
        width=1240, height=820, min_size=(1020, 660),
        background_color='#F6F7F9',   # splash.html·style.css의 --bg와 동일 — 전환 시 안 번쩍이게
    )
    api._window = window

    def on_closing():
        if db:
            db.flush()          # 종료 전에 저장을 확실히 마무리
        return True

    window.events.closing += on_closing

    def report(pct, label):
        try:
            window.evaluate_js(f'window.setStep && window.setStep({pct}, {json.dumps(label)})')
        except Exception:
            pass          # 창이 이미 닫혔다면 무시

    def boot():
        try:
            _load_backend(report)
            window.load_url(os.path.join(_ui_dir(), 'index.html'))
        except Exception:
            err = traceback.format_exc(limit=6)
            try:
                window.evaluate_js(f'window.setError && window.setError({json.dumps(err)})')
            except Exception:
                pass

    webview.start(boot)


if __name__ == '__main__':
    main()
