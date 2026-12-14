# Installs extra Windows OCR languages so auto_farm_bot can read enemy names in other alphabets.
# Needs administrator rights: Windows asks for permission when you run it.
# Run:  powershell -ExecutionPolicy Bypass -File install_ocr_languages.ps1

$languages = @(
    "ar-SA",  # Arabic
    "ru-RU",  # Russian (Cyrillic)
    "zh-CN",  # Chinese (Simplified)
    "zh-TW",  # Chinese (Traditional)
    "ja-JP",  # Japanese
    "ko-KR"   # Korean
)

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "Asking for administrator rights..."
    Start-Process powershell -Verb RunAs -ArgumentList "-ExecutionPolicy Bypass -NoExit -File `"$PSCommandPath`""
    exit
}

# dism.exe, not the Get/Add-WindowsCapability cmdlets: those fail to load on some Windows installs
foreach ($lang in $languages) {
    $name = "Language.OCR~~~$lang~0.0.1.0"
    Write-Host "$lang  installing (downloads from Windows Update, can take a few minutes)..."
    $out = & dism.exe /Online /Add-Capability /CapabilityName:$name /NoRestart 2>&1
    if ($LASTEXITCODE -eq 0 -or $LASTEXITCODE -eq 3010) {
        Write-Host "$lang  installed" -ForegroundColor Green
    } else {
        Write-Host "$lang  failed (code $LASTEXITCODE):" -ForegroundColor Red
        $out | Select-String -Pattern "Error" | ForEach-Object { Write-Host "   $_" -ForegroundColor Red }
    }
}
Write-Host "`nDone. Restart the bot to use the new languages."
