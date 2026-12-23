# Run from the repository root in a clean Python 3.12 environment.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
# PyInstaller bundles the brain and Tk. PyWin32 supplies Credential Manager and window labels.
python -m pip install ".[voice]" pyinstaller==6.16.0 pywin32==311
cargo build --locked --release --manifest-path clients/Cargo.toml -p freefall-windows
python -m PyInstaller --clean --noconfirm --onedir --windowed --name Freefall --specpath build --collect-submodules freefall --collect-all certifi clients/windows/desktop.py
Copy-Item clients/target/release/freefall-windows.exe dist/Freefall/
./clients/windows/whisper.ps1
Copy-Item tests/voice_cs/*.wav -Destination dist/Freefall/whisper/
./clients/windows/dexter.ps1
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" clients/windows/Freefall.iss
