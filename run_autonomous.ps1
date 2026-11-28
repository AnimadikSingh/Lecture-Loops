# Local instant autonomous runner for LectureLoop
if (-not $env:GEMINI_API_KEY) {
    Write-Host "ERROR: Set `$env:GEMINI_API_KEY first." -ForegroundColor Red
    exit 1
}
if (-not $env:TELEGRAM_BOT_TOKEN) {
    Write-Host "ERROR: Set `$env:TELEGRAM_BOT_TOKEN first." -ForegroundColor Red
    exit 1
}
Write-Host "Starting LectureLoop Instant Autonomous Agent..." -ForegroundColor Green
python -m lectureloop.cli autonomous --store data/students.json --materials materials
