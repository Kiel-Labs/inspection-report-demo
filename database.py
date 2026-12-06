import sqlite3
import os
import sys
import json
import re
import shutil
import threading
import uuid
from datetime import datetime


def _local_default_dir():
    """이 PC의 기본 저장 폴더

    exe로 실행할 때 __file__은 실행할 때마다 새로 만들어졌다가 종료 시
    삭제되는 임시 폴더를 가리킨다. 그 안에 저장하면 데이터가 남지 않으므로
    사용자 계정 폴더를 쓴다.
    """
    if getattr(sys, 'frozen', False):
        if os.name == 'nt':
            root = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        elif sys.platform == 'darwin':
            root = os.path.expanduser('~/Library/Application Support')
        else:
            root = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
        return os.path.join(root, '검수보고서')
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')


def _config_path():
    """설정 파일은 저장 폴더가 어디로 바뀌든 항상 이 PC에 둔다"""
    local = _local_default_dir()
    os.makedirs(local, exist_ok=True)
    return os.path.join(local, 'config.json')


def load_config():
    try:
        with open(_config_path(), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    with open(_config_path(), 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# 공용 컴퓨터의 검수보고서 저장소 (처음 실행할 때 이 폴더를 쓴다)
DEFAULT_SHARED_DIR = r'\\EXAMPLE-SERVER\SharedFolder\InspectionReports'

# 네트워크 폴더가 응답하지 않을 때 이만큼만 기다린다.
# 연결돼 있으면 곧바로 끝나고, 끊겼을 때 시작이 지연되는 시간을 정한다.
PROBE_TIMEOUT = 3


UPDATE_DIRNAME = 'Update'
_SETUP_RE = re.compile(r'InspectionReport_Setup(?:[_\-]?v?([\d.]+))?\.exe$', re.I)


def _version_tuple(text):
    parts = re.sub(r'^v', '', str(text or ''), flags=re.I).split('.')
    out = []
    for p in parts:
        try:
            out.append(int(p))
        except ValueError:
            break
    return tuple(out) or (0,)


def _installer_product_version(path):
    """고정 이름 설치 파일의 Windows 제품 버전을 읽는다."""
    if os.name != 'nt':
        return None
    try:
        import ctypes
        from ctypes import wintypes

        size = ctypes.windll.version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        data = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(path, 0, size, data):
            return None
        ptr = ctypes.c_void_p()
        length = wintypes.UINT()
        if not ctypes.windll.version.VerQueryValueW(
                data, r'\VarFileInfo\Translation', ctypes.byref(ptr), ctypes.byref(length)):
            return None
        translations = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort))
        for i in range(0, int(length.value) * 2, 2):
            lang, codepage = translations[i], translations[i + 1]
            key = fr'\StringFileInfo\{lang:04X}{codepage:04X}\ProductVersion'
            if ctypes.windll.version.VerQueryValueW(data, key, ctypes.byref(ptr), ctypes.byref(length)) and length.value:
                return ctypes.wstring_at(ptr, length.value).strip('\x00 \t\r\n')
    except Exception:
        return None
    return None


def find_update(current_version):
    """공유 폴더의 'Update' 폴더에서 더 새로운 설치 파일을 찾는다

    연구원들이 각자 내려받을 필요 없이, 담당자가 새 설치 파일을 한 번
    올려두면 모두에게 알림이 뜬다.

    폴더 이름은 예전엔 '업데이트'(한글)였는데, 영문 폴더명이 낫겠다는
    요청으로 'Update'로 바꿨다. 이미 배포된 구버전은 여전히 '업데이트'
    폴더만 찾으므로, 다들 이 이름을 아는 버전으로 넘어갈 때까지는
    새 설치 파일을 두 폴더 모두에 올려 둘 것 — 담당자에게 전달했다.
    """
    update_dir = os.path.join(_get_data_dir(), UPDATE_DIRNAME)
    if not os.path.isdir(update_dir):
        return None

    now = _version_tuple(current_version)
    best = None
    try:
        names = os.listdir(update_dir)
    except OSError:
        return None

    for name in names:
        m = _SETUP_RE.match(name)
        if not m:
            continue
        version_text = m.group(1) or _installer_product_version(os.path.join(update_dir, name))
        if not version_text:
            continue
        ver = _version_tuple(version_text)
        if ver > now and (best is None or ver > best[0]):
            best = (ver, version_text, os.path.join(update_dir, name))

    if not best:
        return None
    return {'version': best[1], 'path': best[2]}


def signature_path():
    """서명 그림은 공용 저장소에 두어 어느 PC에서 열어도 같은 검수자가 보이게 한다"""
    return os.path.join(_get_data_dir(), 'signature.png')


def _inspector_config_path():
    return os.path.join(_get_data_dir(), 'inspector.json')


