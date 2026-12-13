[Setup]
AppId=LingXi.LexiconStudio
AppName=LingXi Lexicon Studio
AppVersion={#StudioVersion}
AppPublisher=LingXi
DefaultDirName={localappdata}\Programs\LingXi Lexicon Studio
DefaultGroupName=LingXi Lexicon Studio
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputBaseFilename=LingXi-Lexicon-Studio-{#StudioVersion}-windows-x64-setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupIconFile={#StageDir}\resources\app\desktop\lingxi.ico
UninstallDisplayIcon={app}\LingXi Lexicon Studio.exe
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=%1 安裝程式
ButtonBack=< 上一步
ButtonNext=下一步 >
ButtonInstall=安裝
ButtonFinish=完成
ButtonCancel=取消
ButtonBrowse=瀏覽…
WizardSelectDir=選擇程式安裝位置
SelectDirDesc=選擇 LingXi Lexicon Studio 的程式目錄。
SelectDirLabel3=安裝程式將把程式與執行模型放在此目錄。
SelectDirBrowseLabel=若要使用其他位置，請按「瀏覽」。按「下一步」指定資料目錄。

[Dirs]
Name: "{code:Workspace}\dictionaries\main"; Flags: uninsneveruninstall
Name: "{code:Workspace}\dictionaries\custom"; Flags: uninsneveruninstall
Name: "{code:Workspace}\dictionaries\affect"; Flags: uninsneveruninstall
Name: "{code:Workspace}\corpora"; Flags: uninsneveruninstall
Name: "{code:Workspace}\revisions"; Flags: uninsneveruninstall
Name: "{code:Workspace}\state"; Flags: uninsneveruninstall
Name: "{code:Workspace}\exports"; Flags: uninsneveruninstall

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#MainDictionary}"; DestDir: "{code:Workspace}\dictionaries\main"; DestName: "Dict.json"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AffectSeed}"; DestDir: "{code:Workspace}\dictionaries\affect"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\LingXi Lexicon Studio"; Filename: "{app}\LingXi Lexicon Studio.exe"; IconFilename: "{app}\resources\app\desktop\lingxi.ico"; Check: not WizardNoIcons

[Run]
Filename: "{app}\LingXi Lexicon Studio.exe"; Description: "啟動 LingXi Lexicon Studio"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\workspace-path.txt"

[Code]
var
  DataPage: TInputDirWizardPage;

function Workspace(Param: String): String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandFileName(DataPage.Values[0]));
end;

procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir, '選擇 .lingxi 資料目錄',
    '設定詞典、語料及修訂的存放位置。',
    '請選擇與程式安裝位置分開的資料目錄。重新安裝或解除安裝時會保留這裡的資料。',
    False, '');
  DataPage.Add('資料目錄');
  DataPage.Values[0] := ExpandConstant('{param:WORKSPACE|}');
  if DataPage.Values[0] = '' then
    DataPage.Values[0] := GetPreviousData('Workspace', GetEnv('USERPROFILE') + '\.lingxi');
end;

function WorkspaceError: String;
var
  ProgramPath, DataPath: String;
begin
  Result := '';
  if not PathIsRooted(DataPage.Values[0]) then begin
    Result := '請以完整路徑指定 .lingxi 資料目錄。';
    exit;
  end;
  ProgramPath := AddBackslash(ExpandFileName(WizardDirValue()));
  DataPath := AddBackslash(Workspace(''));
  if (Pos(Lowercase(ProgramPath), Lowercase(DataPath)) = 1) or
    (Pos(Lowercase(DataPath), Lowercase(ProgramPath)) = 1) then
    Result := '程式安裝位置與 .lingxi 資料目錄必須分開，兩邊都不能包含對方。';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ErrorText: String;
begin
  Result := True;
  if CurPageID = DataPage.ID then begin
    ErrorText := WorkspaceError;
    if ErrorText <> '' then begin
      MsgBox(ErrorText, mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := WorkspaceError;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'Workspace', Workspace(''));
end;

procedure CurStepChanged(Step: TSetupStep);
var
  Config: TArrayOfString;
begin
  if Step = ssPostInstall then begin
    SetArrayLength(Config, 1);
    Config[0] := Workspace('');
    if not SaveStringsToUTF8File(ExpandConstant('{app}\workspace-path.txt'), Config, False) then
      RaiseException('無法儲存 .lingxi 資料目錄設定。');
  end;
end;
