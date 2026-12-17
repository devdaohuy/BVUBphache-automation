# Đóng gói BVUBphache-automation thành file .exe (chạy trên Windows).
# Cách dùng:  powershell -ExecutionPolicy Bypass -File scripts\build.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$version = (python -c "import sys; sys.path.insert(0, 'src'); import bvubphache_automation as m; print(m.__version__)").Trim()
$name = "BVUBphache-automation"
Write-Host "Build $name v$version"

python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
# Cho comtypes sinh sẵn lớp UIAutomation để PyInstaller gom vào .exe
python -c "import pywinauto; from pywinauto import Desktop; Desktop(backend='uia')"

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

python -m PyInstaller --noconfirm --clean --onedir --windowed `
    --name $name `
    --paths src `
    --add-data "src/bvubphache_automation/resources;bvubphache_automation/resources" `
    --collect-submodules pywinauto `
    --collect-submodules comtypes `
    --collect-data sv_ttk `
    --hidden-import win32print `
    --hidden-import win32ui `
    --hidden-import win32gui `
    run_app.py

python -m PyInstaller --noconfirm --clean --onefile --console `
    --name ehos-inspector `
    --collect-submodules pywinauto `
    --collect-submodules comtypes `
    tools/ehos_inspector.py

# Gom thành một thư mục để chép sang máy BV
$out = "dist\$name-v$version"
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item -Recurse "dist\$name\*" $out
Copy-Item "dist\ehos-inspector.exe" $out
Copy-Item "src\bvubphache_automation\resources\config.example.toml" "$out\config.toml"
Copy-Item README.md, CHANGELOG.md $out

$zip = "dist\$name-v$version-windows.zip"
Compress-Archive -Path "$out\*" -DestinationPath $zip -Force
Write-Host "Xong: $zip"
