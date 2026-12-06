; 검수보고서 생성기 설치 프로그램 (Inno Setup 6)
;
; 관리자 권한으로 C:\Program Files 에 설치한다. PC 보안 환경의 애플리케이션 제어
; 정책은 사용자가 쓸 수 있는 폴더(AppData 등)의 서명 없는 exe를 막는다
; (CreateProcess 코드 4551). Program Files는 관리자만 쓸 수 있어 정책이 허용한다.
; 사용자 폴더 설치로 되돌리지 말 것. 설치 위치 선택도 막아 둔다.
; 설치 프로그램이 풀어놓은 파일에는 윈도우의 "차단됨" 표시가 붙지 않아,
; ZIP 배포에서 겪던 .NET 로드 실패가 없다.
; 입력한 자료는 {localappdata}\검수보고서 에 따로 보관되며 제거해도 남는다.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3C1E42-6A7B-4D59-9C21-5E4A7B93D610}
AppName=검수보고서 생성기
AppVersion={#AppVersion}
AppVerName=검수보고서 생성기 {#AppVersion}
AppPublisher=Kiel-Labs
DefaultDirName={autopf}\InspectionReport
DefaultGroupName=검수보고서 생성기
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=admin
OutputDir=dist
; 파일명에 버전을 넣는다. 공유 폴더의 'Update' 폴더에 그대로 복사하면
; 다른 연구원 앱이 새 버전임을 알아본다.
OutputBaseFilename=InspectionReport_Setup_{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName=검수보고서 생성기
; 데모 저장소에는 아이콘 파일이 없다. icon.ico를 추가했다면 아래 줄의 주석을 푼다.
; SetupIconFile=icon.ico
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; GroupDescription: "추가 작업:"

[Files]
Source: "dist\InspectionReport\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\검수보고서 생성기"; Filename: "{app}\InspectionReport.exe"
Name: "{group}\검수보고서 생성기 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\검수보고서 생성기"; Filename: "{app}\InspectionReport.exe"; \
    Tasks: desktopicon

[Run]
Filename: "{app}\InspectionReport.exe"; Description: "검수보고서 생성기 실행"; \
    Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
const
  // 예전 버전은 같은 AppId로 사용자 폴더에 설치했다. 그대로 두면 제어판에
  // 항목이 두 개 생기므로, 설치하는 계정에 남은 예전 설치본을 먼저 지운다.
  PerUserUninstallKey =
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8F3C1E42-6A7B-4D59-9C21-5E4A7B93D610}_is1';

procedure RemovePerUserInstall();
var
  UninstallString: String;
  ResultCode: Integer;
begin
  if RegQueryStringValue(HKCU, PerUserUninstallKey, 'UninstallString', UninstallString) then
    Exec(RemoveQuotes(UninstallString), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemovePerUserInstall();
end;
