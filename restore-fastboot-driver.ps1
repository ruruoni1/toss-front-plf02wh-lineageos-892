$ErrorActionPreference = 'Stop'
$instanceId = 'USB\VID_18D1&PID_D00D\FDXXXXXXXXXXX'
$regPath = 'HKLM:\SYSTEM\CurrentControlSet\Enum\USB\VID_18D1&PID_D00D\FDXXXXXXXXXXX\Device Parameters'
$androidGuid = '{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}'
$resultPath = 'D:\Toss\tossGPT\restore-fastboot-driver-result.txt'
try {
    $device = Get-PnpDevice -InstanceId $instanceId -ErrorAction Stop
    if ($device.Service -ne 'WinUSB') { throw "Unexpected USB service: $($device.Service)" }
    $before = @((Get-ItemProperty -LiteralPath $regPath -Name DeviceInterfaceGUIDs).DeviceInterfaceGUIDs)
    $after = @($before) + @($androidGuid) | Select-Object -Unique
    New-ItemProperty -LiteralPath $regPath -Name DeviceInterfaceGUIDs -PropertyType MultiString -Value $after -Force | Out-Null
    $restart = & pnputil /restart-device $instanceId 2>&1 | Out-String
    $actual = @((Get-ItemProperty -LiteralPath $regPath -Name DeviceInterfaceGUIDs).DeviceInterfaceGUIDs)
    @('Before: ' + ($before -join ', '), 'After: ' + ($actual -join ', '), 'Restart: ' + $restart.Trim()) | Set-Content -LiteralPath $resultPath -Encoding utf8
} catch {
    ('ERROR: ' + $_.Exception.Message) | Set-Content -LiteralPath $resultPath -Encoding utf8
}
