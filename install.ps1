# Adds bloodsh to opencode and to Antigravity, whichever you have. Run it from the unzipped folder.
# -App opencode or -App antigravity does only that one. -Uninstall takes it out again.
# opencode's own shell stays available unless you pass -Only.
param([ValidateSet('all', 'opencode', 'antigravity')][string]$App = 'all', [switch]$Uninstall, [switch]$Only, [string]$ConfigDir = "$env:USERPROFILE\.config\opencode", [string]$Antigravity = "$env:USERPROFILE\.gemini\config", [string]$To = "$env:USERPROFILE\.bloodsh")
$ErrorActionPreference = 'Stop'
$utf8 = New-Object Text.UTF8Encoding $false
# Blood runs only as many things at once as there are cores. Commands mostly wait, so allow more.
$threads = [pscustomobject]@{ BLOOD_THREADS = '16' }
$opencode = $App -ne 'antigravity'
# Its `.gemini` folder shows that Antigravity is here.
$gravity = $App -ne 'opencode' -and (Test-Path (Split-Path $Antigravity))
if ($App -eq 'antigravity' -and !$gravity) { throw "Antigravity was not found. Open it once, then run this again." }
if ($opencode -and (Test-Path (Join-Path $ConfigDir 'opencode.jsonc'))) { throw "You use opencode.jsonc. Rename it to opencode.json (without comments) or add bloodsh to it by hand." }

# A running app can hold its folder open: what is in it can still go, the empty folder may stay.
function Clear-Folder($path) {
    if (!(Test-Path $path)) { return }
    Get-ChildItem $path -Force | Remove-Item -Recurse -Force
    Remove-Item $path -Force -ErrorAction SilentlyContinue
}

if (!$Uninstall) {
    $rule = [IO.File]::ReadAllText("$PSScriptRoot\agent\rule.md")
    if (!(Test-Path "$PSScriptRoot\bloodsh.exe")) { throw "bloodsh.exe is not next to this script. Unzip the whole folder first." }
    New-Item -ItemType Directory -Force "$To\tools" | Out-Null
    # A running program can be renamed but not overwritten.
    Get-ChildItem "$To\*.old", "$To\tools\*.old" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    foreach ($f in 'bloodsh.exe', 'tools\rg.exe', 'tools\awk.exe') {
        if (!(Test-Path "$PSScriptRoot\$f")) { continue }
        if (Test-Path "$To\$f") { Move-Item "$To\$f" "$To\$f-$(Get-Random).old" }
        Copy-Item "$PSScriptRoot\$f" "$To\$f" -Force
    }
}

if ($opencode) {
    $file = Join-Path $ConfigDir 'opencode.json'
    $rules = Join-Path $ConfigDir 'AGENTS.md'
    $skill = Join-Path $ConfigDir 'skills\bloodsh'
    $begin = '<!-- bloodsh -->'; $end = '<!-- /bloodsh -->'
    New-Item -ItemType Directory -Force $ConfigDir | Out-Null
    $c = if (Test-Path $file) { [IO.File]::ReadAllText($file) | ConvertFrom-Json } else { [pscustomobject]@{ '$schema' = 'https://opencode.ai/config.json' } }
    function Set-Prop($o, $name, $value) { $o | Add-Member -NotePropertyName $name -NotePropertyValue $value -Force }
    if ((Test-Path $file) -and !(Test-Path "$file.before-bloodsh")) { Copy-Item $file "$file.before-bloodsh" }
    if (!$c.mcp) { Set-Prop $c 'mcp' ([pscustomobject]@{}) }
    if (!$c.mcp.servers) { Set-Prop $c.mcp 'servers' ([pscustomobject]@{}) }
    $c.mcp.servers.PSObject.Properties.Remove('bloodsh')
    $keep = @($c.permissions | Where-Object { $_ -and !($_.action -eq 'shell' -and $_.resource -eq '*' -and $_.effect -eq 'deny') })
    if (!$Uninstall) {
        Set-Prop $c.mcp.servers 'bloodsh' ([pscustomobject]@{ type = 'local'; command = @("$To\bloodsh.exe"); environment = $threads; codemode = $false; timeout = [pscustomobject]@{ execution = 3600000 } })
        if ($Only) { $keep += [pscustomobject]@{ action = 'shell'; resource = '*'; effect = 'deny' } }
    }
    if ($keep.Count) { Set-Prop $c 'permissions' $keep } else { $c.PSObject.Properties.Remove('permissions') }
    [IO.File]::WriteAllText($file, ($c | ConvertTo-Json -Depth 32), $utf8)

    $text = if (Test-Path $rules) { [IO.File]::ReadAllText($rules) } else { '' }
    $text = [regex]::Replace($text, "(?s)\r?\n?$begin.*?$end\r?\n?", '')
    if (!$Uninstall) { $text = $text.TrimEnd() + "`n`n$begin`n" + $rule + "$end`n" }
    [IO.File]::WriteAllText($rules, $text.TrimStart(), $utf8)

    # This folder holds nothing but bloodsh.
    Clear-Folder $skill
    if (!$Uninstall) {
        New-Item -ItemType Directory -Force $skill | Out-Null
        Copy-Item "$PSScriptRoot\agent\skill\SKILL.md" $skill
        "Added to opencode. Restart it."
    }
}

if ($gravity) {
    # A plugin of its own: the tools and one short rule. No skill, to save tokens.
    $plugin = Join-Path $Antigravity 'plugins\bloodsh'
    Clear-Folder $plugin
    if (!$Uninstall) {
        New-Item -ItemType Directory -Force "$plugin\rules" | Out-Null
        $server = [pscustomobject]@{ mcpServers = [pscustomobject]@{ bloodsh = [pscustomobject]@{ command = "$To\bloodsh.exe"; args = @(); env = $threads } } }
        [IO.File]::WriteAllText("$plugin\plugin.json", '{ "name": "bloodsh" }', $utf8)
        [IO.File]::WriteAllText("$plugin\mcp_config.json", ($server | ConvertTo-Json -Depth 8), $utf8)
        [IO.File]::WriteAllText("$plugin\rules\AGENTS.md", $rule, $utf8)
        "Added to Antigravity. Restart it."
    }
}
if ($Uninstall) { "Removed. You can delete $To once nothing uses it." }
