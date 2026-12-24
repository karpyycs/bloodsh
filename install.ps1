# Adds bloodsh to opencode. Run it from the unzipped folder. -Uninstall takes it out again.
# opencode's own shell stays available unless you pass -Only.
param([switch]$Uninstall, [switch]$Only, [string]$ConfigDir = "$env:USERPROFILE\.config\opencode", [string]$To = "$env:USERPROFILE\.bloodsh")
$ErrorActionPreference = 'Stop'
$file = Join-Path $ConfigDir 'opencode.json'
$rules = Join-Path $ConfigDir 'AGENTS.md'
$utf8 = New-Object Text.UTF8Encoding $false
$begin = '<!-- bloodsh -->'; $end = '<!-- /bloodsh -->'
$rule = @"
$begin
# Commands
Use the bloodsh tools for shell commands. Put all independent commands in ONE run_batch call. Use run only when you need one result to decide the next command. Search with rg, not grep -r. For a server that must stay up, use run with keep: true and a trailing &.
$end
"@

if (Test-Path (Join-Path $ConfigDir 'opencode.jsonc')) { throw "You use opencode.jsonc. Rename it to opencode.json (without comments) or add bloodsh to it by hand." }
New-Item -ItemType Directory -Force $ConfigDir | Out-Null
$c = if (Test-Path $file) { [IO.File]::ReadAllText($file) | ConvertFrom-Json } else { [pscustomobject]@{ '$schema' = 'https://opencode.ai/config.json' } }
function Set-Prop($o, $name, $value) { $o | Add-Member -NotePropertyName $name -NotePropertyValue $value -Force }

if (!$Uninstall) {
    if (!(Test-Path "$PSScriptRoot\bloodsh.exe")) { throw "bloodsh.exe is not next to this script." }
    New-Item -ItemType Directory -Force "$To\tools" | Out-Null
    # A running bloodsh.exe can be renamed but not overwritten.
    Get-ChildItem "$To\*.old" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    if (Test-Path "$To\bloodsh.exe") { Move-Item "$To\bloodsh.exe" "$To\bloodsh-$(Get-Random).old" }
    Copy-Item "$PSScriptRoot\bloodsh.exe" $To -Force
    Copy-Item "$PSScriptRoot\tools\rg.exe" "$To\tools" -Force -ErrorAction SilentlyContinue
}
if ((Test-Path $file) -and !(Test-Path "$file.before-bloodsh")) { Copy-Item $file "$file.before-bloodsh" }

if (!$c.mcp) { Set-Prop $c 'mcp' ([pscustomobject]@{}) }
if (!$c.mcp.servers) { Set-Prop $c.mcp 'servers' ([pscustomobject]@{}) }
$c.mcp.servers.PSObject.Properties.Remove('bloodsh')
$keep = @($c.permissions | Where-Object { $_ -and !($_.action -eq 'shell' -and $_.resource -eq '*' -and $_.effect -eq 'deny') })
if (!$Uninstall) {
    Set-Prop $c.mcp.servers 'bloodsh' ([pscustomobject]@{ type = 'local'; command = @("$To\bloodsh.exe"); codemode = $false; timeout = [pscustomobject]@{ execution = 3600000 } })
    if ($Only) { $keep += [pscustomobject]@{ action = 'shell'; resource = '*'; effect = 'deny' } }
}
if ($keep.Count) { Set-Prop $c 'permissions' $keep } else { $c.PSObject.Properties.Remove('permissions') }
[IO.File]::WriteAllText($file, ($c | ConvertTo-Json -Depth 32), $utf8)

$text = if (Test-Path $rules) { [IO.File]::ReadAllText($rules) } else { '' }
$text = [regex]::Replace($text, "(?s)\r?\n?$begin.*?$end\r?\n?", '')
if (!$Uninstall) { $text = $text.TrimEnd() + "`n`n" + $rule + "`n" }
[IO.File]::WriteAllText($rules, $text.TrimStart(), $utf8)
if ($Uninstall) { "Removed from opencode. You can delete $To." } else { "Done. Restart opencode." }
