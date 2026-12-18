param([int]$MaxDirs = 0)
$ErrorActionPreference = 'Stop'

$stagingRoot = 'D:\PARK\CRVedio\staging'
$mergedDir   = 'D:\PARK\CRVedio\merged_1701'
$keptDir     = 'D:\PARK\CRVedio\_未完成\视频目录_1701'
$dupDir      = 'D:\PARK\CRVedio\_重复_1701'
$doneFile    = 'D:\PARK\CRVedio\_记录\done_1701.txt'
$titlesCache = 'D:\PARK\CRVedio\_记录\汇总数据\titles_cache.json'
$logPath     = 'D:\PARK\CRVedio\_记录\日志\process_1701_mtp.out.txt'
$ffmpeg = (Get-Command ffmpeg).Source

foreach($d in @($stagingRoot,$mergedDir,$keptDir,$dupDir)){ New-Item -ItemType Directory -Force $d | Out-Null }
if(-not (Test-Path $doneFile)){ New-Item -ItemType File $doneFile | Out-Null }

function Log($m){
  $line = "$(Get-Date -Format 'HH:mm:ss') $m"
  $line | Out-File $logPath -Append -Encoding utf8
}

function Count-Wpd($folder){
  $n = 0
  foreach($it in $folder.Items()){
    if($it.IsFolder){ $n += Count-Wpd $it.GetFolder } else { $n++ }
  }
  return $n
}

function Count-Local($p){
  if(-not (Test-Path $p)){ return 0 }
  return (Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object).Count
}

