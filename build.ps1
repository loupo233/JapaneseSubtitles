$ErrorActionPreference = 'Stop'
$Python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path $Python)) { throw 'Create .venv and install requirements.txt and pyinstaller first.' }
$Manifest = Join-Path $PSScriptRoot 'dpi.manifest'
$Icon = Join-Path $PSScriptRoot 'icon.ico'
& $Python -m PyInstaller --icon $Icon --add-data "$Icon;." --noconfirm --windowed --onedir --name JapaneseSubtitles --manifest $Manifest --collect-all faster_whisper --collect-all soundcard --collect-all ctranslate2 --collect-all av --collect-all onnxruntime --collect-all hf_xet --copy-metadata hf-xet (Join-Path $PSScriptRoot 'app.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

Copy-Item (Join-Path $PSScriptRoot 'config.json') (Join-Path $PWD 'dist\JapaneseSubtitles\config.json') -Force
