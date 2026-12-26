# Render the original vector artwork using Windows' built-in WPF renderer.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore,WindowsBase
$root = Split-Path -Parent $PSScriptRoot
[xml]$source = Get-Content -LiteralPath "$root/assets/pikadive.svg" -Raw -Encoding UTF8
$converter = [System.Windows.Media.BrushConverter]::new()
function Get-Paint([string]$value) {
    if ($value -ne 'none') { $converter.ConvertFromString($value) }
}
function Export-Pikadive([int]$width, [int]$height, [bool]$icon) {
    $visual = [System.Windows.Media.DrawingVisual]::new()
    $dc = $visual.RenderOpen()
    if ($icon) {
        $k = $width / 265.0
        $dc.PushTransform([System.Windows.Media.ScaleTransform]::new($k,$k))
        $dc.DrawRoundedRectangle((Get-Paint '#FFCF20'),$null,[System.Windows.Rect]::new(0,0,265,265),62,62)
        $dc.PushTransform([System.Windows.Media.TranslateTransform]::new(5,46))
    } else {
        $dc.PushTransform([System.Windows.Media.ScaleTransform]::new($width / 360.0,$height / 168.0))
    }
    foreach ($group in $source.svg.g) {
        if ($icon -and $group.id -ne 'face') { continue }
        foreach ($shape in $group.ChildNodes) {
            $stroke = if ($shape.HasAttribute('stroke')) { $shape.stroke } else { $group.stroke }
            $sw = if ($shape.HasAttribute('stroke-width')) { $shape.'stroke-width' } else { $group.'stroke-width' }
            $pen = $null
            if ($stroke -ne 'none') {
                $pen = [System.Windows.Media.Pen]::new((Get-Paint $stroke),[double]$sw)
                $pen.LineJoin = 'Round'
                $pen.StartLineCap = 'Round'
                $pen.EndLineCap = 'Round'
            }
            $brush = Get-Paint $shape.fill
            if ($shape.LocalName -eq 'path') {
                $dc.DrawGeometry($brush,$pen,[System.Windows.Media.Geometry]::Parse('F1 '+$shape.d))
            } else {
                $dc.DrawEllipse($brush,$pen,[System.Windows.Point]::new($shape.cx,$shape.cy),$shape.rx,$shape.ry)
            }
        }
    }
    $dc.Close()
    $canvas = [System.Windows.Media.Imaging.RenderTargetBitmap]::new($width,$height,96,96,[System.Windows.Media.PixelFormats]::Pbgra32)
    $canvas.Render($visual)
    $png = [System.Windows.Media.Imaging.PngBitmapEncoder]::new()
    $png.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($canvas))
    $memory = [System.IO.MemoryStream]::new()
    $png.Save($memory)
    return ,$memory.ToArray()
}
[System.IO.File]::WriteAllBytes("$root/src/skydive_agent/api/volt.png",(Export-Pikadive 720 336 $false))
$sizes = @(16,24,32,48,64,128,256)
$frames = foreach ($s in $sizes) { ,(Export-Pikadive $s $s $true) }
[System.IO.File]::WriteAllBytes("$root/assets/pikadive.png",$frames[-1])
$out = [System.IO.BinaryWriter]::new([System.IO.File]::Create("$root/assets/Pikadive.ico"))
try {
    $out.Write([uint16]0)
    $out.Write([uint16]1)
    $out.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    foreach ($i in 0..($sizes.Count-1)) {
        $size = [byte]($sizes[$i] % 256)
        $out.Write([byte[]]@($size,$size,0,0))
        $out.Write([uint16]1)
        $out.Write([uint16]32)
        $out.Write([int]$frames[$i].Length)
        $out.Write([int]$offset)
        $offset += $frames[$i].Length
    }
    foreach ($frame in $frames) { $out.Write([byte[]]$frame) }
} finally { $out.Dispose() }
