param(
  [string]$Phase = 'all',      # all | copy | merge
  [int]$BatchSize = 8
)
$ErrorActionPreference = 'Stop'

$stagingRoot = 'D:\PARK\CRVedio\staging'
$mergedDir   = 'D:\PARK\CRVedio\merged_1701'
$keptDir     = 'D:\PARK\CRVedio\_未完成\视频目录_1701'
$dupDir      = 'D:\PARK\CRVedio\_重复_1701'
$doneFile    = 'D:\PARK\CRVedio\_记录\done_1701.txt'
$titlesCache = 'D:\PARK\CRVedio\_记录\汇总数据\titles_cache.json'
$logPath     = 'D:\PARK\CRVedio\_记录\日志\process_1701_batch.out.txt'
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
  return @(Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue).Count
}
function Get-SourceFolder {
  $sh = New-Object -ComObject Shell.Application
  $pc = $sh.Namespace(17)
  $dev = $pc.Items() | Where-Object { $_.Name -eq 'HON' } | Select-Object -First 1
  if(-not $dev){ return $null }
  $f = $dev.GetFolder
  $internal = $f.Items() | Where-Object { $_.Name -match '内部存储|Internal storage' } | Select-Object -First 1
  if(-not $internal){ return $null }
  $f = $internal.GetFolder
  foreach($seg in @('Download','QQBrowser','1701478913019','视频')){
    $item = $f.Items() | Where-Object { $_.Name -eq $seg } | Select-Object -First 1
    if(-not $item){ return $null }
    $f = $item.GetFolder
  }
  return @{ sh = $sh; f = $f }
}

$titles = @{}
if(Test-Path $titlesCache){
  $j = Get-Content $titlesCache -Raw -Encoding UTF8 | ConvertFrom-Json
  foreach($pr in $j.PSObject.Properties){ $titles[$pr.Name] = $pr.Value }
}
$done = @{}
Get-Content $doneFile -Encoding UTF8 -ErrorAction SilentlyContinue | ForEach-Object { if($_.Trim()){ $done[$_.Trim()] = $true } }

$src = Get-SourceFolder
if(-not $src){ Log 'device HON or path not found'; exit 1 }
$allNames = @($src.f.Items() | Where-Object { $_.IsFolder -and $_.Name.StartsWith('.') } | ForEach-Object { $_.Name })
$remaining = @($allNames | Where-Object { -not $done.ContainsKey($_) })
Log "hidden_dirs=$($allNames.Count) remaining=$($remaining.Count) batch_size=$BatchSize phase=$Phase"

$expectedFile = 'D:\PARK\CRVedio\_记录\汇总数据\expected_1701.json'
$expected = @{}
if(Test-Path $expectedFile){
  $j = Get-Content $expectedFile -Raw -Encoding UTF8 | ConvertFrom-Json
  foreach($pr in $j.PSObject.Properties){ $expected[$pr.Name] = [int]$pr.Value }
}

# ---------------- Phase 1: copy in batches with stall detection ----------------
if($Phase -eq 'all' -or $Phase -eq 'copy'){
  # expected counts are computed lazily per batch (via WPD) and cached in expected_1701.json
  Log "copy phase started (expected cache: $($expected.Count))"
  $attempt = 0
  while($remaining.Count -gt 0 -and $attempt -lt 4){
    $attempt++
    Log "COPY round $attempt remaining=$($remaining.Count)"
    $src = Get-SourceFolder
    if(-not $src){ Log '  device lost; retry later'; Start-Sleep -Seconds 10; continue }
    $items = @($src.f.Items() | Where-Object { $_.IsFolder -and ($remaining -contains $_.Name) })
    if($items.Count -eq 0){ Log '  no items found in WPD'; break }
    $map = @{}
    foreach($it in $items){ $map[$it.Name] = $it }
    $names = @($items | ForEach-Object { $_.Name })
    $stalled = $false
    for($i=0; $i -lt $names.Count -and -not $stalled; $i += $BatchSize){
      $batch = @($names[$i..([Math]::Min($i+$BatchSize-1,$names.Count-1))])
      $t0 = Get-Date
      $need = @{}
      foreach($n in $batch){
        if(-not $expected.ContainsKey($n)){ $expected[$n] = Count-Wpd $map[$n].GetFolder }
        $expectedN = $expected[$n]
        if((Count-Local (Join-Path $stagingRoot $n)) -lt $expectedN){ $need[$n] = $expectedN }
      }
      $obj = @{}
      foreach($k in $expected.Keys){ $obj[$k] = $expected[$k] }
      ([pscustomobject]$obj | ConvertTo-Json) | Out-File $expectedFile -Encoding utf8
      if($need.Count -eq 0){
        foreach($n in $batch){ $remaining = @($remaining | Where-Object { $_ -ne $n }) }
        continue
      }
      $destNs = $src.sh.Namespace($stagingRoot)
      foreach($n in $need.Keys){ $destNs.CopyHere($map[$n], 0x14) }
      $deadline = (Get-Date).AddMinutes(12)
      $lastTotal = -1; $lastChange = Get-Date
      while((Get-Date) -lt $deadline){
        Start-Sleep -Seconds 5
        $total = 0; $okAll = $true
        foreach($n in $need.Keys){
          $c = Count-Local (Join-Path $stagingRoot $n)
          $total += $c
          if($c -lt $need[$n]){ $okAll = $false }
        }
        if($okAll){ break }
        if($total -ne $lastTotal){ $lastTotal = $total; $lastChange = Get-Date }
        elseif(((Get-Date) - $lastChange).TotalSeconds -gt 45){ $stalled = $true; break }
      }
      $bad = @()
      foreach($n in $need.Keys){
        $c = Count-Local (Join-Path $stagingRoot $n)
        if($c -lt $need[$n]){ $bad += $n } else { $remaining = @($remaining | Where-Object { $_ -ne $n }) }
      }
      $sec = [math]::Round(((Get-Date)-$t0).TotalSeconds)
      if($bad.Count -eq 0){ Log "  batch @$($i+1) OK dirs=$($batch.Count) elapsed=${sec}s remaining=$($remaining.Count)" }
      else { Log "  batch @$($i+1) STALL/INCOMPLETE after ${sec}s bad=$($bad.Count) remaining=$($remaining.Count)"; $stalled = $true }
    }
    if($stalled){ Log '  round stalled - recreating shell and continuing' }
  }
  Log "COPY PHASE DONE remaining=$($remaining.Count)"
}