def _load_inspector_cfg():
    try:
        with open(_inspector_config_path(), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_inspector_cfg(cfg):
    with open(_inspector_config_path(), 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _migrate_inspector_to_shared():
    """예전에는 검수자 이름·서명을 이 PC에만 저장했다.

    공용 저장소로 옮겨야 다른 연구원 PC에서도 같은 검수자가 보인다.
    이미 공용 저장소에 있으면(=이미 옮겼으면) 아무 일도 하지 않는다.
    """
    shared_sig = signature_path()
    old_sig = os.path.join(_local_default_dir(), 'signature.png')
    old_name = load_config().get('inspector_name', '')

    if os.path.exists(shared_sig) or _load_inspector_cfg().get('name'):
        return  # 이미 공용 저장소 기준으로 쓰고 있음

    if os.path.exists(old_sig) and os.path.abspath(old_sig) != os.path.abspath(shared_sig):
        shutil.copy2(old_sig, shared_sig)
    if old_name:
        cfg = _load_inspector_cfg()
        cfg['name'] = old_name
        _save_inspector_cfg(cfg)


def get_inspector():
    cfg = _load_inspector_cfg()
    path = signature_path()
    return {
        'name': cfg.get('name', ''),
        'has_signature': os.path.exists(path),
        'signature_path': path if os.path.exists(path) else None,
    }


def set_inspector_name(name):
    cfg = _load_inspector_cfg()
    cfg['name'] = (name or '').strip()
    _save_inspector_cfg(cfg)
    _schedule_mirror_sync()


def _remove_signature_background(img):
    """서명 사진의 배경만 투명하게 지운다.

    모서리 네 곳에서 시작해 그 색과 이어진 부분만 지운다 — 종이 배경은
    지워지고, 거기서 떨어진 서명 획·도장 잉크는 안 지워진다(아이콘 배경을
    지울 때와 같은 방법, `icon.ico` 만들 때 쓴 것과 동일).
    이미 투명한 PNG를 올려도 해가 되지 않는다(이미 투명한 픽셀은
    "모서리 색과 다름"으로 처리돼 그대로 남는다).

    엑셀 보고서에서 '(인)' 글자 위에 서명을 겹쳐 찍는데, 배경이 안
    지워진 채로 올리면 흰 사각형이 그 글자를 통째로 가려 버린다.
    """
    from PIL import ImageDraw
    img = img.convert('RGBA')
    w, h = img.size
    if w < 2 or h < 2:
        return img
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        try:
            ImageDraw.floodfill(img, seed, (0, 0, 0, 0), thresh=40)
        except Exception:
            pass          # 서명 하나 때문에 등록 자체가 막히지는 않는다
    return img


def _save_signature_image(img):
    from PIL import Image
    dest = signature_path()
    img = _remove_signature_background(img)
    img.thumbnail((900, 900), Image.LANCZOS)
    img.save(dest, format='PNG')
    _schedule_mirror_sync()
    return dest


def set_signature(source_path):
    """서명 그림을 등록한다. 모서리와 이어진 배경은 자동으로 투명하게 지운다."""
    from PIL import Image
    with Image.open(source_path) as img:
        return _save_signature_image(img)


def set_signature_bytes(data):
    """캡처해서 Ctrl+V로 붙여넣은 서명 그림을 등록한다"""
    import io
    from PIL import Image
    with Image.open(io.BytesIO(data)) as img:
        return _save_signature_image(img)


def clear_signature():
    path = signature_path()
    if os.path.exists(path):
        os.remove(path)
    local = os.path.join(_local_default_dir(), 'signature.png')
    if os.path.abspath(local) != os.path.abspath(path) and os.path.exists(local):
        try:
            os.remove(local)
        except OSError:
            pass
    _schedule_mirror_sync()


def _prepare_dir(path):
    """폴더를 만들고 실제로 쓸 수 있는지 확인한다 (네트워크 폴더 대비)"""
    os.makedirs(path, exist_ok=True)
    os.makedirs(os.path.join(path, 'photos'), exist_ok=True)
    # 새 설치 파일을 올려둘 자리를 미리 만들어 둔다
    os.makedirs(os.path.join(path, UPDATE_DIRNAME), exist_ok=True)
    probe = os.path.join(path, '.write_test')
    with open(probe, 'w') as f:
        f.write('ok')
    os.remove(probe)
    return path


def _prepare_dir_timed(path, timeout=PROBE_TIMEOUT):
    """시간 제한을 두고 폴더를 확인한다.

    끊긴 네트워크 폴더는 응답까지 수십 초가 걸릴 수 있어, 그대로 기다리면
    앱이 멈춘 것처럼 보인다. 제한 시간을 넘기면 포기하고 이 PC로 넘어간다.
    """
    result = {}

    def probe():
        try:
            result['dir'] = _prepare_dir(path)
        except Exception as e:
            result['error'] = e

    t = threading.Thread(target=probe, daemon=True)
    t.start()
    t.join(timeout)

    if 'dir' in result:
        return result['dir']
    if 'error' in result:
        raise result['error']
    raise TimeoutError(f'{timeout}초 안에 응답하지 않았습니다')


# 확정된 저장 폴더와, 공유 폴더를 못 써서 이 PC로 되돌아왔을 때의 사유
_DATA_DIR = None
_FALLBACK_REASON = None
_mirror_lock = threading.Lock()
_mirror_thread = None
_mirror_pending = False


def _is_network_storage(path):
    """자동 미러를 적용할 공용 컴퓨터 경로인지 판별한다."""
    return os.name == 'nt' and str(path or '').startswith('\\\\')


def _sync_shared_to_local(shared_path=None):
    """공용 저장소를 이 PC의 미러에 안전하게 복제한다.

    SQLite 파일을 단순 복사하지 않고 backup API로 읽어 WAL 상태에서도
    일관된 스냅샷을 만든다. 네트워크가 끊겨도 동기화 실패가 본 작업을
    막지 않도록 모든 예외는 삼킨다.
    """
    shared_path = shared_path or _DATA_DIR
    local_path = _local_default_dir()
    if (not shared_path or not _is_network_storage(shared_path)
            or os.path.abspath(shared_path) == os.path.abspath(local_path)):
        return False
    source_db = os.path.join(shared_path, 'inspection.db')
    if not os.path.isfile(source_db):
        return False

    os.makedirs(local_path, exist_ok=True)
    os.makedirs(os.path.join(local_path, 'photos'), exist_ok=True)
    source = target = None
    temp_db = os.path.join(local_path, 'inspection.db.mirror.tmp')
    try:
        source = sqlite3.connect(
            f"file:{source_db}?mode=ro", uri=True, timeout=3,
            check_same_thread=False)
        target = sqlite3.connect(temp_db, timeout=3)
        source.backup(target)
        target.close()
        target = None
        os.replace(temp_db, os.path.join(local_path, 'inspection.db'))

        src_photos = os.path.join(shared_path, 'photos')
        dst_photos = os.path.join(local_path, 'photos')
        if os.path.isdir(src_photos):
            for name in os.listdir(src_photos):
                src = os.path.join(src_photos, name)
                dst = os.path.join(dst_photos, name)
                if os.path.isfile(src):
                    try:
                        if (not os.path.exists(dst)
                                or os.path.getsize(src) != os.path.getsize(dst)
                                or os.path.getmtime(src) > os.path.getmtime(dst)):
                            shutil.copy2(src, dst)
                    except OSError:
                        pass
        for name in ('signature.png', 'inspector.json'):
            src = os.path.join(shared_path, name)
            dst = os.path.join(local_path, name)
            if os.path.isfile(src):
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass
            elif os.path.exists(dst):
                try:
                    os.remove(dst)
                except OSError:
                    pass
        return True
    except Exception:
        return False
    finally:
        for conn in (source, target):
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        try:
            if os.path.exists(temp_db):
                os.remove(temp_db)
        except OSError:
            pass


def _mirror_worker(shared):
    """연속 저장이 들어와도 마지막 커밋까지 빠짐없이 미러에 반영한다."""
    global _mirror_thread, _mirror_pending
    while True:
        with _mirror_lock:
            _mirror_pending = False
        _sync_shared_to_local(shared)
        with _mirror_lock:
            if _mirror_pending:
                continue
            _mirror_thread = None
            return


def _schedule_mirror_sync():
    """저장 직후 미러를 비동기로 갱신해 화면을 막지 않는다.

    이미 복제 중이면 pending 표시를 남겨 현재 복제가 끝난 직후 한 번 더
    실행한다. 따라서 짧은 시간에 여러 품목을 저장해도 마지막 커밋이
    로컬 미러에서 빠지지 않는다.
    """
    global _mirror_thread, _mirror_pending
    shared = _DATA_DIR
    if (not shared or not _is_network_storage(shared)
            or os.path.abspath(shared) == os.path.abspath(_local_default_dir())):
        return
    with _mirror_lock:
        if _mirror_thread and _mirror_thread.is_alive():
            _mirror_pending = True
            return
        _mirror_thread = threading.Thread(
            target=_mirror_worker, args=(shared,), daemon=True,
            name='inspection-local-mirror')
        _mirror_thread.start()


def _wait_for_mirror(timeout=5):
    """종료·테스트 시 진행 중인 로컬 미러를 제한 시간 동안 기다린다."""
    with _mirror_lock:
        thread = _mirror_thread
    if thread and thread is not threading.current_thread():
        thread.join(timeout)
    return not thread or not thread.is_alive()


def _resolve_data_dir():
    """설정된 폴더를 쓰되, 접근할 수 없으면 이 PC 폴더로 되돌린다.

    공유 폴더를 쓰는 도중 공용 PC가 꺼져 있어도 앱은 떠야 하므로
    조용히 실패하지 않고 사유를 남긴다.
    """
    global _FALLBACK_REASON
    cfg = load_config()
    configured = cfg.get('data_dir')

    # 아직 정한 적이 없으면 공용 저장소를 먼저 시도한다
    if configured is None and os.name == 'nt':
        configured = DEFAULT_SHARED_DIR

    if configured:
        try:
            return _prepare_dir_timed(configured)
        except Exception as e:
            _FALLBACK_REASON = (
                f'공유 폴더에 접근할 수 없어 이 PC에 저장합니다.\n{configured}\n({e})\n'
                '연결되면 오른쪽 아래 저장 위치에서 다시 지정하세요.')

    return _prepare_dir(_local_default_dir())


def _get_data_dir():
    """데이터 저장 폴더 경로 반환"""
    global _DATA_DIR
    if _DATA_DIR is None:
        _DATA_DIR = _resolve_data_dir()
    return _DATA_DIR


def storage_status():
    """현재 저장 위치 상태 (설정 화면 표시용)"""
    current = _get_data_dir()
    mirror_db = os.path.join(_local_default_dir(), 'inspection.db')
    mirror_exists = os.path.isfile(mirror_db)
    mirror_updated_at = None
    if mirror_exists:
        try:
            mirror_updated_at = datetime.fromtimestamp(
                os.path.getmtime(mirror_db)).isoformat(timespec='seconds')
        except OSError:
            pass
    return {
        'data_dir': current,
        'is_shared': os.path.abspath(current) != os.path.abspath(_local_default_dir()),
        'local_dir': _local_default_dir(),
        'fallback_reason': _FALLBACK_REASON,
        'db_path': get_db_path(),
        'local_mirror': _local_default_dir(),
        'mirror_exists': mirror_exists,
        'mirror_updated_at': mirror_updated_at,
    }


def set_data_dir(path, migrate=True):
    """저장 폴더를 바꾼다.

    새 폴더가 비어 있으면 지금까지의 자료를 옮겨 담아, 공유 폴더로
    전환할 때 이제까지 입력한 내용이 사라지지 않게 한다.
    """
    global _DATA_DIR, _FALLBACK_REASON

    path = path.strip()
    # UNC 경로(\\서버\공유)는 abspath가 망가뜨리므로 그대로 둔다
    if not path.startswith('\\\\'):
        path = os.path.abspath(os.path.expanduser(path))
    _prepare_dir_timed(path)                # 쓸 수 없으면 여기서 예외

    old_dir = _get_data_dir()
    moved = 0
    if migrate and os.path.abspath(old_dir) != path:
        if not os.path.exists(os.path.join(path, 'inspection.db')):
            src_db = os.path.join(old_dir, 'inspection.db')
            if os.path.exists(src_db):
                shutil.copy2(src_db, os.path.join(path, 'inspection.db'))
                src_photos = os.path.join(old_dir, 'photos')
                dst_photos = os.path.join(path, 'photos')
                for name in os.listdir(src_photos) if os.path.isdir(src_photos) else []:
                    src = os.path.join(src_photos, name)
                    if os.path.isfile(src) and not os.path.exists(os.path.join(dst_photos, name)):
                        shutil.copy2(src, os.path.join(dst_photos, name))
                        moved += 1

    cfg = load_config()
    cfg['data_dir'] = path
    save_config(cfg)

    close_connection()          # 이전 위치의 연결을 놓아준다
    _DATA_DIR = path
    _FALLBACK_REASON = None
    init_db()
    return {'data_dir': path, 'photos_copied': moved}


def use_local_dir():
    """이 PC 폴더로 되돌린다

    빈 값이 아니라 경로를 명시해 둔다. 키를 지우면 '아직 정한 적 없음'으로
    취급되어 다음 실행에서 다시 공유 폴더를 잡는다.
    """
    global _DATA_DIR, _FALLBACK_REASON
    cfg = load_config()
    cfg['data_dir'] = _local_default_dir()
    save_config(cfg)
    close_connection()
    _DATA_DIR = _prepare_dir(_local_default_dir())
    _FALLBACK_REASON = None
    init_db()
    return {'data_dir': _DATA_DIR}


def get_db_path():
    return os.path.join(_get_data_dir(), 'inspection.db')


class _SharedConnection:
    """close()를 무시해 연결을 재사용하게 하는 래퍼.

    네트워크 폴더에서는 파일을 여닫는 것만으로 수십~수백 ms가 든다.
    화면을 한 번 그릴 때마다 스무 번 넘게 연결하던 것을 한 번으로 줄인다.
    실제 닫기는 close_connection()에서만 한다.
    """

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def execute(self, sql, parameters=()):
        """공유 연결이 끊긴 읽기 요청은 최신 로컬 미러에서 다시 읽는다.

        오프라인 저장까지 자동 허용하면 나중에 공용 DB와 충돌할 수 있으므로
        SELECT/PRAGMA/WITH 같은 조회만 안전하게 전환한다.
        """
        try:
            return self._real.execute(sql, parameters)
        except (sqlite3.Error, OSError) as error:
            statement = str(sql or '').lstrip().upper()
            is_read = statement.startswith(('SELECT', 'PRAGMA', 'WITH'))
            if (is_read and _is_connection_error(error)
                    and _can_fallback_to_local_mirror()):
                return _activate_local_mirror(error).execute(sql, parameters)
            raise

    def commit(self):
        self._real.commit()
        _schedule_mirror_sync()

    def close(self):
        pass

    def _really_close(self):
        try:
            self._real.close()
        except Exception:
            pass


_conn_lock = threading.RLock()
_shared_conn = None
_shared_path = None


def get_connection():
    """열려 있는 연결을 재사용한다 (저장 위치가 바뀌면 새로 연다)"""
    global _shared_conn, _shared_path
    path = get_db_path()

    with _conn_lock:
        if _shared_conn is not None and _shared_path == path:
            return _shared_conn
        if _shared_conn is not None:
            _shared_conn._really_close()

        # 동시에 저장할 때 곧바로 실패하지 않고 상대가 끝날 때까지 기다린다
        real = sqlite3.connect(path, timeout=15, check_same_thread=False)
        real.row_factory = sqlite3.Row
        real.execute("PRAGMA foreign_keys = ON")
        real.execute("PRAGMA busy_timeout = 15000")

        _shared_conn = _SharedConnection(real)
        _shared_path = path
        return _shared_conn


def close_connection():
    """열린 연결을 실제로 닫는다 (저장 위치 변경·종료 시)"""
    global _shared_conn, _shared_path
    with _conn_lock:
        if _shared_conn is not None:
            _shared_conn._really_close()
        _shared_conn = None
        _shared_path = None


def _can_fallback_to_local_mirror():
    return (_is_network_storage(_DATA_DIR)
            and os.path.isfile(os.path.join(_local_default_dir(), 'inspection.db')))


def _is_connection_error(error):
    message = str(error or '').lower()
    return any(token in message for token in (
        'disk i/o', 'unable to open', 'cannot operate on a closed',
        'network', 'transport endpoint', 'device is not ready',
    ))


def _activate_local_mirror(error):
    """공용 조회 실패 시 설정은 유지하고 이번 실행만 로컬 미러로 전환한다."""
    global _DATA_DIR, _FALLBACK_REASON
    shared = _DATA_DIR
    close_connection()
    _DATA_DIR = _prepare_dir(_local_default_dir())
    _FALLBACK_REASON = (
        '공유 폴더 연결이 끊겨 이 PC의 최신 미러를 표시합니다.\n'
        f'{shared}\n({error})\n'
        '공유 폴더가 복구되면 프로그램을 다시 실행하거나 저장 위치를 다시 적용하세요.')
    return get_connection()


def init_db():
    """DB 초기화 (테이블 생성)"""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            month TEXT NOT NULL,
            supplier TEXT,
            supply_amount INTEGER DEFAULT 0,
            vat INTEGER DEFAULT 0,
            total_amount INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id INTEGER NOT NULL,
            no INTEGER,
            date TEXT DEFAULT '',
            name TEXT,
            purchaser TEXT DEFAULT '',
            packing TEXT DEFAULT '',
            quantity INTEGER DEFAULT 0,
            unit TEXT DEFAULT 'ea',
            unit_price INTEGER DEFAULT 0,
            subtotal INTEGER DEFAULT 0,
            FOREIGN KEY (transaction_id) REFERENCES transactions(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
        );

        -- 사업자등록번호로 업체를 기억해 두면 다음 명세서부터 자동 인식된다
        CREATE TABLE IF NOT EXISTS supplier_registry (
            biz_no TEXT PRIMARY KEY,
            supplier TEXT NOT NULL
        );

        -- 재료비 참고 예산은 공용 DB에 한 건으로 저장한다.
        CREATE TABLE IF NOT EXISTS budget_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            research_material_budget INTEGER NOT NULL DEFAULT 100000000,
            project_total_budget INTEGER NOT NULL DEFAULT 200000000,
            annual_budget_json TEXT NOT NULL DEFAULT '[20000000,30000000,25000000,25000000]',
            source_name TEXT NOT NULL DEFAULT '예산계획서_예시.xlsx',
            updated_at TEXT NOT NULL
        );
    """)

    # 예전 버전 DB에 없던 컬럼 보충
    cols = {r['name'] for r in conn.execute("PRAGMA table_info(items)")}
    for col in ('packing', 'date', 'purchaser'):
        if col not in cols:
            conn.execute(f"ALTER TABLE items ADD COLUMN {col} TEXT DEFAULT ''")

    tcols = {r['name'] for r in conn.execute("PRAGMA table_info(transactions)")}
    if 'biz_no' not in tcols:
        conn.execute("ALTER TABLE transactions ADD COLUMN biz_no TEXT DEFAULT ''")

    # 예산 대시보드는 기존 DB에도 계획서 기준 열을 안전하게 추가한다.
    bcols = {r['name'] for r in conn.execute("PRAGMA table_info(budget_settings)")}
    for col, definition in (
        ('project_total_budget', 'INTEGER NOT NULL DEFAULT 200000000'),
        ('annual_budget_json', "TEXT NOT NULL DEFAULT '[20000000,30000000,25000000,25000000]'"),
        ('source_name', "TEXT NOT NULL DEFAULT '예산계획서_예시.xlsx'"),
    ):
        if col not in bcols:
            conn.execute(f"ALTER TABLE budget_settings ADD COLUMN {col} {definition}")
    conn.execute("""
        INSERT OR IGNORE INTO budget_settings
            (id, research_material_budget, project_total_budget,
             annual_budget_json, source_name, updated_at)
        VALUES (1, 100000000, 200000000,
                '[20000000,30000000,25000000,25000000]',
                '예산계획서_예시.xlsx', ?)
    """, (datetime.now().isoformat(),))
    conn.commit()
    conn.close()

    # 공용 저장소로 시작한 경우 commit()이 예약한 복제가 끝날 때까지
    # 기다려, 앱이 뜰 때부터 이 PC에 최신 스냅샷이 있도록 한다.
    if _is_network_storage(_DATA_DIR):
        _wait_for_mirror(10)

    try:
        _migrate_inspector_to_shared()
    except Exception:
        pass  # 검수자 정보 이전은 부가 기능 — 실패해도 앱은 떠야 한다


def flush():
    """종료 직전 저장 상태를 확실히 마무리한다.

    입력은 그때그때 커밋되지만, 종료 시 한 번 더 디스크에 반영해
    갑작스러운 종료에도 내용이 남도록 한다.
    """
    try:
        conn = get_connection()
        conn.execute("PRAGMA wal_checkpoint(FULL)")
        conn.execute("PRAGMA optimize")
        conn.commit()
        close_connection()       # 파일 잠금을 놓아 다른 연구원이 바로 쓸 수 있게
        _wait_for_mirror(5)
        return True
    except Exception:
        return False


def amounts(quantity, unit_price):
    """수량·단가로 공급가액/부가세액(10%)/총액 산출"""
    supply = int(quantity or 0) * int(unit_price or 0)
    vat = round(supply * 0.1)
    return supply, vat, supply + vat


def save_transaction(data):
    """거래 + 품목 일괄 저장. 거래 ID 반환."""
    date = data.get('date', '')
    month = date[:7] if len(date) >= 7 else ''

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO transactions
            (date, month, supplier, biz_no, supply_amount, vat, total_amount, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        date, month,
        data.get('supplier', ''),
        data.get('biz_no', ''),
        data.get('supply_amount', 0),
        data.get('vat', 0),
        data.get('total_amount', 0),
        datetime.now().isoformat(),
    ))
    txn_id = cursor.lastrowid

    for item in data.get('items', []):
        supply, _, _ = amounts(item.get('quantity', 0), item.get('unit_price', 0))
        cursor.execute("""
            INSERT INTO items
                (transaction_id, no, date, name, purchaser, packing, quantity, unit, unit_price, subtotal)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            txn_id,
            item.get('no', 0),
            item.get('date') or date,
            item.get('name', ''),
            item.get('purchaser', ''),
            item.get('packing', ''),
            item.get('quantity', 0),
            item.get('unit', 'ea'),
            item.get('unit_price', 0),
            supply,
        ))

    conn.commit()
    conn.close()
    return txn_id


