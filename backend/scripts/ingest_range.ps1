param(
  [int]$StartYear = 2005,
  [int]$EndYear = 2025,
  [string]$ApiBase = "http://127.0.0.1:8010",
  [switch]$Mirror
)

$body = @{
  start_year = $StartYear
  end_year   = $EndYear
  append     = $true
  mirror     = [bool]$Mirror
} | ConvertTo-Json

Write-Host "Ingesting NOAA Storm Events $StartYear-$EndYear (this may take a while)..."
$response = Invoke-RestMethod -Method Post -Uri "$ApiBase/ingest" -ContentType "application/json" -Body $body
$response | ConvertTo-Json -Depth 6

Write-Host "Training baseline model..."
$train = Invoke-RestMethod -Method Post -Uri "$ApiBase/train" -ContentType "application/json" -Body "{}"
$train | ConvertTo-Json

Write-Host "Done. Ingested years: $($response.years_ingested -join ', ')"