# ---------------- Phase 2: merge everything staged ----------------
if($Phase -eq 'all' -or $Phase -eq 'merge'){
  $illegal = [char[]]'<>:"/\|?*'
  $dirs = @(Get-ChildItem $stagingRoot -Directory -Force -ErrorAction SilentlyContinue | Sort-Object Name)
  $stats = @{merged=0; kept=0}
  $n = 0
  foreach($di in $dirs){
    $n++
    $d = $di.Name
    if($done.ContainsKey($d)){ continue }
    $expCnt = if($expected.ContainsKey($d)){ $expected[$d] } else { -1 }
    $localCnt = @(Get-ChildItem $di.FullName -Recurse -File -Force -ErrorAction SilentlyContinue).Count
    if($expCnt -ge 0 -and $localCnt -lt $expCnt){
      Log "[$n] SKIP $d - copy incomplete ($localCnt/$expCnt), keep in staging"
      continue
    }
    $localDir = $di.FullName
    $entries = Get-ChildItem $localDir -File -Force -ErrorAction SilentlyContinue
    $ts = @($entries | Where-Object { $_.Name -match '^\d+\.ts$' } | Sort-Object { [int]($_.Name -replace '\.ts$','') })
    $lm = Join-Path $localDir '0.lm3u8'
    $hashPl = @($entries | Where-Object { $_.Name -match '\.m3u8$' -and $_.Name -ne '0.lm3u8' } | Select-Object -First 1)
    $hasKey = Test-Path (Join-Path $localDir '0.key')

    if($ts.Count -eq 0 -or (-not $hasKey -and -not (Test-Path $lm)) -or (-not (Test-Path $lm) -and $hashPl.Count -eq 0)){
      Log "[$n] INCOMPLETE $d ts=$($ts.Count) key=$hasKey - kept"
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
      $i = 2
      while(Test-Path $outPath){ $outPath = [IO.Path]::Combine($mergedDir, $outName + "_$i.mp4"); $i++ }
    }

    $pl = Join-Path $localDir '_local.m3u8'
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    if(Test-Path $lm){
      $txt = Get-Content $lm -Raw -Encoding UTF8
      $txt = $txt -replace 'URI="file://[^"]*/0\.key"', 'URI="0.key"'
      $txt = $txt -replace 'file:///\S+/(\d+\.ts)', '$1'
      [System.IO.File]::WriteAllText($pl, $txt, $utf8NoBom)
    } else {
      $hTxt = Get-Content $hashPl[0].FullName -Raw -Encoding UTF8
      $iv = ''
      $m = [regex]::Match($hTxt, 'IV=(0x[0-9a-fA-F]+)')
      if($m.Success){ $iv = ",IV=$($m.Groups[1].Value)" }
      $plLines = @('#EXTM3U','#EXT-X-VERSION:3','#EXT-X-TARGETDURATION:5','#EXT-X-MEDIA-SEQUENCE:0',"#EXT-X-KEY:METHOD=AES-128,URI=`"0.key`"$iv")
      foreach($t in $ts){ $plLines += '#EXTINF:5.000,'; $plLines += $t.Name }
      $plLines += '#EXT-X-ENDLIST'
      [System.IO.File]::WriteAllText($pl, ($plLines -join "`n") + "`n", $utf8NoBom)
    }

    & $ffmpeg -y -loglevel error -allowed_extensions ALL -i $pl -c copy -movflags +faststart $outPath 2>$null
    Remove-Item $pl -Force -ErrorAction SilentlyContinue
    if($LASTEXITCODE -ne 0 -or -not (Test-Path $outPath)){
      Log "[$n] MERGE FAIL $d - kept"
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
    Log "[$n] MERGED $d -> $(Split-Path $outPath -Leaf) size=$((Get-Item $outPath).Length)"
  }
  Log "MERGE PHASE DONE $($stats | ConvertTo-Json -Compress)"
}
Log "ALL DONE"
