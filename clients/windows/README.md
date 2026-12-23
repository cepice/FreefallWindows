# Freefall Windows preview

Experimental desktop client for x64 Windows 10 (2004 or newer) and Windows 11.
Requires a D3D11-capable interactive desktop. Real capture and the installer still need Windows validation.

## Try it

If a successful **Windows native client** Actions run offers a FreefallPreview-x64 artifact,
extract it and run FreefallPreview-x64.exe. This unsigned review build installs for the
current user. Launch **Freefall Preview** from Start. Remove it in Windows Settings → Apps.
Stored credentials survive uninstall. Remove Freefall/ entries in Windows Credential Manager
to forget saved keys.

From source, use PowerShell 7.4+, Python 3.12 with Tk, stable Rust MSVC and Visual Studio C++ Build Tools.
Run from the repo root in an activated clean virtual environment.

```powershell
python -m pip install ".[voice]" pywin32==311
cargo build --locked --manifest-path clients/Cargo.toml -p freefall-windows
python clients/windows/desktop.py --smoke
python clients/windows/desktop.py
```

With Inno Setup 6.3+ installed at the standard location, run
`./clients/windows/package.ps1` to build `dist/FreefallPreview-x64.exe`.
The CI-only verify script performs a real installation on a disposable runner.

## České povely pro jedno okno

1. Vyberte běžné okno se zkušebním dokumentem bez citlivých údajů.
2. Stáhněte model Whisper small (488 MB). Aplikace ověří SHA-256.
   Pro odebrání modelu smažte po ukončení aplikace soubor
   `%LOCALAPPDATA%\FreefallPreview\models\ggml-small.bin`.
   Při spuštění ze zdrojů zkopírujte složku `dist/Freefall/whisper`
   ze sestavení do `clients/target/debug/whisper`.
3. Podržte tlačítko Whisper.cpp, vyslovte jeden povel a uvolněte ho.
   Přepis probíhá lokálně, nejvýše z 30 sekund zvuku. Povel lze také napsat.
4. Zkontrolujte přepis včetně interpunkce. Zvolte **Provést jednou**
   a potvrďte cílové okno i přesnou akci. Bez potvrzení se nic neprovede.

| Povel | Výsledek |
| --- | --- |
| Napiš Ahoj světe | Vloží text do aktivního pole, maximálně 250 znaků |
| Vyber vše, Kopíruj, Vlož, Zpět | Každý povel zvlášť provede odpovídající zkratku |
| Stiskni Enter | Může odeslat obsah formuláře |
| Přesuň myš na 200 150 | Souřadnice v pixelech od levého horního rohu klientské oblasti |
| Klikni na střed, Klikni pravým na 40 35, Dvakrát klikni | Jednotlivé varianty kliknutí |
| Roluj dolů | Posune obsah uprostřed okna |

Při provádění zastaví další vstup pohyb myši nebo stisk klávesy včetně Esc.
Již odeslané události nelze odvolat. Nezadávejte hesla. Kontrola standardních
heslových polí Windows nepokrývá například vlastní prvky webových aplikací.
Ověření na interaktivních Windows 10 a 11 stále chybí. Na obou systémech
otestujte zamítnutí, překrytí cíle, změnu zaměření, dvojí Esc a převzetí
během delšího psaní. Ověřte také uvolnění kláves a tlačítek po přerušení.

