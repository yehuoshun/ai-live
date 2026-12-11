param([Parameter(Mandatory)][string]$TextFile, [Parameter(Mandatory)][string]$MediaFile)
$ErrorActionPreference='Stop'
$voice=New-Object -ComObject SAPI.SpVoice
$voices=$voice.GetVoices('Language=804')
if ($voices.Count -lt 1) { throw 'No Simplified Chinese desktop SAPI voice installed.' }
$voice.Voice=$voices.Item(0)
$stream=New-Object -ComObject SAPI.SpFileStream
$stream.Open($MediaFile,3,$false)
try {
  $voice.AudioOutputStream=$stream
  [void]$voice.Speak([IO.File]::ReadAllText($TextFile),16)
} finally { $stream.Close() }
