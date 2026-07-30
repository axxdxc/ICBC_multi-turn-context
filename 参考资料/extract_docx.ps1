Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead("e:\工行实习相关\进展\第二周\多轮上下文demo\参考资料\客户洞察子智能体大致内容.docx")
$entry = $zip.GetEntry("word/document.xml")
$stream = $entry.Open()
$reader = New-Object System.IO.StreamReader($stream)
$xml = $reader.ReadToEnd()
$reader.Close()
$zip.Dispose()

[xml]$doc = $xml
$ns = @{w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
$paragraphs = $doc.SelectNodes("//w:p", $ns)
foreach ($p in $paragraphs) {
    $texts = $p.SelectNodes(".//w:t", $ns)
    $line = ""
    foreach ($t in $texts) {
        $line += $t.InnerText
    }
    if ($line.Trim() -ne "") {
        Write-Output $line
    }
}