# 한 번에 가져온 자료는 한 달로 묶는다.
# 월말 마감분에 지난달 입고가 섞여 있어도 그 달 보고서에 함께 담는다
# (품목별 입고일자는 표에 그대로 표시된다).
_ITEM_MONTH = "t.month"


def get_months():
    """저장된 모든 월 목록 반환 (내림차순)"""
    conn = get_connection()
    rows = conn.execute(
        "SELECT DISTINCT month AS m FROM transactions WHERE month <> '' ORDER BY m DESC"
    ).fetchall()
    conn.close()
    return [r['m'] for r in rows]


def get_budget_dashboard():
    """재료비 예산과 월별 총액을 한 번에 반환한다.

    발주 목록의 거래 월(t.month)을 기준으로 집계한다. 화면에서 품목마다
    다시 조회하지 않도록 월별 지출과 전체 지출을 단일 쿼리로 계산한다.
    금액은 보고서 총액과 맞추기 위해 공급가액 + 10% 부가세(반올림)다.
    """
    conn = get_connection()
    setting = conn.execute("""
        SELECT research_material_budget AS budget, project_total_budget,
               annual_budget_json, source_name, updated_at
        FROM budget_settings WHERE id = 1
    """).fetchone()
    rows = conn.execute("""
        SELECT t.month AS month,
               COALESCE(SUM(
                   i.quantity * i.unit_price
                   + CAST(ROUND(i.quantity * i.unit_price * 0.1, 0) AS INTEGER)
               ), 0) AS spent,
               COUNT(DISTINCT i.id) AS item_count
        FROM transactions t
        LEFT JOIN items i ON i.transaction_id = t.id
        WHERE t.month <> ''
        GROUP BY t.month
        ORDER BY t.month
    """).fetchall()
    conn.close()

    monthly = [dict(r) for r in rows]
    spent = sum(int(r['spent'] or 0) for r in monthly)
    budget = int(setting['budget'] if setting else 0)
    project_total = int(setting['project_total_budget'] if setting else 0)
    try:
        annual = json.loads(setting['annual_budget_json']) if setting else []
        annual = [int(v or 0) for v in annual]
    except (TypeError, ValueError, json.JSONDecodeError):
        annual = []
    return {
        'budget': budget,
        'project_total_budget': project_total,
        'annual_budget': annual,
        'source_name': setting['source_name'] if setting else '',
        'updated_at': setting['updated_at'] if setting else None,
        'spent': spent,
        'balance': budget - spent,
        'has_budget': bool(budget),
        'monthly': monthly,
    }


