//! Native Windows process identity and top-level window discovery.
//!
//! Coordinates are physical screen pixels (DWM extended frame bounds).
//! This module does not capture pixels, read window titles, or inject input.
//! A process that cannot be positively identified is never included.
use freefall_client_core::privacy::{ProcessProbe, TargetBinding, WindowInfo};
use std::ffi::c_void;
use std::ptr::null_mut;

type Handle = *mut c_void;
type Hwnd = *mut c_void;
type Bool = i32;

const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
const SYNCHRONIZE: u32 = 0x0010_0000;
const WAIT_TIMEOUT: u32 = 0x102;
const DWMWA_EXTENDED_FRAME_BOUNDS: u32 = 9;
const DWMWA_CLOAKED: u32 = 14;

#[repr(C)]
#[derive(Default)]
struct FileTime { low: u32, high: u32 }

#[repr(C)]
#[derive(Default)]
struct Rect { left: i32, top: i32, right: i32, bottom: i32 }

#[link(name = "kernel32")]
unsafe extern "system" {
    fn OpenProcess(access: u32, inherit: Bool, pid: u32) -> Handle;
    fn CloseHandle(handle: Handle) -> Bool;
    fn GetProcessTimes(handle: Handle, creation: *mut FileTime, exit: *mut FileTime,
        kernel: *mut FileTime, user: *mut FileTime) -> Bool;
    fn WaitForSingleObject(handle: Handle, milliseconds: u32) -> u32;
}

#[link(name = "user32")]
unsafe extern "system" {
    fn EnumWindows(callback: unsafe extern "system" fn(Hwnd, isize) -> Bool, param: isize) -> Bool;
    fn IsWindowVisible(hwnd: Hwnd) -> Bool;
    fn IsIconic(hwnd: Hwnd) -> Bool;
    fn GetWindowThreadProcessId(hwnd: Hwnd, pid: *mut u32) -> u32;
}

#[link(name = "dwmapi")]
unsafe extern "system" {
    fn DwmGetWindowAttribute(hwnd: Hwnd, attribute: u32, value: *mut c_void, size: u32) -> i32;
}

/// Owns the process handle, including on early return.
struct ProcessHandle(Handle);

impl Drop for ProcessHandle {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0); }
    }
}

#[derive(Debug, Default)]
pub struct WindowsProcessProbe;

impl ProcessProbe for WindowsProcessProbe {
    fn start_time(&self, pid: u32) -> Option<u64> {
        if pid == 0 { return None; }
        // Query and synchronize only; never request memory or injection access.
        let raw = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, 0, pid) };
        if raw == null_mut() { return None; }
        let handle = ProcessHandle(raw);
        let mut creation = FileTime::default();
        let mut exit = FileTime::default();
        let mut kernel = FileTime::default();
        let mut user = FileTime::default();
        let ok = unsafe { GetProcessTimes(handle.0, &mut creation, &mut exit, &mut kernel, &mut user) };
        if ok == 0 { return None; }
        // A signaled process has exited. Errors and unknown states also fail closed.
        if unsafe { WaitForSingleObject(handle.0, 0) } != WAIT_TIMEOUT { return None; }
        let ticks = (u64::from(creation.high) << 32) | u64::from(creation.low);
        (ticks != 0).then_some(ticks)
    }
}

/// A snapshot of a visible, non-minimized, non-cloaked top-level window.
#[derive(Debug, Clone, Copy)]
pub struct NativeWindow {
    // An HWND is not a stable process identity; revalidate before future use.
    pub hwnd: isize,
    pub owner: TargetBinding,
    pub rect: [f64; 4],
}

fn pid_of(hwnd: Hwnd) -> Option<u32> {
    let mut pid = 0;
    let thread = unsafe { GetWindowThreadProcessId(hwnd, &mut pid) };
    (thread != 0 && pid != 0).then_some(pid)
}

fn inspect_window(hwnd: Hwnd) -> Option<NativeWindow> {
    if unsafe { IsWindowVisible(hwnd) } == 0 || unsafe { IsIconic(hwnd) } != 0 {
        return None;
    }
    let pid = pid_of(hwnd)?;
    let start_time = WindowsProcessProbe.start_time(pid)?;
    let mut cloaked: u32 = 0;
    let hr = unsafe { DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED,
        (&mut cloaked as *mut u32).cast(), std::mem::size_of::<u32>() as u32) };
    if hr < 0 || cloaked != 0 { return None; }

    let mut rect = Rect::default();
    let hr = unsafe { DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
        (&mut rect as *mut Rect).cast(), std::mem::size_of::<Rect>() as u32) };
    if hr < 0 || rect.right <= rect.left || rect.bottom <= rect.top { return None; }

    // Reject windows that disappeared or changed process during enumeration.
    if pid_of(hwnd) != Some(pid) || WindowsProcessProbe.start_time(pid) != Some(start_time) {
        return None;
    }
    Some(NativeWindow {
        hwnd: hwnd as isize,
        owner: TargetBinding { pid, start_time },
        rect: [f64::from(rect.left), f64::from(rect.top),
            f64::from(rect.right) - f64::from(rect.left),
            f64::from(rect.bottom) - f64::from(rect.top)],
    })
}

unsafe extern "system" fn collect(hwnd: Hwnd, param: isize) -> Bool {
    // EnumWindows calls synchronously; the Vec is alive and exclusively
    // borrowed for the duration of the call.
    let windows = unsafe { &mut *(param as *mut Vec<NativeWindow>) };
    if let Some(window) = inspect_window(hwnd) { windows.push(window); }
    1
}

/// Enumerate windows locally. No titles or accessibility values are read.
/// A failed enumeration never returns a partial snapshot.
pub fn native_windows() -> Result<Vec<NativeWindow>, String> {
    let mut windows = Vec::new();
    let ok = unsafe { EnumWindows(collect, (&mut windows as *mut Vec<NativeWindow>) as isize) };
    if ok == 0 { return Err(std::io::Error::last_os_error().to_string()); }
    Ok(windows)
}

/// Project native windows into the shared privacy model. A failed
/// enumeration yields no windows, so Private mode will refuse capture.
pub fn window_infos() -> Vec<WindowInfo> {
    native_windows().unwrap_or_default().into_iter()
        .map(|w| WindowInfo { owner: w.owner, rect: w.rect, on_screen: true })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn current_process_has_a_stable_creation_time() {
        let probe = WindowsProcessProbe;
        let pid = std::process::id();
        let first = probe.start_time(pid).expect("current process is queryable");
        assert_ne!(first, 0);
        assert_eq!(probe.start_time(pid), Some(first));
        assert_eq!(probe.start_time(0), None);
    }

    #[test]
    fn exited_process_is_not_accepted() {
        let mut child = std::process::Command::new("cmd.exe")
            .args(["/D", "/C", "exit", "0"]).spawn().unwrap();
        let pid = child.id();
        assert!(child.wait().unwrap().success());
        // Child retains a handle to the terminated process, preventing PID reuse.
        assert_eq!(WindowsProcessProbe.start_time(pid), None);
    }

    #[test]
    fn window_snapshot_has_valid_bounds_and_identity() {
        for window in native_windows().unwrap() {
            assert_ne!(window.owner.pid, 0);
            assert_ne!(window.owner.start_time, 0);
            assert!(window.rect[2] > 0.0 && window.rect[3] > 0.0);
        }
    }
}
