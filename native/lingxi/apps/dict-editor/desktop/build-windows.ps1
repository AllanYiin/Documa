[CmdletBinding()]
param(
    [string]$IsccPath = '',
    [switch]$RebuildRuntime
)

$ErrorActionPreference = 'Stop'
$editorRoot = Split-Path -Parent $PSScriptRoot
$repo = (Resolve-Path (Join-Path $editorRoot '../..')).Path
$dist = Join-Path $repo 'dist'
$output = Join-Path $dist 'lexicon-studio'
$downloadDir = Join-Path $dist 'lexicon-studio-download'
$electronVersion = '45.4.1'
$archiveName = "electron-v$electronVersion-win32-x64.zip"
$electronHash = '2BA6223AFA9121F42831FEFE92C434334907540165294FC56697449D12E7CFE9'
$archive = Join-Path $downloadDir $archiveName
$studioVersion = (Get-Content -Raw -LiteralPath (Join-Path $editorRoot 'package.json') | ConvertFrom-Json).version
$mainDictionary = Join-Path $repo '.corpus-work/legacy-ckip-canonical-v3/model/Dict.json'

function Get-Sha256([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '') }
        finally { $algorithm.Dispose() }
    } finally { $stream.Dispose() }
}

if ($env:OS -ne 'Windows_NT' -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Build the Windows x64 installer on an x64 Windows host.'
}
if (!$IsccPath) {
    $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($compiler) { $IsccPath = $compiler.Source }
    else { $IsccPath = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe' }
}
if (!(Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
    throw 'Inno Setup 6 ISCC.exe was not found. Pass -IsccPath to select the compiler.'
}
if (!(Test-Path -LiteralPath $mainDictionary -PathType Leaf)) {
    throw "The main dictionary required by the installer is missing: $mainDictionary"
}

if ($RebuildRuntime) {
    Push-Location $repo
    try {
        cargo build --locked --release -p lingxi-cli -p lingxi-convert
        if ($LASTEXITCODE) { throw 'LingXi native build failed.' }
        wasm-pack build crates/lingxi-wasm --target web --release --out-dir pkg --no-pack
        if ($LASTEXITCODE) { throw 'LingXi WASM build failed.' }
    } finally { Pop-Location }
}

$wasm = Join-Path $repo 'crates/lingxi-wasm/pkg'
$bindings = Get-Content -Raw -LiteralPath (Join-Path $wasm 'lingxi_wasm.js')
foreach ($name in @('matchingNumberWords', 'matchingIntegerWords')) {
    if (!$bindings.Contains("export function $name(")) {
        throw 'The WASM package lacks the required number-pattern matchers. Rebuild with -RebuildRuntime.'
    }
}

$models = @('dict.bin', 'hmm_bmes.bin', 'hmm_pos.bin')
$assetPolicy = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $repo 'ASSETS.md')
foreach ($model in $models) {
    $namePattern = [regex]::Escape($model)
    $approval = [regex]::Match($assetPolicy, "(?im)^- .${namePattern}.[^:\r\n]*:\s*.([a-f0-9]{64}).")
    $path = Join-Path $repo "assets/$model"
    if (!$approval.Success -or (Get-Sha256 $path) -ne $approval.Groups[1].Value) {
        throw "Model is missing or does not match ASSETS.md: $model"
    }
}

New-Item -ItemType Directory -Force -Path $downloadDir, $output | Out-Null
if (!(Test-Path -LiteralPath $archive -PathType Leaf)) {
    $pending = Join-Path $downloadDir "$archiveName.$([guid]::NewGuid()).tmp"
    try {
        curl.exe --fail --location --retry 2 --silent --show-error --output $pending "https://github.com/electron/electron/releases/download/v$electronVersion/$archiveName"
        if ($LASTEXITCODE -or (Get-Sha256 $pending) -ne $electronHash) {
            throw 'The Electron download failed verification.'
        }
        Move-Item -LiteralPath $pending -Destination $archive
    } finally {
        if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending }
    }
}
if ((Get-Sha256 $archive) -ne $electronHash) {
    throw "Cached Electron ZIP has the wrong SHA-256: $archive"
}

