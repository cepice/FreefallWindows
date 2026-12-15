//! Windows desktop capture and offline CLI fixtures. Native sessions are
//! launched separately so the headless CLI cannot accidentally share pixels.

pub mod keys;
#[cfg(windows)]
pub mod process;
pub mod uia;

use freefall_client_core::backend::Backends;

pub const CLIENT_NAME: &str = "freefall-windows/0.1";

/// Ordinary CLI invocations have no desktop disclosure flow.
pub fn real_backends() -> Result<Backends, String> {
    Err("use the desktop launcher or run with --fake".into())
}

#[cfg(windows)]
pub mod capture;
#[cfg(windows)]
pub mod structure;
