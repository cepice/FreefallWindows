# Bundle only the locked server and its interface library, never the upstream input adapter.
$ErrorActionPreference = 'Stop'
$revision = 'e601c576979f406df875362d590eb13ac3eb3ffe'
function Expand-Checked($Name, $Url, $Hash) {
    $file = "build/$Name.zip"
    Invoke-WebRequest -Uri $Url -OutFile $file
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $Hash) { throw "$Name checksum mismatch" }
    Expand-Archive -Path $file -DestinationPath "build/$Name" -Force
}
Expand-Checked 'uv' 'https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-pc-windows-msvc.zip' 'b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a'
Expand-Checked 'dexter' "https://codeload.github.com/Steelman-Labs/dexter/zip/$revision" '39b079fc33d89b218e3bfc7af741320594926f07973b322a25f99b2cd9e3e9e6'
$src = "build/dexter/dexter-$revision"
$dest = New-Item -ItemType Directory -Force -Path dist/Freefall/dexter
Copy-Item "$src/src/server", "$src/src/interfaces" -Destination $dest -Recurse -Force
Copy-Item "$src/LICENSE", build/uv/uv.exe, clients/windows/uv-LICENSE.txt, clients/windows/serve_dexter.py -Destination $dest
