# 검수보고서 생성기 (Inspection Report Generator)

**English summary** — A Windows desktop app that turns a purchase-order sheet (pasted from Excel) or a supplier delivery-statement PDF (거래명세서), plus inspection photos, into per-vendor inspection reports in Excel and Word. Built with Python, pywebview, SQLite, pdfplumber, python-docx and openpyxl, and packaged with PyInstaller and Inno Setup. It was built by a non-developer with AI coding assistance. **All names, vendors, amounts, paths and numbers in this repository are fictional example data.**

---

## 무엇을 하는 앱인가요?

구매 담당자가 월말에 하던 검수보고서 작성을 자동화하는 Windows 데스크톱 앱입니다.

1. **발주표(엑셀에서 복사) 붙여넣기** 또는 **거래명세서 PDF 가져오기**로 품목을 불러옵니다.
2. 품목마다 **검수 사진**을 붙입니다.
3. 업체별로 **Excel / Word 검수보고서**를 내보냅니다.

개발 경험이 없는 사람이 AI 코딩 도구의 도움을 받아 만들었습니다.

## 주요 기능

- 엑셀 표 붙여넣기 → 품목 자동 인식 (열 이름이 조금 달라도 인식)
- 거래명세서 PDF에서 업체·품목·수량·단가·합계 추출 (pdfplumber)
- 사업자등록번호로 업체를 기억해 다음 명세서부터 자동 인식
- 품목별 사진 첨부, 월별·업체별 보고서 구분
- Excel(openpyxl) / Word(python-docx) 보고서 내보내기
- 재료비 예산 대시보드(집행률, 연차별 배분)
- 공용 폴더 저장소 사용 시 여러 PC에서 데이터 공유, 연결이 끊기면 이 PC의 로컬 사본으로 자동 전환
- 한국어 UI, 내장 Pretendard 글꼴(외부 CDN 없음)
- PyInstaller `--onedir` + Inno Setup 설치 프로그램, GitHub Actions 빌드

## 폴더 구성

| 경로 | 설명 |
|---|---|
| `app.py` | pywebview 창과 JS ↔ Python 다리(Api) |
| `database.py` | SQLite 저장소, 공용 폴더/로컬 사본 처리 |
| `pdf_parser.py` | 거래명세서 PDF 해석 |
| `excel_paste.py` | 엑셀에서 복사한 발주표 해석 |
| `excel_report.py`, `report_generator.py` | Excel / Word 보고서 생성 |
| `ui/` | HTML·CSS·JS 화면과 Pretendard 글꼴 |
| `tests/` | unittest 테스트 |
| `build.py`, `installer.iss`, `.github/workflows/build.yml` | 배포 빌드 |

## 실행 방법

Python 3.10 이상, Windows 권장(화면은 pywebview).

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

- PDF 금액 해석에는 poppler의 `pdftotext`가 필요합니다. 배포 빌드(`build.py`)는 이를 자동으로 내려받아 포함합니다.
- 처음 실행하면 기본 공용 폴더(`database.py`의 `DEFAULT_SHARED_DIR`, 예시 주소)를 3초 정도 확인하다가 접근할 수 없으면 이 PC의 로컬 폴더에 저장합니다. 필요하면 앱 설정 화면에서 저장 폴더를 바꾸세요.

## 테스트

```powershell
.\.venv\Scripts\python -m unittest discover -s tests -v
node --check ui/app.js
```

## 배포 빌드

```powershell
.\.venv\Scripts\python build.py   # PyInstaller onedir 빌드
# 이후 Inno Setup으로 installer.iss 컴파일
```

이 데모 저장소에는 아이콘 파일(`icon.ico`)이 없습니다. 아이콘이 필요하면 추가한 뒤 `installer.iss`의 `SetupIconFile` 줄 주석을 푸세요.

## 데이터에 대한 안내

이 저장소의 **모든 업체명, 사람 이름, 금액, 경로, 번호는 가상의 예시**입니다. 실제 업무 자료, 사진, PDF, 데이터베이스 파일은 포함되어 있지 않습니다. 테스트에 쓰는 자료도 코드 안에서 만든 가짜 값입니다.

## 만든 사람

Kiel-Labs
