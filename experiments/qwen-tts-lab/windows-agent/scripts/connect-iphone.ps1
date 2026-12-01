# Run manually in Administrator PowerShell on Windows, on a trusted Private LAN.
# This creates only the named rule and one explicit address/port forward.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ListenAddress,
    [string]$Distro = 'Ubuntu-24.04',
    [ValidateRange(1024,65535)][int]$Port = 8443,
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open PowerShell as Administrator to manage this specific port forward.'
}
$address = [System.Net.IPAddress]::Parse($ListenAddress)
if ($address.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) { throw 'Use an IPv4 address.' }
if ($ListenAddress -eq '0.0.0.0' -or $ListenAddress.StartsWith('127.')) { throw 'Use this Windows PC LAN IPv4 address.' }
$ruleName = "QwenVoice-$ListenAddress-$Port"
if ($Remove) {
    netsh interface portproxy delete v4tov4 "listenaddress=$ListenAddress" "listenport=$Port"
    Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Write-Host 'Removed this Qwen Voice port forward and firewall rule.'
    exit
}
if (-not (Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -eq $ListenAddress)) {
    throw 'ListenAddress must belong to this Windows PC.'
}
$wslOutput = & wsl.exe -d $Distro -- hostname -I
if ($LASTEXITCODE -ne 0) { throw 'Could not read the WSL address. Check the distro name with wsl -l -v.' }
$wslAddress = (($wslOutput.Trim() -split '\s+') | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' } | Select-Object -First 1)
if (-not $wslAddress) { throw 'No WSL IPv4 address found.' }
# Detect an existing listener before altering it. Rerun is allowed only for our named rule.
$existing = netsh interface portproxy show v4tov4
$escaped = [Regex]::Escape($ListenAddress)
if (($existing -match "^\s*$escaped\s+$Port\s+") -and -not (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue)) {
    throw 'A different port forward already exists here; choose another port.'
}
netsh interface portproxy add v4tov4 "listenaddress=$ListenAddress" "listenport=$Port" "connectaddress=$wslAddress" "connectport=$Port"
if ($LASTEXITCODE -ne 0) { throw 'Port forwarding failed.' }
if (-not (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name $ruleName -DisplayName 'Qwen Voice (private LAN)' -Direction Inbound -Action Allow `
        -Protocol TCP -LocalAddress $ListenAddress -LocalPort $Port -RemoteAddress LocalSubnet -Profile Private | Out-Null
}
Write-Host "iPhone on the same Wi-Fi: https://${ListenAddress}:$Port"
Write-Host 'Install and trust var/tls/qwen-voice-ca.cer on the iPhone first. Rerun after the WSL IP changes.'