def set_research_material_budget(amount):
    """재료비 참고 예산을 저장하고 저장된 금액을 반환한다."""
    # API를 거치지 않는 테스트·향후 호출에서도 '50,000,000원'을 받을 수 있게
    # 금액 계층에서 숫자만 추출한다.
    digits = re.sub(r'[^\d]', '', str(amount or ''))
    amount = max(0, int(digits or 0))
    conn = get_connection()
    conn.execute("""
        INSERT INTO budget_settings (id, research_material_budget, updated_at)
        VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            research_material_budget = excluded.research_material_budget,
            updated_at = excluded.updated_at
    """, (amount, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    return amount


def get_transactions_by_month(month):
    """해당 월의 거래 목록 반환"""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transactions WHERE month = ? ORDER BY date",
        (month,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_items(transaction_id):
    """거래의 품목 목록 반환. 사진 개수까지 한 번에 가져온다.

    품목마다 사진을 따로 조회하면 네트워크 폴더에서 눈에 띄게 느려진다.
    입고일자가 비어 있으면 거래 날짜로 채운다.
    """
    conn = get_connection()
    txn = conn.execute(
        "SELECT date FROM transactions WHERE id = ?", (transaction_id,)
    ).fetchone()
    rows = conn.execute("""
        SELECT i.*,
               (SELECT COUNT(*) FROM photos p WHERE p.item_id = i.id) AS photo_count
        FROM items i WHERE i.transaction_id = ? ORDER BY i.no
    """, (transaction_id,)).fetchall()
    conn.close()

    fallback = txn['date'] if txn else ''
    items = []
    for r in rows:
        item = dict(r)
        item['date'] = item.get('date') or fallback
        items.append(item)
    return items


def get_items_with_photos(transaction_id):
    """거래의 품목 + 사진 정보 반환 (사진을 한 번에 읽어 품목별로 묶는다)"""
    items = get_items(transaction_id)
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.* FROM photos p
        JOIN items i ON p.item_id = i.id
        WHERE i.transaction_id = ? ORDER BY p.id
    """, (transaction_id,)).fetchall()
    conn.close()

    by_item = {}
    for r in rows:
        by_item.setdefault(r['item_id'], []).append(dict(r))
    for item in items:
        item['photos'] = by_item.get(item['id'], [])
    return items


FREQUENT_SUPPLIERS = ['샘플상사A', '예시과학B', '가상화학C', '샘플랩D', '예시시약E']


def lookup_supplier(biz_no):
    """사업자등록번호로 업체명 찾기"""
    if not biz_no:
        return None
    conn = get_connection()
    row = conn.execute(
        "SELECT supplier FROM supplier_registry WHERE biz_no = ?", (biz_no,)
    ).fetchone()
    conn.close()
    return row['supplier'] if row else None


def remember_supplier(biz_no, supplier):
    """사업자등록번호 ↔ 업체명을 기억 (다음 명세서부터 자동 인식)"""
    if not biz_no or not supplier:
        return
    conn = get_connection()
    conn.execute(
        "INSERT INTO supplier_registry (biz_no, supplier) VALUES (?, ?)"
        " ON CONFLICT(biz_no) DO UPDATE SET supplier = excluded.supplier",
        (biz_no, supplier))
    conn.commit()
    conn.close()


def known_suppliers():
    """자주 쓰는 업체 + 지금까지 등록된 업체 (중복 없이)"""
    conn = get_connection()
    rows = conn.execute(
        "SELECT DISTINCT supplier FROM transactions WHERE supplier <> ''"
        " UNION SELECT supplier FROM supplier_registry"
    ).fetchall()
    conn.close()

    names = list(FREQUENT_SUPPLIERS)
    for r in rows:
        if r['supplier'] and r['supplier'] not in names:
            names.append(r['supplier'])
    return names


def get_supplier_items(supplier, month=None):
    """업체 품목을 반환한다. month가 있으면 해당 보고월만 조회한다."""
    conn = get_connection()
    sql = """
        SELECT i.id, i.name, i.purchaser, i.packing, i.quantity, i.unit_price,
               COALESCE(NULLIF(i.date, ''), t.date) AS date,
               t.month
        FROM items i JOIN transactions t ON i.transaction_id = t.id
        WHERE t.supplier = ?
    """
    params = [supplier]
    if month:
        sql += " AND t.month = ?"
        params.append(month)
    sql += """
        ORDER BY i.id
    """
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def existing_item_keys(supplier):
    """이미 들어와 있는 품목의 식별값 모음

    같은 업체에서 같은 날, 같은 품목을 같은 수량·단가로 받은 기록이
    있으면 중복으로 본다.
    """
    conn = get_connection()
    rows = conn.execute("""
        SELECT COALESCE(NULLIF(i.date, ''), t.date) AS d,
               i.name, i.quantity, i.unit_price
        FROM items i JOIN transactions t ON i.transaction_id = t.id
        WHERE t.supplier = ?
    """, (supplier,)).fetchall()
    conn.close()
    return {(r['d'], (r['name'] or '').strip(), r['quantity'], r['unit_price'])
            for r in rows}


def find_duplicate(date, supplier, total_amount):
    """같은 명세서를 이미 가져왔는지 확인 (날짜·업체·총액이 모두 같을 때)"""
    conn = get_connection()
    row = conn.execute(
        "SELECT id FROM transactions WHERE date = ? AND supplier = ? AND total_amount = ?",
        (date, supplier, total_amount)
    ).fetchone()
    conn.close()
    return row['id'] if row else None


def get_suppliers(month):
    """해당 월에 입고된 품목이 있는 업체 목록"""
    conn = get_connection()
    rows = conn.execute(f"""
        SELECT t.supplier,
               COUNT(DISTINCT t.id) AS txn_count,
               COALESCE(SUM(i.quantity * i.unit_price), 0) AS supply
        FROM transactions t LEFT JOIN items i ON i.transaction_id = t.id
        WHERE {_ITEM_MONTH} = ?
        GROUP BY t.supplier ORDER BY t.supplier
    """, (month,)).fetchall()
    conn.close()

    result = []
    for r in rows:
        supply = r['supply']
        result.append({'supplier': r['supplier'], 'txn_count': r['txn_count'],
                       'total': supply + round(supply * 0.1)})
    return result


def get_supplier_transactions(month, supplier):
    """해당 월에 입고된 품목이 있는 거래 목록"""
    conn = get_connection()
    rows = conn.execute(f"""
        SELECT DISTINCT t.* FROM transactions t
        LEFT JOIN items i ON i.transaction_id = t.id
        WHERE t.supplier = ? AND {_ITEM_MONTH} = ?
        ORDER BY t.date
    """, (supplier, month)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_month_items(month, supplier, transaction_id=None):
    """해당 월에 입고된 품목 (보고서·화면 공통)"""
    sql = f"""
        SELECT i.*, t.date AS txn_date,
               (SELECT COUNT(*) FROM photos p WHERE p.item_id = i.id) AS photo_count
        FROM items i JOIN transactions t ON i.transaction_id = t.id
        WHERE t.supplier = ? AND {_ITEM_MONTH} = ?
    """
    params = [supplier, month]
    if transaction_id:
        sql += " AND t.transaction_id_placeholder"
        sql = sql.replace("t.transaction_id_placeholder", "t.id = ?")
        params.append(transaction_id)

    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    items = []
    for r in rows:
        item = dict(r)
        item['date'] = item.get('date') or item['txn_date']
        items.append(item)
    items.sort(key=lambda i: (i['date'], i['id']))
    return items


def get_supplier_report_rows(month, supplier):
    """검수보고서용 행 목록: 입고일자순으로 품목을 펼쳐 사진까지 포함"""
    rows = get_month_items(month, supplier)
    if not rows:
        return []

    conn = get_connection()
    photos = conn.execute(f"""
        SELECT p.* FROM photos p
        JOIN items i ON p.item_id = i.id
        JOIN transactions t ON i.transaction_id = t.id
        WHERE t.supplier = ? AND {_ITEM_MONTH} = ? ORDER BY p.id
    """, (supplier, month)).fetchall()
    conn.close()

    by_item = {}
    for p in photos:
        by_item.setdefault(p['item_id'], []).append(dict(p))

    for item in rows:
        supply, vat, total = amounts(item['quantity'], item['unit_price'])
        item['supply_amount'] = supply
        item['vat'] = vat
        item['total_amount'] = total
        item['photos'] = by_item.get(item['id'], [])
    return rows


def create_transaction(date, supplier, month=None):
    """빈 거래 생성. 거래 ID 반환.

    month를 주면 그 달로 묶는다. 월말 마감분에 지난달 입고가 섞여 있어도
    한 보고서에 담기게 하려는 것이다.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO transactions (date, month, supplier, supply_amount, vat, total_amount, created_at)
        VALUES (?, ?, ?, 0, 0, 0, ?)
    """, (date, month or date[:7], supplier, datetime.now().isoformat()))
    txn_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return txn_id


def update_transaction(txn_id, date, supplier):
    """거래의 입고일자·업체명 수정

    등록번호가 있으면 업체명을 함께 기억해, 같은 업체의 다음 명세서를
    자동으로 알아보게 한다.
    """
    conn = get_connection()
    row = conn.execute("SELECT biz_no FROM transactions WHERE id = ?", (txn_id,)).fetchone()
    conn.execute(
        "UPDATE transactions SET date = ?, month = ?, supplier = ? WHERE id = ?",
        (date, date[:7], supplier, txn_id)
    )
    conn.commit()
    conn.close()

    if row and row['biz_no']:
        remember_supplier(row['biz_no'], supplier)


def add_item(transaction_id, **fields):
    """품목 추가 (수동 입력용). item_id 반환."""
    supply, _, _ = amounts(fields.get('quantity', 0), fields.get('unit_price', 0))
    conn = get_connection()
    cursor = conn.cursor()
    next_no = conn.execute(
        "SELECT COALESCE(MAX(no), 0) + 1 FROM items WHERE transaction_id = ?",
        (transaction_id,)
    ).fetchone()[0]
    cursor.execute("""
        INSERT INTO items
            (transaction_id, no, date, name, purchaser, packing, quantity, unit, unit_price, subtotal)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        transaction_id, next_no,
        fields.get('date', ''), fields.get('name', ''), fields.get('purchaser', ''),
        fields.get('packing', ''),
        fields.get('quantity', 0), fields.get('unit', 'ea'),
        fields.get('unit_price', 0), supply,
    ))
    item_id = cursor.lastrowid
    conn.commit()
    conn.close()
    recalc_transaction(transaction_id)
    return item_id


def delete_item(item_id):
    """품목 삭제 (사진도 함께)"""
    conn = get_connection()
    row = conn.execute("SELECT transaction_id FROM items WHERE id = ?", (item_id,)).fetchone()
    txn_id = row['transaction_id'] if row else None

    photo_dir = os.path.join(_get_data_dir(), 'photos')
    for photo in conn.execute("SELECT filename FROM photos WHERE item_id = ?", (item_id,)):
        path = os.path.join(photo_dir, photo['filename'])
        if os.path.exists(path):
            os.remove(path)

    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    if txn_id:
        recalc_transaction(txn_id)


def recalc_transaction(txn_id):
    """거래 합계를 품목 합에서 다시 산출한다.

    품목을 지우다 보면 그 입고 건에 품목이 하나도 안 남을 수 있다.
    그런 빈 입고 건을 그대로 두면 사이드바에 "0원"짜리 날짜 카드로
    남아 헷갈리므로, 품목이 없으면 입고 건 자체를 지운다.
    """
    conn = get_connection()
    row = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(quantity * unit_price), 0) AS supply "
        "FROM items WHERE transaction_id = ?", (txn_id,)
    ).fetchone()
    if row['n'] == 0:
        conn.execute("DELETE FROM transactions WHERE id = ?", (txn_id,))
        conn.commit()
        conn.close()
        return

    supply = row['supply']
    vat = round(supply * 0.1)
    conn.execute(
        "UPDATE transactions SET supply_amount = ?, vat = ?, total_amount = ? WHERE id = ?",
        (supply, vat, supply + vat, txn_id)
    )
    conn.commit()
    conn.close()


