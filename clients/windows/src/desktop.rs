use freefall_client_core::{runner, transport::WsTransport};
use freefall_windows::CLIENT_NAME;

#[cfg(windows)]
mod native {
    use freefall_client_core::{
        backend::*,
        plan::PlannedEvent,
        privacy::*,
        protocol::{AxElement, Mode},
    };
    use freefall_windows::{capture::Source, process::*};
    use windows::Win32::System::WinRT::{RO_INIT_MULTITHREADED, RoInitialize, RoUninitialize};

    struct Disabled;
    struct Structure(Option<NativeWindow>);
    impl Accessibility for Structure {
        fn tree(
            &mut self,
            target: TargetBinding,
            region: [f64; 4],
            frame: [u32; 2],
        ) -> Result<Vec<AxNode>, String> {
            freefall_windows::structure::tree(
                self.0.as_ref().ok_or("Missing window")?,
                target,
                region,
                frame,
            )
        }
        fn act(
            &mut self,
            _: TargetBinding,
            _: &AxElement,
            _: &AxAction,
        ) -> Result<&'static str, String> {
            Err("UI Automation actions disabled".into())
        }
    }
    impl Input for Disabled {
        fn name(&self) -> &'static str {
            "dry-run"
        }
        fn post(
            &mut self,
            _: &[PlannedEvent],
            _: Mode,
            _: Option<TargetBinding>,
        ) -> Result<&'static str, String> {
            Err("Input disabled".into())
        }
    }
    pub fn key(w: &NativeWindow) -> String {
        format!("{}:{}:{}", w.hwnd, w.owner.pid, w.owner.start_time)
    }

    pub fn capture(source: &str) -> Result<(Backends, Option<TargetBinding>), String> {
        let window = match source {
            "primary" => None,
            _ => Some(
                native_windows()?
                    .into_iter()
                    .find(|w| key(w) == source)
                    .ok_or("Window no longer available")?,
            ),
        };

        let backends = Backends {
            capture: Box::new(Source::open(window)?),
            probe: Box::new(WindowsProcessProbe),
            ax: Box::new(Structure(window)),
            input: Box::new(Disabled),
        };
        Ok((backends, window.map(|w| w.owner)))
    }

    pub fn snapshot(source: &str) -> Result<(), String> {
        use std::io::Write;
        let _apartment = initialize()?;
        let w = native_windows()?
            .into_iter()
            .find(|w| key(w) == source)
            .ok_or("Missing selected window")?;
        let mut capture = Source::open(Some(w))?;
        let frame = capture.grab(
            1,
            &CapturePlan {
                region: w.rect,
                keep: Some(vec![w.rect]),
                windows: Some(1),
            },
        )?;
        let mut out = std::io::stdout().lock();
        for n in w.rect {
            out.write_all(&(n as i32).to_le_bytes())
                .map_err(|e| e.to_string())?;
        }
        out.write_all(&frame.jpeg).map_err(|e| e.to_string())
    }

    pub fn initialize() -> Result<Apartment, String> {
        unsafe { RoInitialize(RO_INIT_MULTITHREADED) }.map_err(|e| e.to_string())?;
        Ok(Apartment)
    }
    pub struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            unsafe { RoUninitialize() }
        }
    }
}

pub fn launch() -> Result<(), String> {
    let args: Vec<_> = std::env::args().skip(2).collect();
    #[cfg(windows)]
    if args == ["list"] {
        for w in freefall_windows::process::native_windows()? {
            println!("{}", native::key(&w));
        }
        return Ok(());
    }
    #[cfg(windows)]
    if let [op, source] = args.as_slice() {
        if op == "snapshot" {
            return native::snapshot(source);
        }
    }
    let [source, url] = args.as_slice() else {
        return Err("Expected source and loopback URL".into());
    };
    let mut token = String::new();
    let mut prompt = String::new();
    std::io::stdin()
        .read_line(&mut token)
        .map_err(|e| e.to_string())?;
    std::io::stdin()
        .read_line(&mut prompt)
        .map_err(|e| e.to_string())?;
    if token.trim().len() != 64 || prompt.trim().is_empty() {
        return Err("Missing desktop session parameters".into());
    }
    let mut a = runner::parse_args(&[])?;
    a.text = Some(prompt.trim().to_owned());

    let t = WsTransport::authenticated(url, std::time::Duration::from_secs(5), Some(token.trim()))?;

    #[cfg(windows)]
    let _apartment = native::initialize()?;
    let (backends, binding) = if source == "fixture" {
        (freefall_client_core::fakes::backends(None).0, None)
    } else {
        #[cfg(not(windows))]
        return Err("Native capture requires Windows".into());
        #[cfg(windows)]
        native::capture(source)?
    };
    a.private = binding.map(|_| "Selected window".into());
    for line in runner::run_session(CLIENT_NAME, &a, backends, t, binding)? {
        println!("{line}")
    }
    Ok(())
}
