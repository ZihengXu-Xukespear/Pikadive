# Read base64 images from stdin and return Windows OCR word bounds as JSON.
# All image data stays in memory. One response is emitted per request.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
    $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
    $null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
    $null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    if (!$asTask) { throw 'No WinRT async adapter' }
    function Await-Result($operation, [Type] $resultType) {
        $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
        $task.Wait()
        return $task.Result
    }
    $engines = @()
    foreach ($tag in @('en-US', 'zh-Hans-CN')) {
        try {
            $language = [Windows.Globalization.Language]::new($tag)
            if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($language)) {
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
                if ($engine) { $engines += $engine }
            }
        } catch {}
    }
    if (!$engines.Count) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        if ($engine) { $engines += $engine }
    }
    if (!$engines.Count) { throw 'No installed OCR language' }
    [Console]::WriteLine('READY')
} catch {
    [Console]::WriteLine('UNAVAILABLE')
    exit 1
}

while ($null -ne ($line = [Console]::ReadLine())) {
    $stream = $null
    $random = $null
    $bitmap = $null
    try {
        $bytes = [Convert]::FromBase64String($line)
        $stream = [System.IO.MemoryStream]::new($bytes, $false)
        $random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
        $decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($random)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $results = @()
        foreach ($engine in $engines) {
            $ocr = Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $lines = @()
            foreach ($ocrLine in $ocr.Lines) {
                $words = @()
                foreach ($word in $ocrLine.Words) {
                    $r = $word.BoundingRect
                    $words += @{ t = $word.Text; x = [double]$r.X; y = [double]$r.Y; w = [double]$r.Width; h = [double]$r.Height }
                }
                $lines += ,@{ words = $words }
            }
            $results += ,@{ lines = $lines }
        }
        $json = ConvertTo-Json -InputObject @{ results = $results } -Depth 8 -Compress
        [Console]::WriteLine($json)
    } catch {
        [Console]::WriteLine('{"results":[]}')
    } finally {
        if ($bitmap) { $bitmap.Dispose() }
        if ($random) { $random.Dispose() }
        if ($stream) { $stream.Dispose() }
    }
}
