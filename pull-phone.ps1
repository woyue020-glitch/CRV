# 从手机拉取 QQ 浏览器下载目录里的「视频」目录到本机
# 用法: powershell -ExecutionPolicy Bypass -File .\pull-phone.ps1
# 加 -DeleteAfter 参数会在校验通过后删除手机上的源目录

param(
    [switch]$DeleteAfter
)

$ErrorActionPreference = 'Stop'

$adb    = "C:\Users\Admin1\AppData\Local\Android\Sdk\platform-tools\adb.exe"
$serial = "10AE8P1EJN0028U"
$remote = "/sdcard/Download/QQBrowser/1752681129340"
$local  = "D:\PARK\CRVedio\phone"

# 只拉「视频」目录（36161 个文件，拉取过程较久）
$dirs = @("视频")

if (-not (Test-Path $adb)) { throw "adb 不存在: $adb" }

$state = & $adb -s $serial get-state 2>&1
if ($state -ne "device") { throw "设备未连接或未授权: $state" }

New-Item -ItemType Directory -Force -Path $local | Out-Null

$script:pulledCount = 0
function Pull-RemoteDir {
    param([string]$RemoteDir, [string]$LocalDir)
    New-Item -ItemType Directory -Force -Path $LocalDir | Out-Null
    $listFile = Join-Path ([System.IO.Path]::GetTempPath()) "pull-phone-list-$PID.txt"
    Start-Process $adb -ArgumentList '-s', $serial, 'exec-out', 'ls', '-la', ('"' + $RemoteDir + '"') -RedirectStandardOutput $listFile -NoNewWindow -Wait
    $lines = @(Get-Content $listFile -Encoding UTF8 -ErrorAction SilentlyContinue)
    Remove-Item $listFile -Force -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        if ($line -notmatch '^\S+\s+\S+\s+\S+\s+\S+\s+(\S+)\s+\d{4}-\d{2}-\d{2}\s+\S+\s+(.+)$') { continue }
        $remoteSize = [int64]$Matches[1]
        $name = ($Matches[2] -replace ' -> .*$', '') -replace '\\(.)', '$1'
        if ($name -eq '.' -or $name -eq '..' -or $name -eq '') { continue }
        $type = $line.Substring(0, 1)
        $childSrc = "$RemoteDir/$name"
        $childDst = Join-Path $LocalDir $name
        if ($type -eq 'd') {
            Pull-RemoteDir $childSrc $childDst
        } else {
            $script:pulledCount++
            if ((Test-Path $childDst -PathType Leaf) -and (Get-Item $childDst).Length -eq $remoteSize) {
                Write-Host "[$script:pulledCount] 跳过已拉: $name"
            } else {
                Write-Host "[$script:pulledCount] $name"
                & $adb -s $serial pull "$childSrc" "$childDst"
                if ($LASTEXITCODE -ne 0) { throw "拉取失败: $childSrc" }
            }
        }
    }
}

foreach ($d in $dirs) {
    $src = "$remote/$d"
    $dst = Join-Path $local $d

    $exists = & $adb -s $serial shell "[ -d '$src' ] && echo yes || echo no"
    if ($exists.Trim() -ne "yes") {
        Write-Host "跳过（手机上不存在）: $d"
        continue
    }

    # adb pull 整目录时在 Windows 下会漏建子目录（Not a directory），故递归枚举、只逐个拉文件，各级目录由脚本预建
    Write-Host "拉取: $d"
    Pull-RemoteDir $src $dst

    # 校验：手机上文件数 vs 本机文件数
    $remoteCount = (& $adb -s $serial shell "find '$src' -type f 2>/dev/null | wc -l").Trim()
    $localCount  = (Get-ChildItem -Path $dst -Recurse -File -ErrorAction SilentlyContinue).Count
    Write-Host "  $d  手机=$remoteCount 本机=$localCount"

    if ($remoteCount -ne $localCount) {
        Write-Host "  文件数不一致，保留手机上的源目录，不删除"
        continue
    }

    if ($DeleteAfter) {
        & $adb -s $serial shell "rm -rf '$src'"
        Write-Host "  已删除手机上的: $d"
    }
}

Write-Host "完成。目标目录: $local"
