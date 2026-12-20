# Records the --dry-run output of every benchmark command in README.md into results/dry-runs/.
# A dry run makes no model calls and writes nothing under .tau2-bench/data/simulations.
# Run from the bench folder in Windows PowerShell:  powershell -File .\record_dry_runs.ps1
# API keys are removed from this process first, so nothing here can spend money.

# Continue, not Stop: Windows PowerShell 5.1 turns native stderr into errors under Stop.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
foreach ($k in "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY") {
    Remove-Item "Env:$k" -ErrorAction SilentlyContinue
}

$run = "uv run --no-sync python run_tau2.py run --benchmark text --language en --domain retail"
$budget = "--user-llm gemini/gemini-3.8-flash --user-llm-args '{\`"reasoning_effort\`":\`"low\`"}' --communicate-judge '{\`"model\`":\`"gemini/gemini-3.8-flash\`"}' --nl-judge-llm gemini/gemini-3.8-flash"

$commands = [ordered]@{
    "official-baseline-full"  = "$run --agent llm_agent --agent-llm deepseek/deepseek-flash --save-to baseline-official-dsflash-2026-12-20 --dry-run --json"
    "official-deskpilot-full" = "$run --agent deskpilot --agent-llm deepseek/deepseek-flash --save-to deskpilot-official-dsflash-2026-12-20 --dry-run --json"
    "official-baseline-smoke" = "$run --agent llm_agent --agent-llm deepseek/deepseek-flash --num-tasks 2 --save-to baseline-official-dsflash-smoke-2026-12-20 --dry-run"
    "official-deskpilot-smoke" = "$run --agent deskpilot --agent-llm deepseek/deepseek-flash --num-tasks 2 --save-to deskpilot-official-dsflash-smoke-2026-12-20 --dry-run"
    "budget-baseline-full"    = "$run --agent llm_agent --agent-llm deepseek/deepseek-flash $budget --save-to baseline-budget-dsflash-2026-12-20 --dry-run --json"
    "budget-deskpilot-full"   = "$run --agent deskpilot --agent-llm deepseek/deepseek-flash $budget --save-to deskpilot-budget-dsflash-2026-12-20 --dry-run --json"
    "budget-deskpilot-smoke"  = "$run --agent deskpilot --agent-llm deepseek/deepseek-flash $budget --num-tasks 2 --save-to deskpilot-budget-dsflash-smoke-2026-12-20 --dry-run"
    "plain-tau2-baseline-full" = "`$env:PYTHONUTF8 = '1'; uv run --no-sync tau2 run --benchmark text --language en --domain retail --agent llm_agent --agent-llm deepseek/deepseek-flash --save-to baseline-official-dsflash-2026-12-20 --dry-run"
}

$outDir = Join-Path $PSScriptRoot "results\dry-runs"
New-Item -ItemType Directory -Force $outDir | Out-Null
$tau2Commit = (git -C .tau2-bench rev-parse HEAD)

foreach ($name in $commands.Keys) {
    $cmd = $commands[$name]
    Write-Host "== $name"
    $started = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $output = Invoke-Expression "$cmd 2>&1" | ForEach-Object { "$_" } | Where-Object { $_ -notmatch '\| DEBUG' }
    $code = $LASTEXITCODE
    $header = @(
        "# Dry run: $name",
        "# Command (Windows PowerShell 5.1, from the bench folder):",
        "#   $cmd",
        "# Started (UTC): $started   Exit code: $code",
        "# tau2 2.0.0 at commit $tau2Commit. No API keys were set; a dry run makes no model calls.",
        ""
    )
    # UTF-8 without a byte-order mark (Out-File in PowerShell 5.1 would add one).
    [System.IO.File]::WriteAllLines((Join-Path $outDir "$name.txt"), [string[]]($header + $output), (New-Object System.Text.UTF8Encoding $false))
    if ($code -ne 0) { throw "$name failed with exit code $code" }
}
Write-Host "Recorded $($commands.Count) dry runs in $outDir"
