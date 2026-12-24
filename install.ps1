# Adds bloodsh to opencode, and to Antigravity if you have it. Run it from the unzipped folder.
# -Uninstall takes it out again. opencode's own shell stays available unless you pass -Only.
param([switch]$Uninstall, [switch]$Only, [string]$ConfigDir = "$env:USERPROFILE\.config\opencode", [string]$Antigravity = "$env:USERPROFILE\.gemini\config", [string]$To = "$env:USERPROFILE\.bloodsh")
$ErrorActionPreference = 'Stop'
$file = Join-Path $ConfigDir 'opencode.json'
$rules = Join-Path $ConfigDir 'AGENTS.md'
$utf8 = New-Object Text.UTF8Encoding $false
$begin = '<!-- bloodsh -->'; $end = '<!-- /bloodsh -->'
$skill = Join-Path $ConfigDir 'skills\bloodsh'
$plugin = Join-Path $Antigravity 'plugins\bloodsh'

if (Test-Path (Join-Path $ConfigDir 'opencode.jsonc')) { throw "You use opencode.jsonc. Rename it to opencode.json (without comments) or add bloodsh to it by hand." }
New-Item -ItemType Directory -Force $ConfigDir | Out-Null
$c = if (Test-Path $file) { [IO.File]::ReadAllText($file) | ConvertFrom-Json } else { [pscustomobject]@{ '$schema' = 'https://opencode.ai/config.json' } }
function Set-Prop($o, $name, $value) { $o | Add-Member -NotePropertyName $name -NotePropertyValue $value -Force }

if (!$Uninstall) {
    $rule = [IO.File]::ReadAllText("$PSScriptRoot\agent\rule.md")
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
if (!$Uninstall) { $text = $text.TrimEnd() + "`n`n$begin`n" + $rule + "$end`n" }
[IO.File]::WriteAllText($rules, $text.TrimStart(), $utf8)

# These two folders hold nothing but bloodsh.
foreach ($d in $skill, $plugin) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
if (!$Uninstall) {
    New-Item -ItemType Directory -Force $skill | Out-Null
    Copy-Item "$PSScriptRoot\agent\skill\SKILL.md" $skill
    if (Test-Path $Antigravity) {
        New-Item -ItemType Directory -Force "$plugin\rules", "$plugin\skills\bloodsh" | Out-Null
        $server = [pscustomobject]@{ mcpServers = [pscustomobject]@{ bloodsh = [pscustomobject]@{ command = "$To\bloodsh.exe"; args = @() } } }
        [IO.File]::WriteAllText("$plugin\plugin.json", '{ "name": "bloodsh" }', $utf8)
        [IO.File]::WriteAllText("$plugin\mcp_config.json", ($server | ConvertTo-Json -Depth 8), $utf8)
        [IO.File]::WriteAllText("$plugin\rules\AGENTS.md", $rule, $utf8)
        Copy-Item "$PSScriptRoot\agent\skill\SKILL.md" "$plugin\skills\bloodsh"
        "Added to Antigravity."
    }
}
if ($Uninstall) { "Removed. You can delete $To." } else { "Added to opencode. Restart both apps." }
