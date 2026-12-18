$sh = New-Object -ComObject Shell.Application
$pc = $sh.Namespace(17)
$dev = $pc.Items() | Where-Object { $_.Name -eq 'HON' } | Select-Object -First 1
if(-not $dev){ Write-Output 'NODEV'; exit 1 }
$f = $dev.GetFolder
$internal = $f.Items() | Where-Object { $_.Name -match '内部存储|Internal storage' } | Select-Object -First 1
if(-not $internal){ Write-Output 'NOINTERNAL'; exit 1 }
$f = $internal.GetFolder
foreach($seg in @('Download','QQBrowser','1701478913019','视频')){
  $item = $f.Items() | Where-Object { $_.Name -eq $seg } | Select-Object -First 1
  if(-not $item){ Write-Output "NOSEg $seg"; exit 1 }
  $f = $item.GetFolder
}
foreach($it in $f.Items()){ if($it.IsFolder -and $it.Name.StartsWith('.')){ $it.Name } }
