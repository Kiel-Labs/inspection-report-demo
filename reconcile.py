"""발주 리스트의 짧은 품목명과 기존의 긴 품목명을 짝짓는다."""
import re

def _key(name):
    """이름 비교용 열쇠 — 띄어쓰기·구두점을 지운다"""
    return re.sub(r'[\s,./\-_()\[\]]+', '', str(name or '')).lower()


def build_pool(items):
    """이름 비교용 목록을 만든다 (한 번 짝지어진 품목은 다시 쓰지 않는다)"""
    return [{'item': it, 'key': _key(it['name']), 'used': False} for it in items]


def take_match(pool, name):
    """짧은 이름으로 긴 이름을 찾아 하나 집어 온다

    발주 리스트의 '멤브레인 필터'가 명세서의
    '멤브레인 필터 현대마이크로 PTFE100090D…'와 같은 물건임을 알아본다.
    """
    target = _key(name)
    if not target:
        return None

    for test in (lambda k: k == target,
                 lambda k: k.startswith(target),
                 lambda k: target in k,
                 lambda k: k in target):
        for entry in pool:
            if entry['used']:
                continue
            if test(entry['key']):
                entry['used'] = True
                return entry['item']
    return None