def get_photos(item_id):
    """품목의 사진 목록 반환"""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM photos WHERE item_id = ? ORDER BY id", (item_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_photo_bytes(item_id, data, ext):
    """사진 바이트를 압축해 앱 폴더에 저장하고 DB에 등록. photo_id 반환."""
    import io
    photo_dir = os.path.join(_get_data_dir(), 'photos')
    filename = f"{uuid.uuid4().hex}.jpg"
    dest = os.path.join(photo_dir, filename)

    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert('RGB')
            img.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE), Image.LANCZOS)
            img.save(dest, format='JPEG', quality=PHOTO_QUALITY, optimize=True)
    except Exception:
        with open(dest, 'wb') as f:
            f.write(data)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO photos (item_id, filename) VALUES (?, ?)",
        (item_id, filename)
    )
    photo_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return photo_id


def update_item(item_id, **fields):
    """품목 정보 수정. 공급가액(subtotal)은 수량×단가로 다시 산출한다."""
    allowed = {'no', 'date', 'name', 'purchaser', 'packing',
               'quantity', 'unit', 'unit_price'}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return

    conn = get_connection()
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        conn.close()
        return

    qty = updates.get('quantity', row['quantity'])
    price = updates.get('unit_price', row['unit_price'])
    updates['subtotal'] = amounts(qty, price)[0]

    set_clause = ', '.join(f'{k} = ?' for k in updates)
    conn.execute(f"UPDATE items SET {set_clause} WHERE id = ?",
                 list(updates.values()) + [item_id])
    conn.commit()
    txn_id = row['transaction_id']
    conn.close()
    recalc_transaction(txn_id)


