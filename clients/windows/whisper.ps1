# Supply the pinned CPU engine. Weights are a separate, optional user download.
$ErrorActionPreference = 'Stop'
$zip = 'build/whisper-bin-x64.zip'
Invoke-WebRequest -Uri 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip' -OutFile $zip
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne 'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b') {
    throw 'whisper.cpp archive checksum mismatch'
}
Expand-Archive -Path $zip -DestinationPath build/whisper -Force
$destination = New-Item -ItemType Directory -Force -Path dist/Freefall/whisper
Copy-Item build/whisper/Release/whisper-cli.exe, build/whisper/Release/whisper.dll, build/whisper/Release/ggml*.dll, clients/windows/Whisper-LICENSE.txt -Destination $destination
