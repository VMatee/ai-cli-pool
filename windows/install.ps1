# Installs claudefullpool (Claude Code) and codexfullpool (Codex) on Windows, for the current user. Safe to run again.
# In PowerShell:
#
#   irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1 | iex
#
# Only one of the two (at the end: claude or codex):
#
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/VMatee/ai-cli-pool/main/windows/install.ps1))) claude
#
# It installs what is missing (Git, Claude Code, Codex, a small Python only for these tools), gets the tools from GitHub and
# makes the two commands. This file has only ASCII characters: Windows PowerShell 5 would read others wrongly.
param([string]$Only = "", [switch]$Develop, [switch]$Stable)

& {
    param([string]$Only, [string]$Here, [switch]$Develop, [switch]$Stable)
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"              # Windows PowerShell 5 downloads very slowly with it
    $PSNativeCommandUseErrorActionPreference = $false

    $Repo = if ($env:POOL_REPO) { $env:POOL_REPO } else { "https://github.com/VMatee/ai-cli-pool.git" }
    $ClaudeOldest = [version]"2.1.332"                    # older versions of Claude Code are updated
    $CodexOldest = [version]"0.179.0"                     # older versions of Codex are replaced by ...
    $CodexTested = "0.180.0"                              # ... this one, the newest that codexfullpool was tested with
    $PythonVersion = "3.14.11"
    $PythonHash = @{                                      # from python.org/downloads/release/python-31411
        amd64 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
        arm64 = "e3468b4af2bec7dd6390a271f347213b1a18658b0bf33a9d2b73554a2fba536e"
    }

    function Step($text) { Write-Host ""; Write-Host $text -ForegroundColor White }
    function Good($text) { Write-Host "  OK " -ForegroundColor Green -NoNewline; Write-Host $text }
    function Warn($text) { Write-Host "  ! $text" -ForegroundColor Yellow }

    function Quietly([scriptblock]$Command) {             # what it printed is shown only if it fails
        $ErrorActionPreference = "Continue"
        $global:LASTEXITCODE = 0
        $printed = & $Command 2>&1 | ForEach-Object { "$_" }
        if ($LASTEXITCODE -eq 0) { return $true }
        $printed | Select-Object -Last 25 | ForEach-Object { Write-Host "    $_" }
        return $false
    }

    function Find($name, $places) {                       # the .exe, or the .cmd that npm makes
        $found = Get-Command "$name.exe", "$name.cmd" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { return $found.Source }
        return $places | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }

    function Get-Version($program) {
        $ErrorActionPreference = "Continue"
        if (-not $program) { return $null }
        $text = "$(& $program --version 2>$null)"
        if ($text -match '\d+\.\d+\.\d+') { return [version]$Matches[0] }
        return $null
    }

    function Invoke-Installer($address) {                 # in its own PowerShell, because these installers end it
        Quietly { powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ("[Net.ServicePointManager]::SecurityProtocol = " +
            "[Net.ServicePointManager]::SecurityProtocol -bor 3072; `$ProgressPreference = 'SilentlyContinue'; irm $address | iex") }
    }

    function Add-Path($folder) {                          # for new windows, and for this one
        $key = "HKEY_CURRENT_USER\Environment"
        $old = "$((Get-Item HKCU:\Environment).GetValue('Path', '', 'DoNotExpandEnvironmentNames'))"
        $known = $old -split ";" | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd("\") }
        if ($known -notcontains $folder) {
            [Microsoft.Win32.Registry]::SetValue($key, "Path", (@($old.TrimEnd(";"), $folder) | Where-Object { $_ }) -join ";", "ExpandString")
            [Environment]::SetEnvironmentVariable("AI_CLI_POOL_INSTALL", $null, "User")          # tells the other programs about it
        }
        if (($env:Path -split ";" | ForEach-Object { $_.TrimEnd("\") }) -notcontains $folder) { $env:Path = "$env:Path;$folder" }
    }

    function Install-Git {
        $places = "$env:ProgramFiles\Git\cmd\git.exe", "$env:LOCALAPPDATA\Programs\Git\cmd\git.exe"
        $git = Find "git" $places
        if (-not $git -and (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
            Write-Host "  Installing Git"
            $null = Quietly { winget.exe install --id Git.Git --exact --source winget --scope user --silent --disable-interactivity --accept-source-agreements --accept-package-agreements }
            $git = Find "git" $places
        }
        if (-not $git) { throw "Git is missing. Install it from https://git-scm.com/downloads/win (all questions: Next), then run this again." }
        Good "Git $(Get-Version $git)"
        return $git
    }

    function Install-Claude {
        $places = , "$Bin\claude.exe"
        if (-not (Find "claude" $places)) {
            Write-Host "  Installing Claude Code (about 250 MB)"
            if (-not (Invoke-Installer "https://claude.ai/install.ps1")) { throw "Claude Code could not be installed (see above)." }
        }
        $claude = Find "claude" $places
        $version = Get-Version $claude
        if ($version -and $version -lt $ClaudeOldest) {
            Write-Host "  Updating Claude Code $version"
            $null = Quietly { & $claude update }
            $version = Get-Version (Find "claude" $places)
            if ($version -lt $ClaudeOldest) { Warn "Claude Code $version is old: claudefullpool needs $ClaudeOldest or newer. Update it." }
        }
        if (-not $version) { throw "the claude command does not work. Try it yourself: claude --version" }
        Good "Claude Code $version"
    }

    function Install-Codex {
        $places = , "$env:LOCALAPPDATA\Programs\OpenAI\Codex\bin\codex.exe"
        $version = Get-Version (Find "codex" $places)
        if (-not $version -or $version -lt $CodexOldest) {
            Write-Host "  Installing Codex $CodexTested"
            $env:CODEX_RELEASE = $CodexTested
            $env:CODEX_NON_INTERACTIVE = "1"
            try {
                if (-not (Invoke-Installer "https://chatgpt.com/codex/install.ps1")) { throw "Codex could not be installed (see above)." }
            } finally { $env:CODEX_RELEASE = $env:CODEX_NON_INTERACTIVE = $null }
            $new = Get-Version ($places | Where-Object { Test-Path -LiteralPath $_ })
            $version = Get-Version (Find "codex" $places)
            if ($version -and $new -and $version -lt $CodexOldest) { throw "an old Codex $version is in the way. Remove it (npm uninstall -g @openai/codex), then run this again." }
        }
        if (-not $version) { throw "the codex command does not work. Try it yourself: codex --version" }
        Good "Codex $version"
    }

    function Find-Clone {                                 # this clone, the one that is installed already, or a new one
        $candidates = @(if ($Here) { Split-Path $Here })
        foreach ($name in "claudefullpool", "codexfullpool") {
            if ((Test-Path -LiteralPath "$Bin\$name.cmd") -and
                (Get-Content -LiteralPath "$Bin\$name.cmd" -Raw) -match "`"([^`"]+)\\windows\\$name\\$name\.py`"") {
                $candidates += [Environment]::ExpandEnvironmentVariables($Matches[1])
            }
        }
        foreach ($folder in $candidates) {
            if ((Test-Path -LiteralPath "$folder\.git") -and (Test-Path -LiteralPath "$folder\windows\common\update.py")) { return $folder }
        }
        return "$env:LOCALAPPDATA\ai-cli-pool"
    }

    function Install-Python {                             # a small one, only for these tools; it changes nothing else on this PC
        $folder = "$Root\windows\python"
        if (Test-Path -LiteralPath "$folder\python.exe") { return }
        $kind = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "amd64" }
        $zip = Join-Path ([IO.Path]::GetTempPath()) "ai-cli-pool-python-$PID.zip"
        try {
            Invoke-WebRequest -UseBasicParsing "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-$kind.zip" -OutFile $zip
            if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $PythonHash[$kind]) { throw "the download of Python is damaged. Run this again." }
            if (Test-Path -LiteralPath "$folder.new") { Remove-Item -LiteralPath "$folder.new" -Recurse -Force }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, "$folder.new")
            Move-Item -LiteralPath "$folder.new" -Destination $folder
        } finally { Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue }
    }

    function Invoke-Tool($tool, $words) { & "$Root\windows\python\python.exe" -X utf8 -I "$Root\windows\$tool\$tool.py" @words }

    function Select-Channel {
        $branch = & $git -C $Root symbolic-ref --quiet --short HEAD
        if ($Channel -eq "main" -and $branch -eq "main") {
            Invoke-Tool $tools[0] @("update")
            return
        }
        if ($branch -notin "main", "develop") { throw "Leaving this checkout unchanged. Select main or develop first." }
        if (-not ($Develop -or $Stable)) { throw "Development copy found. Choose -Stable or -Develop explicitly." }
        $changes = & $git -C $Root status --porcelain --untracked-files=no
        if ($changes -or $LASTEXITCODE) { throw "Save your changes in $Root first." }
        if ((Test-Path -LiteralPath "$env:USERPROFILE\.ai-cli-pool\security.json") -and (Test-Path -LiteralPath "$Root\common\pool_security.py")) {
            & "$Root\windows\python\python.exe" -X utf8 -I "$Root\common\pool_security.py" | Out-Null
            if ($LASTEXITCODE) { throw "Unlock the pool before changing versions." }
        }
        if (-not (Quietly { & $git -C $Root fetch --quiet origin "refs/heads/${Channel}:refs/remotes/origin/$Channel" })) {
            throw "Could not fetch $Channel."
        }
        if (Quietly { & $git -C $Root show-ref --verify --quiet "refs/heads/$Channel" }) {
            if (-not (Quietly { & $git -C $Root merge-base --is-ancestor $Channel "origin/$Channel" })) {
                throw "$Channel has local commits. Nothing changed."
            }
            if (-not (Quietly { & $git -C $Root checkout --no-overwrite-ignore $Channel })) { throw "Cannot check out $Channel." }
        } elseif (-not (Quietly { & $git -C $Root checkout --no-overwrite-ignore --track -b $Channel "origin/$Channel" })) {
            throw "Cannot create $Channel."
        }
        if (-not (Quietly { & $git -C $Root merge --ff-only "origin/$Channel" })) { throw "Cannot fast-forward $Channel." }
    }

    function Install {
        if ($Develop -and $Stable) { throw "Choose one of -Stable and -Develop." }
        $Channel = if ($Develop) { "develop" } else { "main" }
        $tools = switch ($Only) {
            "" { "claudefullpool", "codexfullpool" }
            { $_ -in "claude", "claudefullpool" } { , "claudefullpool" }
            { $_ -in "codex", "codexfullpool" } { , "codexfullpool" }
            default { throw "unknown option `"$Only`". Use claude or codex to install only one, or nothing for both." }
        }
        $tools = @($tools)
        if ($env:OS -ne "Windows_NT") { throw "this is for Windows. For Linux see https://github.com/VMatee/ai-cli-pool" }
        if ([Environment]::OSVersion.Version.Build -lt 17763) { throw "Windows 10 (version 1809 or newer) or Windows 11 is needed." }
        if (-not [Environment]::Is64BitProcess) { throw "open the normal PowerShell, not the one with (x86) in its name." }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072          # TLS 1.2
        $me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
        if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
            Warn "This window runs as administrator. That is not needed: a normal PowerShell window is better."
        }
        foreach ($name in @(Get-ChildItem env: | Where-Object { $_.Name -match '^(CLAUDE|CODEX)FULLPOOL_' } | ForEach-Object { $_.Name })) {
            Remove-Item "env:$name"                           # when this is run inside a tool that is installed already
        }
        $Bin = "$env:USERPROFILE\.local\bin"

        Step "1. Programs"
        $git = Install-Git
        if ($tools -contains "claudefullpool") { Install-Claude }
        if ($tools -contains "codexfullpool") { Install-Codex }

        Step "2. The tools"
        $Root = Find-Clone
        if (Test-Path -LiteralPath "$Root\.git") {
            Install-Python
            Select-Channel
        } elseif (Test-Path -LiteralPath $Root) {
            throw "$Root exists already, but is not a clone of $Repo. Move it away, then run this again."
        } else {
            if (Test-Path -LiteralPath "$Root.new") { Remove-Item -LiteralPath "$Root.new" -Recurse -Force }          # broken off the last time
            if (-not (Quietly { & $git clone -c core.autocrlf=false --branch $Channel $Repo "$Root.new" })) { throw "$Repo could not be downloaded (see above)." }
            Move-Item -LiteralPath "$Root.new" -Destination $Root
            Install-Python
        }
        Good "the tools are in $Root ($Channel, $(& $git -c safe.directory=* -C $Root log -1 --format='version %h, %cs'))"
        $null = New-Item -ItemType Directory -Force $Bin
        Add-Path $Bin
        foreach ($tool in $tools) {
            Invoke-Tool $tool @("setup")
            if ($LASTEXITCODE -ne 0) { throw "the setup of $tool did not finish (see above)." }
        }

        Step "3. Check"
        $new = @(); $noYolo = @()
        $encoding = [Console]::OutputEncoding
        foreach ($tool in $tools) {
            try {
                [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
                $ErrorActionPreference = "Continue"
                $report = @(Invoke-Tool $tool @("doctor") 2>&1 | ForEach-Object { "$_" })
            } finally {
                [Console]::OutputEncoding = $encoding
                $ErrorActionPreference = "Stop"
            }
            $tick = [string][char]0x221A
            $logins = @($report | Where-Object { $_ -match "$tick logged in" }).Count
            if ($report -match "$tick yolo mode") { Good "${tool}: yolo mode: full permission, no questions" } else { $noYolo += $tool }
            if ($logins) { Good "${tool}: accounts logged in: $logins" } else { $new += $tool }
        }

        Step "Ready"
        if ($noYolo) { Warn "Yolo mode is not confirmed for $($noYolo -join ' and '). Check it again later with: $($noYolo[0]) doctor" }
        else { Write-Host "Yolo mode is on: the AI runs commands and changes files without asking you." }
        if ($new) {
            Write-Host "`nRun login once for each account. A browser page opens."
            foreach ($tool in $new) { Write-Host "  $tool login`n  $tool accounts" }
        }
        Write-Host "`nStart in your project folder:"
        foreach ($tool in $tools) { Write-Host "  $tool" }
        Write-Host "`nAll commands: $($tools[0]) help"
        Write-Host "Other terminals that are open now don't know the commands yet: open them again."
    }

    try { Install } catch {
        Write-Host ""
        Write-Host "Not installed: $($_.Exception.Message)" -ForegroundColor Red
        $global:LASTEXITCODE = 1
    }
} -Only $Only -Here $PSScriptRoot -Develop:$Develop -Stable:$Stable
