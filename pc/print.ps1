param([string]$Dir)
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Drawing
  $job = Get-Content -LiteralPath (Join-Path $Dir 'job.json') -Raw -Encoding UTF8 | ConvertFrom-Json
  $script:files = @(Get-ChildItem -LiteralPath $Dir -Filter *.png | Sort-Object Name | ForEach-Object { $_.FullName })
  $script:i = 0
  $doc = New-Object System.Drawing.Printing.PrintDocument
  $doc.DocumentName = 'Стелі'
  $doc.PrinterSettings.PrinterName = $job.printer
  if (-not $doc.PrinterSettings.IsValid) { throw 'printer' }
  $doc.PrinterSettings.Copies = [int16]$job.copies
  $doc.PrintController = New-Object System.Drawing.Printing.StandardPrintController
  foreach ($p in $doc.PrinterSettings.PaperSizes) { if ($p.Kind -eq [System.Drawing.Printing.PaperKind]::A4) { $doc.DefaultPageSettings.PaperSize = $p; break } }
  $doc.DefaultPageSettings.Landscape = $false
  $doc.DefaultPageSettings.Margins = New-Object System.Drawing.Printing.Margins 0, 0, 0, 0
  $doc.add_PrintPage({
    param($s, $e)
    $img = [System.Drawing.Image]::FromFile($script:files[$script:i])
    try {
      $b = $e.PageBounds
      $k = [Math]::Min($b.Width / $img.Width, $b.Height / $img.Height)
      $w = $img.Width * $k
      $x = ($b.Width - $w) / 2 - $e.PageSettings.HardMarginX
      $y = - $e.PageSettings.HardMarginY
      $e.Graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
      $e.Graphics.DrawImage($img, [single]$x, [single]$y, [single]$w, [single]($img.Height * $k))
    } finally { $img.Dispose() }
    $script:i++
    $e.HasMorePages = $script:i -lt $script:files.Count
  })
  $doc.Print()
  $doc.Dispose()
  exit 0
} catch {
  [Console]::Error.WriteLine($_)
  exit 2
}