def delete_transaction(transaction_id):
    """거래 삭제 (CASCADE로 품목+사진도 삭제)"""
    # 사진 파일도 삭제
    conn = get_connection()
    photos = conn.execute("""
        SELECT p.filename FROM photos p
        JOIN items i ON p.item_id = i.id
        WHERE i.transaction_id = ?
    """, (transaction_id,)).fetchall()

    photo_dir = os.path.join(_get_data_dir(), 'photos')
    for photo in photos:
        path = os.path.join(photo_dir, photo['filename'])
        if os.path.exists(path):
            os.remove(path)

    conn.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))
    conn.commit()
    conn.close()


# 보고서에 세로 5cm로 실리므로 그 이상 해상도는 파일만 키운다.
# 5cm는 200dpi로 인쇄해도 약 400px이면 충분해서, 여유를 두고도 이 정도면
# 화질 차이 없이 용량을 더 줄일 수 있다(여러 연구원이 매달 쌓는 사진이라
# 공유 폴더 용량에 누적으로 영향을 준다 — 사용 인원은 계속 늘어날 수 있다).
PHOTO_MAX_SIDE = 700
PHOTO_QUALITY = 68


def compress_photo(source_path, dest_path):
    """보고서용으로 사진을 축소·재압축해 저장. 실패하면 원본을 복사한다."""
    try:
        from PIL import Image, ImageOps
        with Image.open(source_path) as img:
            img = ImageOps.exif_transpose(img)   # 휴대폰 사진 회전 정보 반영
            img = img.convert('RGB')
            img.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE), Image.LANCZOS)
            img.save(dest_path, format='JPEG', quality=PHOTO_QUALITY, optimize=True)
        return True
    except Exception:
        shutil.copy2(source_path, dest_path)
        return False