$stage = Join-Path $dist "lexicon-stage-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    tar.exe -xf $archive -C $stage
    if ($LASTEXITCODE) { throw 'The Electron archive could not be extracted.' }
    Rename-Item -LiteralPath (Join-Path $stage 'electron.exe') -NewName 'LingXi Lexicon Studio.exe'
    $defaultApp = Join-Path $stage 'resources/default_app.asar'
    if (Test-Path -LiteralPath $defaultApp) { Remove-Item -LiteralPath $defaultApp }
    $app = Join-Path $stage 'resources/app'
    $desktop = Join-Path $app 'desktop'
    $tools = Join-Path $stage 'tools'
    $modelDir = Join-Path $stage 'models'
    New-Item -ItemType Directory -Force -Path $desktop, $tools, $modelDir, (Join-Path $app 'wasm'), (Join-Path $app 'batch') | Out-Null

    $web = @('index.html', 'styles.css', 'app.js', 'core.js', 'emotion-taxonomy.json',
        'number-dialog.js', 'number-drafts.js', 'number-merge.js', 'number-revisions.mjs', 'number-rules.js',
        'number-worker.js', 'measurement-unit-catalog.js', 'rule-workbench-ui.js',
        'rule-workspace.mjs', 'rule-workspace-host.mjs', 'rule-build-runtime.mjs', 'rule-coverage.mjs',
        'rule-training-job.mjs')
    foreach ($file in $web) { Copy-Item -LiteralPath (Join-Path $editorRoot $file) -Destination $app }
    foreach ($file in @('candidate-sampling.mjs', 'frequency-core.mjs', 'frequency-job.mjs', 'migrate-emotions.mjs', 'segmenter-runner.mjs')) {
        Copy-Item -LiteralPath (Join-Path $editorRoot "batch/$file") -Destination (Join-Path $app 'batch')
    }
    foreach ($file in @('main.mjs', 'preload.cjs', 'workspace.mjs', 'batch.mjs')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $desktop
    }
    foreach ($file in @('LingXi-Frequency.cmd', 'LingXi-MigrateEmotions.cmd')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $stage
    }
    $pythonCorpus = Join-Path $app 'python/corpus'
    $pythonAffect = Join-Path $app 'python/resources/affect'
    New-Item -ItemType Directory -Force -Path $pythonCorpus, $pythonAffect | Out-Null
    foreach ($file in @('process_corpus.py', 'model_training.py', 'retokenize.py', 'number_settings.py', 'rule_projection.py')) {
        Copy-Item -LiteralPath (Join-Path $repo "corpus/$file") -Destination $pythonCorpus
    }
    foreach ($file in @('emotion-taxonomy.json', 'emotion-lexicon.json')) {
        Copy-Item -LiteralPath (Join-Path $repo "resources/affect/$file") -Destination $pythonAffect
    }
    foreach ($file in @('lingxi_wasm.js', 'lingxi_wasm_bg.wasm')) {
        Copy-Item -LiteralPath (Join-Path $wasm $file) -Destination (Join-Path $app 'wasm')
    }
    foreach ($file in @('lingxi.exe', 'lingxi-convert.exe')) {
        Copy-Item -LiteralPath (Join-Path $repo "target/release/$file") -Destination $tools
    }
    foreach ($file in $models + @('affect.bin')) {
        Copy-Item -LiteralPath (Join-Path $repo "assets/$file") -Destination $modelDir
    }
    Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination (Join-Path $stage 'LICENSE-LingXi.txt')
    @{ name = 'lingxi-lexicon-studio'; productName = 'LingXi Lexicon Studio'; version = $studioVersion;
       main = 'desktop/main.mjs'; type = 'module' } |
        ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $app 'package.json') -Encoding Ascii

    # Use the existing 256 × 256 PNG as a PNG-compressed Windows icon.
    $png = [IO.File]::ReadAllBytes((Join-Path $repo 'assets/lingxi-logo-v3-256.png'))
    $icon = [IO.BinaryWriter]::new([IO.File]::Create((Join-Path $desktop 'lingxi.ico')))
    try {
        $icon.Write([byte[]]@(0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1, 0, 32, 0))
        $icon.Write([int]$png.Length)
        $icon.Write([int]22)
        $icon.Write($png)
    } finally { $icon.Dispose() }

    $seed = Join-Path $repo 'resources/affect/emotion-lexicon.json'
    & $IsccPath '/Qp' "/DStageDir=$stage" "/DMainDictionary=$mainDictionary" "/DAffectSeed=$seed" "/DStudioVersion=$studioVersion" "/O$output" (Join-Path $PSScriptRoot 'setup.iss')
    if ($LASTEXITCODE) { throw 'Inno Setup compilation failed.' }
    $installer = Join-Path $output "LingXi-Lexicon-Studio-$studioVersion-windows-x64-setup.exe"
    $hash = Get-Sha256 $installer
    "$hash *$([IO.Path]::GetFileName($installer))" | Set-Content -LiteralPath "$installer.sha256" -Encoding Ascii
    Write-Output $installer
} finally {
    $resolved = (Resolve-Path -LiteralPath $stage).Path
    if ((Split-Path -Parent $resolved) -eq (Resolve-Path -LiteralPath $dist).Path -and
            (Split-Path -Leaf $resolved) -match '^lexicon-stage-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
