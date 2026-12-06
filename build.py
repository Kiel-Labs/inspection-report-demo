"""PyInstaller 빌드 스크립트 - GitHub Actions에서 실행"""
import PyInstaller.__main__
import os
import sys
import shutil
import urllib.request
import zipfile

POPPLER_VERSION = '24.08.0-0'
POPPLER_URL = f'https://github.com/oschwartz10612/poppler-windows/releases/download/v{POPPLER_VERSION}/Release-{POPPLER_VERSION}.zip'


def download_poppler():
    """Windows용 poppler 바이너리 다운로드"""
    poppler_dir = os.path.join('poppler')
    if os.path.exists(poppler_dir):
        return poppler_dir

    print("Downloading poppler...")
    zip_path = 'poppler.zip'
    urllib.request.urlretrieve(POPPLER_URL, zip_path)

    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall('.')

    # poppler-xx.xx.x/Library/bin/ 에서 pdftotext.exe 등 추출
    extracted = None
    for name in os.listdir('.'):
        if name.startswith('poppler-') and os.path.isdir(name):
            extracted = name
            break

    if extracted:
        # pdftotext만 쓰므로 나머지 실행 파일은 넣지 않는다 (용량·기동시간 절감)
        bin_dir = os.path.join(extracted, 'Library', 'bin')
        os.makedirs(poppler_dir, exist_ok=True)
        for f in os.listdir(bin_dir):
            if f.lower().endswith('.exe') and f.lower() != 'pdftotext.exe':
                continue
            shutil.copy2(os.path.join(bin_dir, f), poppler_dir)
        shutil.rmtree(extracted)

    os.remove(zip_path)
    print(f"Poppler ready: {poppler_dir}")
    return poppler_dir


def build():
    poppler_dir = download_poppler()

    args = [
        'app.py',
        '--name=InspectionReport',
        # 설치 프로그램으로 배포한다. 설치가 풀어놓은 파일에는 윈도우의
        # "차단됨" 표시가 붙지 않아 .NET 로드 문제가 없고,
        # 매번 압축을 풀지 않으므로 기동도 빠르다.
        '--onedir',
        '--windowed',
        f'--add-data={poppler_dir}{os.pathsep}poppler',
        f'--add-data=ui{os.pathsep}ui',
        *(['--icon=icon.ico'] if os.path.exists('icon.ico') else []),  # 데모 저장소에는 아이콘 파일이 없다
        '--hidden-import=pdfplumber',
        '--hidden-import=webview',
        '--hidden-import=webview.platforms.winforms',
        '--hidden-import=clr',
        '--collect-all=webview',
        # onefile은 exe 크기가 곧 기동 시간이므로 안 쓰는 것은 뺀다
        '--exclude-module=tkinter',
        '--exclude-module=unittest',
        '--exclude-module=pydoc',
        '--exclude-module=doctest',
        '--exclude-module=test',
        '--exclude-module=lib2to3',
        '--exclude-module=numpy',
        '--exclude-module=matplotlib',
        '--exclude-module=pandas',
        '--noconfirm',
        '--clean',
    ]

    PyInstaller.__main__.run(args)

    out_dir = os.path.join('dist', 'InspectionReport')
    total = sum(os.path.getsize(os.path.join(root, f))
                for root, _, files in os.walk(out_dir) for f in files)
    print(f"\nBuild complete: {out_dir} ({total / 1024 / 1024:.1f} MB)")


if __name__ == '__main__':
    build()
