mod desktop;
fn main() {
    if std::env::args().nth(1).as_deref() == Some("--desktop") {
        if let Err(e) = desktop::launch() {
            eprintln!("{e}");
            std::process::exit(1)
        }
        return;
    }
    std::process::exit(freefall_client_core::runner::main(
        freefall_windows::CLIENT_NAME,
        freefall_windows::real_backends,
    ));
}
