$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    throw "Windows PowerShell 5.1 is required; found $($PSVersionTable.PSVersion)."
}
Import-Module (Join-Path $PSScriptRoot 'manual_uac_json.psm1') -Force

$temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) ('perflens-uac-json-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporaryRoot | Out-Null
try {
    $unicodeText = 'probe-' + [string][char]0x6F22 + [string][char]0x5B57
    $securityEvents = @(for ($index = 0; $index -lt 978; $index++) {
        [ordered]@{
            event_id = 4624
            sequence = $index
            message = $unicodeText
            detail = ('x' * 1024)
        }
    })
    $fixture = [ordered]@{
        state = 'complete'
        exit_code = 0
        note = $unicodeText
        token = [ordered]@{
            user_sid = 'S-1-5-21-111-222-333-1001'
            session_id = 3
            integrity = 'high'
            is_admin = $true
        }
        security_events_state = 'captured'
        security_event_count = 978
        events = $securityEvents
    }
    $fixturePath = Join-Path $temporaryRoot 'elevated_child_result.json'
    $json = ConvertTo-Json -InputObject $fixture -Depth 8 -Compress
    [IO.File]::WriteAllText($fixturePath, $json, [Text.UTF8Encoding]::new($false))
    $bytes = [IO.File]::ReadAllBytes($fixturePath)
    if ($bytes.Length -lt 3 -or ($bytes[0] -eq 239 -and $bytes[1] -eq 187 -and $bytes[2] -eq 191)) {
        throw 'The UTF-8 fixture must not contain a BOM.'
    }

    $parsed = Read-ManualUacJson -LiteralPath $fixturePath
    if ($parsed.note -cne $unicodeText) { throw 'Non-ASCII JSON text did not round-trip through the helper.' }
    if ($parsed.events.Count -ne 978) { throw 'Nested JSON event array was not read completely.' }

    $parentToken = [pscustomobject]@{
        user_sid = 'S-1-5-21-111-222-333-1001'
        session_id = 3
    }
    $summary = Get-ManualUacChildSummary -ChildRecord $parsed -ParentToken $parentToken
    if ($summary.state -ne 'complete') { throw 'Child completion state was not aggregated.' }
    if ($summary.exit_code -ne 0) { throw 'Child exit code was not aggregated.' }
    if (-not $summary.same_user_sid) { throw 'Same-user comparison was not aggregated.' }
    if (-not $summary.same_interactive_session) { throw 'Same-session comparison was not aggregated.' }
    if ($summary.security_events_state -ne 'captured' -or $summary.security_event_count -ne 978) {
        throw 'Security event status/count were not aggregated.'
    }
    if ($summary.Contains('events')) { throw 'The compact summary must not copy the full event array.' }

    Write-Output 'PASS: UTF-8 JSON parsing and child-result aggregation'
}
finally {
    Remove-Item -LiteralPath $temporaryRoot -Recurse -Force
}
