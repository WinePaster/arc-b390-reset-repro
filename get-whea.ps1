# Save the hardware error records (CPER) that Windows logged at boot as .cper files.
#
#   powershell -ExecutionPolicy Bypass -File get-whea.ps1      (run as Administrator)
#   python bert_decode.py whea-records\*fatal*.cper
#
# Looks in both places Windows may put them (System log / WHEA-Logger, and the
# Kernel-WHEA "Errors" channel) and keeps every binary field that starts with "CPER".
# Read-only: nothing in the event logs is changed.
$out = Join-Path $PSScriptRoot 'whea-records'
New-Item -ItemType Directory -Force $out | Out-Null
$sevName = @('recoverable', 'fatal', 'corrected', 'info')
$sources = @(
    @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-WHEA-Logger' },
    @{ LogName = 'Microsoft-Windows-Kernel-WHEA/Errors' }
)
$seen = @{}; $n = 0
foreach ($filter in $sources) {
    $events = @(Get-WinEvent -FilterHashtable $filter -ErrorAction SilentlyContinue)
    Write-Host ("{0}: {1} events" -f $filter.LogName, $events.Count)
    foreach ($e in ($events | Sort-Object TimeCreated)) {
        foreach ($p in $e.Properties) {
            $v = $p.Value
            if ($v -isnot [byte[]] -or $v.Length -lt 128) { continue }
            if ($v[0] -ne 0x43 -or $v[1] -ne 0x50 -or $v[2] -ne 0x45 -or $v[3] -ne 0x52) { continue }
            # bytes 96..103 are the CPER record id: skip a record already saved from the other log
            $id = [BitConverter]::ToString($v, 96, 8)
            if ($seen.ContainsKey($id)) { continue }
            $seen[$id] = $true
            $sev = [BitConverter]::ToUInt32($v, 12)
            $label = if ($sev -lt 4) { $sevName[$sev] } else { "sev$sev" }
            $name = '{0:yyyyMMdd-HHmmss}-{1}-{2:d2}.cper' -f $e.TimeCreated, $label, $n
            [IO.File]::WriteAllBytes((Join-Path $out $name), $v)
            $n++
        }
    }
}
Write-Host "$n records saved to $out"
if ($n -eq 0) { Write-Host 'No records found. If you are not running as Administrator, try again as Administrator.' }
