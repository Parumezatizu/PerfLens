function Read-ManualUacJson {
    [CmdletBinding()]
    param([Parameter(Mandatory=$true)][string]$LiteralPath)

    $json = Get-Content -LiteralPath $LiteralPath -Raw -Encoding UTF8 -ErrorAction Stop
    ConvertFrom-Json -InputObject $json -ErrorAction Stop
}

function Get-ManualUacChildSummary {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][psobject]$ChildRecord,
        [Parameter(Mandatory=$true)][psobject]$ParentToken
    )

    [ordered]@{
        state = [string]$ChildRecord.state
        exit_code = $ChildRecord.exit_code
        token = $ChildRecord.token
        same_user_sid = [bool]($ChildRecord.token.user_sid -eq $ParentToken.user_sid)
        same_interactive_session = [bool]($ChildRecord.token.session_id -eq $ParentToken.session_id)
        security_events_state = [string]$ChildRecord.security_events_state
        security_event_count = $ChildRecord.security_event_count
    }
}

Export-ModuleMember -Function Read-ManualUacJson, Get-ManualUacChildSummary