def add_photo(item_id, source_path):
    """사진을 압축해 앱 폴더에 저장하고 DB에 등록. photo_id 반환."""
    photo_dir = os.path.join(_get_data_dir(), 'photos')
    filename = f"{uuid.uuid4().hex}.jpg"
    dest_path = os.path.join(photo_dir, filename)

    compress_photo(source_path, dest_path)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO photos (item_id, filename) VALUES (?, ?)",
        (item_id, filename)
    )
    photo_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return photo_id


def get_photo_path(filename):
    """사진 파일의 절대 경로 반환"""
    return os.path.join(_get_data_dir(), 'photos', filename)


def remove_photo(photo_id):
    """사진 삭제 (파일 + DB)"""
    conn = get_connection()
    row = conn.execute("SELECT filename FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if row:
        path = os.path.join(_get_data_dir(), 'photos', row['filename'])
        if os.path.exists(path):
            os.remove(path)
        conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        conn.commit()
    conn.close()


def get_all_data_for_month(month):
    """월별 전체 데이터 (거래 + 품목 + 사진) 반환. 내보내기용."""
    transactions = get_transactions_by_month(month)
    for txn in transactions:
        txn['items'] = get_items_with_photos(txn['id'])
    return transactions


# 앱 시작 시 DB 초기화.
# 공유 폴더가 잠시 끊겨 있어도 앱은 떠야 하므로, 실패하면 이 PC 폴더로 되돌린다.
try:
    init_db()
except Exception as _e:
    _FALLBACK_REASON = f'저장 폴더를 열 수 없어 이 PC에 저장합니다.\n({_e})'
    _DATA_DIR = _prepare_dir(_local_default_dir())
    init_db()
