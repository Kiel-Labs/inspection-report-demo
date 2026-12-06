# 검수보고서 생성기 작업 지침

작업 전에는 [README.md](README.md)를 읽고 현재 기능과 배포 방식을 확인한다.

## 기본 원칙

- 사용자는 비개발자이다. 화면 문구, 오류 메시지, 도움말은 자연스러운 한국어로 작성한다.
- 기존 데이터 구조, 보고서 양식, HTML 요소 ID, Python API 메서드 이름은 이유 없이 바꾸지 않는다.
- 기능 변경 후에는 `ui/help.html`의 사용자 안내도 함께 최신화한다.
- 외부 CDN, 외부 글꼴, 외부 아이콘 라이브러리를 추가하지 않는다. 내장 Pretendard와 인라인 SVG를 사용한다.
- 공용 저장소는 지연되거나 연결이 끊길 수 있다. 화면을 그리는 과정에서 DB를 반복 연결하거나 항목별 사진을 따로 조회하지 않는다.

## 필수 검증

`ui/app.js`를 수정했다면 아래 검사를 반드시 실행한다. 문법 오류가 나면 화면 전체가 동작하지 않을 수 있다.

```powershell
node --check ui/app.js
```

기능 변경 후에는 전체 테스트와 공백 오류 검사도 실행한다.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
git diff --check
```

다음 흐름은 수동으로도 확인한다.

1. 관리팀 발주표 붙여넣기 미리보기·가져오기
2. PDF 선택 및 드래그 앤 드롭
3. 사진 첨부 전후 상태와 구매자 표시
4. 모달·드로어의 Escape, 배경 클릭, 키보드 조작
5. 보고서 내보내기

## 배포

- 배포본은 반드시 PyInstaller `--onedir`와 Inno Setup 설치 프로그램으로 만든다. ZIP 배포로 대체하지 않는다.
- 설치 위치는 관리자 권한으로 `C:\Program Files\InspectionReport`에 둔다. PC 보안 환경의 애플리케이션 제어 정책이 사용자 폴더(AppData)의 서명 없는 exe를 막기 때문이다(CreateProcess 코드 4551). 사용자 폴더 설치(`PrivilegesRequired=lowest`)로 되돌리지 않는다.
- `poppler/pdftotext.exe`는 PDF 금액 해석에 필요하므로 패키지에서 빼지 않는다.
- 로컬 빌드: `.\.venv\Scripts\python.exe build.py`
- 버전 태그를 원격에 push하면 GitHub Actions가 설치 파일과 Release를 생성한다.
- 설치 파일명에는 버전이 들어가도 되지만, 사용자 도움말에서 특정 버전 파일명을 고정해 안내하지 않는다.

## 데이터 관련 주의사항

- 실행 파일 위치가 아니라 `database._get_data_dir()`가 정한 데이터 폴더를 사용한다. PyInstaller 임시 폴더에 데이터를 저장하면 종료 후 사라진다.
- 금액은 수량과 단가를 기준으로 재계산한다. 사용자가 입력한 숫자에는 쉼표·단위를 포함할 수 있으므로 관대하게 처리한다.
- 사진, 서명, 검수자 정보는 공용 저장소가 연결되면 팀이 함께 사용하는 데이터이다.
