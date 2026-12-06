"""pywebview는 js_api로 넘긴 객체(Api)의 공개 속성을 전부 재귀적으로 훑어
JS에서 부를 수 있는 다리를 만든다(webview.util.inject_pywebview의
get_functions). 예전에 Api.window에 pywebview 창 객체를 밑줄 없이 담아 둔 적이
있는데, window -> .native(WinForms Form) -> .AccessibilityObject.Bounds.Empty…
로 끝없이 재귀해 시작할 때마다 몇 초씩 "응답 없음"이 뜨는 원인이었다
(저장소 공개 전 정리로 원본 인수인계 문서는 제외됨).

같은 일이 다시 생기지 않도록, Api의 공개(밑줄 없는) 속성은 전부 메서드이거나
단순 값(None/문자열/숫자/불리언)이어야 한다는 걸 확인해 둔다.
"""
import unittest

import app


class _FakeHeavyObject:
    """실제 pywebview 창(.native.AccessibilityObject…)을 흉내 낸 자리표시자.
    이런 게 공개 속성에 담기면 pywebview가 재귀적으로 훑다가 사고가 난다."""


class ApiBridgeSafetyTests(unittest.TestCase):
    def test_public_attributes_are_methods_or_simple_values(self):
        # main()이 실제로 하는 것처럼, 생성 직후 무거운 객체(창)를 넣어 본다.
        # __init__ 시점의 None만 보고 넘어가면 이 함정을 못 잡는다.
        api = app.Api()
        api._window = _FakeHeavyObject()

        for name in dir(api):
            if name.startswith('_'):
                continue
            value = getattr(api, name)
            if callable(value):
                continue
            self.assertIsInstance(
                value, (type(None), str, int, float, bool),
                f"Api.{name}는 공개 속성인데 메서드도 단순 값도 아닙니다 "
                f"({type(value).__name__}). pywebview가 이 속성을 재귀적으로 "
                f"훑다가 무한 재귀에 빠질 수 있으니 밑줄을 붙이세요 "
                f"(self._{name}).")

    def test_source_never_assigns_public_window_attribute(self):
        """실제로 겪은 그 정확한 실수(self.window / api.window)가 다시
        들어오지 않았는지 소스 자체를 확인한다."""
        with open(app.__file__, encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('self.window', src)
        self.assertNotIn('api.window', src)


if __name__ == '__main__':
    unittest.main()