The foreground input backend and takeover hooks adapt
[Voice-control-agent](https://github.com/aievolutionpl/Voice-control-agent/tree/d47f739726886bae0af94bb2b7d3a8c1eccf2a59)
under the shared MIT license. The installer bundles whisper.cpp b5907.
The AI preview stays simulated. Direct Dexter clicks use the confirmation path below.

## Scope and privacy

- Start with **Offline fixture** and **fake:demo**. The test uses synthetic pixels, no key and no external service.
- Select a vendor:model, then save an API key in Credential Manager or set the corresponding
  environment variable. OpenRouter, OpenAI, Gemini, Anthropic, Ollama and LM Studio use the
  shared Python adapters. Choose a vision-capable model available to your account or local server.
- Refresh the window list, select a single window or the entire primary monitor and review
  the disclosure. Titles stay in the local picker. The prompt and repeated screenshots can
  reach the selected model, including **visible passwords and other sensitive information**.
  The desktop brain uses a local decider and an authenticated, ephemeral loopback session.
  Use **Stop** or press and release **Esc twice within one second** to cancel a running
  preview or dictation. The launcher samples only Escape during a task, even when another
  app has focus. Very short taps, a blocked UI or a secure desktop can prevent detection.
  Previously transmitted data cannot be recalled.
- Private capture uses one Windows Graphics Capture item bound to HWND, PID and creation time.
  It stops on detected geometry or owner changes. Moving, resizing, minimizing or closing the
  window can end the run. There is no desktop fallback. Multiple windows and secondary
  monitor selection are pending.
- For dictation select OpenAI or Gemini, hold the dictation button and release to stop (30 s maximum). Confirm transcription before audio leaves the computer, then review the text. OpenAI uses gpt-4o-mini-transcribe, Gemini uses gemini-2.5-flash. Hardware validation is pending.
- Private mode reads control roles, bounds and enabled state through UI Automation. It skips password subtrees and omits text values. The disclosure covers both screen pixels and control layout.
- AI preview refuses physical actions. Only the local, confirmed single-command path uses SendInput.
- On actual Windows 10 and 11, test only with disposable fixture windows. Check overlapping
  foreign windows, PID reuse, transparency, DPI changes, monitor removal, Stop, double Esc with another app focused and app exit.
  Verify installed startup and uninstall on clean systems before distribution.

## OpenCode

The source installation retains the existing MCP CLI. In OpenCode's opencode.json, configure
a local stdio server with `"mcp":{"freefall":{"type":"local","command":["freefall","mcp"]}}`
using the absolute path to the venv's freefall.exe if needed. The desktop preview starts no
MCP listener or external control endpoint. MCP tools requiring a persistent controllable
session cannot drive this preview. See the repository README for HTTP bearer authentication.

## Dexter-1 ve Windows

Instalátor obsahuje [server Dexter](https://github.com/Steelman-Labs/dexter/tree/e601c576979f406df875362d590eb13ac3eb3ffe)
a správce balíčků uv. Na Windows x64 potřebujete podporovanou grafiku NVIDIA
s ovladačem pro CUDA 12.8. Při prvním použití potvrďte stažení několika GB
z internetu. Aplikace sama připraví Python 3.13, knihovny podle uv.lock
a [model Dexter-1](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B/tree/af3ca1d275c6dbde87c8848fa14e76214d22e91e).
Whisper se stahuje samostatně tlačítkem v aplikaci. Lokální české povely
bez Dexteru fungují i bez NVIDIA.

1. Vyberte zkušební okno, zaškrtněte **Dexter-1 pro ovládání myši** a napište
   nebo nadiktujte pokyn. Pro více kroků použijte slovo „potom“ nebo středník.
   Limit je pět kroků. Přesnost českých pokynů v modelu není ověřená.
2. Zvolte **Ovládat přes Dexter** a potvrďte sdílení obrazu s místním serverem.
   Každý krok používá nový snímek vybraného okna. Server navrhuje přesun,
   kliknutí, dvojklik, pravé kliknutí, přetažení nebo svislé rolování.
3. Zkontrolujte cíl, souřadnice i gesto. Odmítnutí ukončí postup.
   Změny snímku včetně animace mohou akci zrušit. Po kontrole se obsah
   ještě může změnit. Před dalším krokem sami ověřte předchozí výsledek.
   Klávesnici ovládají samostatné místní povely s vypnutým Dexterem.

Server běží na 127.0.0.1:8770 s dočasným klíčem do zavření aplikace.
Pro vlastní server nastavte jeho DEXTER_SERVER_KEY a stejný FREEFALL_DEXTER_KEY
v prostředí Freefallu. Tím vypnete automatické spuštění. Pro odebrání stažených
závislostí po ukončení aplikace smažte `%LOCALAPPDATA%\FreefallPreview\dx`.
Náhled AI může sdílet snímky také se zvoleným plánovačem a neprovádí vstup.

On an isolated Windows test desktop after packaging, run
`python clients/windows/fixture_check.py --isolated-desktop`. This opens a
disposable child, checks received input, interrupts typing with Escape and sends
two synthetic Escape presses to test the hook. It does not exercise a physical
keyboard or microphone. CI also installs Dexter dependencies and imports the
server. GPU inference and interactive Windows 10 and 11 still need validation.

## Diagnostika

V hlavním okně stiskněte **Diagnostika**. Freefall zjistí rodinu a sestavení
Windows a vypíše grafické ovladače registrované v systému. Seznam může zahrnout
i odpojené adaptéry. Každou další zkoušku lze odmítnout.

- Po potvrzení mikrofonu mluvte tři sekundy. Měří se úroveň signálu.
- Whisper přepíše dvě přiložené české nahrávky. Bez modelu nabídne jeho stažení.
- Dexter dostane umělý obrázek s červeným tlačítkem. Ověřuje se návrh kliknutí
  uvnitř cíle. Externí server neprokazuje funkčnost místního GPU.
- Při testu vstupu nechte krátce pracovat samostatné okno Freefallu.
  Přijme kliknutí a text, přeruší psaní simulovaným Esc a ověří dvojí Esc.
  Snímání okna ověří podle barevného pruhu v obraze. Snímek neuloží.
  Pokud okno ztratí zaměření, test se přeruší.

**Otevřít reporty** zobrazí místní soubory v `%LOCALAPPDATA%\\FreefallPreview\\Reports`.
Výsledky jsou také v hlavním okně. NEPROVEDENO znamená chybějící ověření.
Report se neodesílá. Před sdílením jej zkontrolujte. Testy nenahrazují
ověření skutečného hlasu, fyzických kláves a ovládání konkrétní aplikace.