function Sum-Local($p){
  if(-not (Test-Path $p)){ return 0 }
  return ((Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum)
}

$titles = @{}
if(Test-Path $titlesCache){
  $j = Get-Content $titlesCache -Raw -Encoding UTF8 | ConvertFrom-Json
  foreach($pr in $j.PSObject.Properties){ $titles[$pr.Name] = $pr.Value }
}
Log "titles=$($titles.Count)"

$done = @{}
Get-Content $doneFile -Encoding UTF8 -ErrorAction SilentlyContinue | ForEach-Object { if($_.Trim()){ $done[$_.Trim()] = $true } }
Log "already_done=$($done.Count)"

$shell = New-Object -ComObject Shell.Application
$pc = $shell.Namespace(17)
$dev = $pc.Items() | Where-Object { $_.Name -eq 'HON' } | Select-Object -First 1
if(-not $dev){ Log 'device HON not found'; exit 1 }
$f = $dev.GetFolder
$internal = $f.Items() | Where-Object { $_.Name -match '内部存储|Internal storage' } | Select-Object -First 1
if(-not $internal){ Log 'internal storage not found'; exit 1 }
$f = $internal.GetFolder
foreach($seg in @('Download','QQBrowser','1701478913019','视频')){
  $item = $f.Items() | Where-Object { $_.Name -eq $seg } | Select-Object -First 1
  if(-not $item){ Log "missing segment $seg"; exit 1 }
  $f = $item.GetFolder
}

$dirItems = @($f.Items() | Where-Object { $_.IsFolder -and $_.Name.StartsWith('.') })
Log "hidden_dirs=$($dirItems.Count)"

$illegal = [char[]]'<>:"/\|?*'
$t0 = Get-Date
$processed = 0
$stats = @{merged=0; kept=0; skipped=0}

foreach($dirItem in $dirItems){
  $d = $dirItem.Name
  if($done.ContainsKey($d)){ $stats.skipped++; continue }
  if($MaxDirs -gt 0 -and $processed -ge $MaxDirs){ break }
  $processed++

  $localDir = Join-Path $stagingRoot $d
  $expected = Count-Wpd $dirItem.GetFolder
  Log "[$processed] $d pull start expected=$expected"

  $destNs = $shell.Namespace($stagingRoot)
  $destNs.CopyHere($dirItem, 0x14)

  $deadline = (Get-Date).AddMinutes(5)
  $last = -1; $stable = 0
  while((Get-Date) -lt $deadline){
    Start-Sleep -Seconds 3
    $n = Count-Local $localDir
    if($n -eq $expected){ break }
    if($n -eq $last){ $stable++ } else { $stable = 0; $last = $n }
    if($stable -ge 5){ break }
  }
  $n = Count-Local $localDir
  Log "  copied local=$n remote=$expected"
  if($n -ne $expected){
    Log "  INCOMPLETE copy - kept for retry"
    $stats.kept++
    continue
  }

  $entries = Get-ChildItem $localDir -File -Force
  $ts = @($entries | Where-Object { $_.Name -match '^\d+\.ts$' } | Sort-Object { [int]($_.Name -replace '\.ts$','') })
  $lm = Join-Path $localDir '0.lm3u8'
  $hashPl = @($entries | Where-Object { $_.Name -match '\.m3u8$' -and $_.Name -ne '0.lm3u8' } | Select-Object -First 1)
  $hasKey = Test-Path (Join-Path $localDir '0.key')

  if($ts.Count -eq 0 -or (-not $hasKey -and -not (Test-Path $lm)) -or (-not (Test-Path $lm) -and $hashPl.Count -eq 0)){
    Log "  INCOMPLETE ts=$($ts.Count) key=$hasKey - kept"
    if(Test-Path (Join-Path $keptDir $d)){ Remove-Item (Join-Path $keptDir $d) -Recurse -Force }
    Move-Item $localDir (Join-Path $keptDir $d)
    $stats.kept++
    $d | Out-File $doneFile -Append -Encoding utf8
    continue
  }

  $title = $titles[$d]
  $outName = if($title){ $title } else { $d.TrimStart('.') }
  foreach($c in $illegal){ $outName = $outName.Replace([string]$c, '_') }
  $outPath = Join-Path $mergedDir ($outName + '.mp4')
  if(Test-Path $outPath){
    $base = $outPath
    $i = 2
    while(Test-Path $outPath){ $outPath = [IO.Path]::Combine($mergedDir, $outName + "_$i.mp4"); $i++ }
  }

  $pl = Join-Path $localDir '_local.m3u8'
  if(Test-Path $lm){
    $txt = Get-Content $lm -Raw -Encoding UTF8
    $txt = $txt -replace 'URI="file://[^"]*/0\.key"', 'URI="0.key"'
    $txt = $txt -replace 'file:///\S+/(\d+\.ts)', '$1'
    [System.IO.File]::WriteAllText($pl, $txt, (New-Object System.Text.UTF8Encoding($false)))
  } else {
    $hTxt = Get-Content $hashPl[0].FullName -Raw -Encoding UTF8
    $iv = ''
    $m = [regex]::Match($hTxt, 'IV=(0x[0-9a-fA-F]+)')
    if($m.Success){ $iv = ",IV=$($m.Groups[1].Value)" }
    $plLines = @('#EXTM3U','#EXT-X-VERSION:3','#EXT-X-TARGETDURATION:5','#EXT-X-MEDIA-SEQUENCE:0',"#EXT-X-KEY:METHOD=AES-128,URI=`"0.key`"$iv")
    foreach($t in $ts){ $plLines += '#EXTINF:5.000,'; $plLines += $t.Name }
    $plLines += '#EXT-X-ENDLIST'
    [System.IO.File]::WriteAllText($pl, ($plLines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))
  }

  & $ffmpeg -y -loglevel error -allowed_extensions ALL -i $pl -c copy -movflags +faststart $outPath 2>$null
  Remove-Item $pl -Force -ErrorAction SilentlyContinue
  if($LASTEXITCODE -ne 0 -or -not (Test-Path $outPath)){
    Log "  MERGE FAIL kept"
    if(Test-Path $outPath){ Remove-Item $outPath -Force }
    if(Test-Path (Join-Path $keptDir $d)){ Remove-Item (Join-Path $keptDir $d) -Recurse -Force }
    Move-Item $localDir (Join-Path $keptDir $d)
    $stats.kept++
    $d | Out-File $doneFile -Append -Encoding utf8
    continue
  }
  Remove-Item $localDir -Recurse -Force
  $stats.merged++
  $d | Out-File $doneFile -Append -Encoding utf8
  Log "  MERGED -> $(Split-Path $outPath -Leaf) size=$((Get-Item $outPath).Length)"
}

Log "DONE $($stats | ConvertTo-Json -Compress) elapsed_min=$([math]::Round(((Get-Date)-$t0).TotalMinutes,1))"
