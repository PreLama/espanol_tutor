# Установка репетитора испанского в Windows. Ставит Git for Windows, если его нет, и запускает в Git Bash общий instalar.sh.
# Строка установки: irm https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.ps1 | iex
function Install-Espanol {
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repo = if ($env:ESPANOL_REPO) { $env:ESPANOL_REPO } else { 'PreLama/espanol_tutor' }
    $ref = if ($env:ESPANOL_REF) { $env:ESPANOL_REF } else { 'stable' }
    $carpeta = $env:ESPANOL_CARPETA
    if ($carpeta -and -not (Test-Path -LiteralPath (Join-Path $carpeta '.tutor'))) {
        Write-Host 'эта кнопка работает только из папки ученика: верни ее в папку занятий и нажми снова'
        return
    }

    # не bash.exe из System32: это WSL, в нем нет ни Claude, ни папок ученика
    function Find-GitBash {
        $raices = @("$env:ProgramW6432\Git", "$env:ProgramFiles\Git", "$env:LOCALAPPDATA\Programs\Git")
        # Git в своей папке и не в PATH: путь знает только реестр
        foreach ($k in 'HKLM:\SOFTWARE\GitForWindows', 'HKCU:\SOFTWARE\GitForWindows') {
            $p = (Get-ItemProperty -LiteralPath $k -ErrorAction SilentlyContinue).InstallPath
            if ($p) { $raices += $p }
        }
        $git = Get-Command git.exe -ErrorAction SilentlyContinue
        if ($git) { $raices += Split-Path (Split-Path $git.Source) }
        foreach ($r in $raices) {
            if (Test-Path -LiteralPath "$r\bin\bash.exe") { return "$r\bin\bash.exe" }
        }
    }

    $bash = Find-GitBash
    if (-not $bash -and (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        Write-Host '0. ставлю Git for Windows, несколько минут; Windows может спросить разрешение - ответь «Да»'
        winget.exe install --id Git.Git -e --source winget --accept-source-agreements --accept-package-agreements | Out-Host
        $bash = Find-GitBash
    }
    if (-not $bash) {
        Write-Host '0. нет Git for Windows: поставь его с https://git-scm.com/download/win (все настройки по умолчанию) и запусти установку снова'
        return
    }

    $env:HOME = $env:USERPROFILE
    $env:Path = "$(Split-Path (Split-Path $bash))\cmd;$env:Path"
    $sh = Join-Path ([IO.Path]::GetTempPath()) "espanol-instalar-$PID.sh"
    try {
        Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/$repo/$ref/instalar.sh" -OutFile $sh -ErrorAction Stop
    } catch {
        Write-Host "0. нет связи с GitHub: проверь интернет и запусти снова ($($_.Exception.Message))"
        return
    }
    $argumentos = @($sh)
    if ($env:ESPANOL_AISLAR) { $argumentos += '--aislar' }
    if ($carpeta) { $argumentos += $carpeta }
    & $bash $argumentos
    Remove-Item -LiteralPath $sh -ErrorAction SilentlyContinue
}
Install-Espanol
