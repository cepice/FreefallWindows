//! Read only role, geometry and enabled state, never names, text or values.
//! Traverse one level at a time: a bulk subtree cache can cross process
//! boundaries and visit descendants of password fields before filtering.
use crate::{
    capture::validate,
    process::NativeWindow,
    uia::{UiaElement, to_ax},
};
use freefall_client_core::privacy::{AxNode, TargetBinding};
use windows::Win32::{
    Foundation::HWND,
    System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance},
    UI::Accessibility::*,
};

pub fn tree(
    w: &NativeWindow,
    target: TargetBinding,
    region: [f64; 4],
    frame: [u32; 2],
) -> Result<Vec<AxNode>, String> {
    if w.owner != target || region != w.rect || region[2..] != [frame[0] as f64, frame[1] as f64] {
        return Err("Window mapping changed".into());
    }
    validate(w)?;
    let result = read(w).unwrap_or_default();
    validate(w)?;
    Ok(result)
}

fn read(w: &NativeWindow) -> windows::core::Result<Vec<AxNode>> {
    let automation: IUIAutomation =
        unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) }?;
    let root = unsafe { automation.ElementFromHandle(HWND(w.hwnd as _)) }?;
    let walker = unsafe { automation.RawViewWalker() }?;
    let mut budget = 256;
    let node = visit(&walker, &root, w, 0, &mut budget);
    Ok(node
        .iter()
        .map(|n| to_ax(n, &|pid| (pid == w.owner.pid).then_some(w.owner.start_time)))
        .collect())
}

fn visit(
    walker: &IUIAutomationTreeWalker,
    node: &IUIAutomationElement,
    w: &NativeWindow,
    depth: u8,
    budget: &mut usize,
) -> Option<UiaElement> {
    *budget = budget.checked_sub(1)?;
    let owned =
        || unsafe { node.CurrentProcessId().ok().map(|pid| pid as u32) == Some(w.owner.pid) };
    if !owned() || unsafe { node.CurrentIsPassword() }.ok()?.as_bool() {
        return None;
    }
    let rect = unsafe { node.CurrentBoundingRectangle() }.ok()?;
    let mut result = UiaElement {
        process_id: w.owner.pid,
        control_type: unsafe { node.CurrentControlType() }.ok()?.0,
        is_enabled: unsafe { node.CurrentIsEnabled() }.ok()?.as_bool(),
        rect: [
            i64::from(rect.left) - w.rect[0] as i64,
            i64::from(rect.top) - w.rect[1] as i64,
            i64::from(rect.right) - i64::from(rect.left),
            i64::from(rect.bottom) - i64::from(rect.top),
        ],
        ..Default::default()
    };
    if depth < 16 && *budget > 0 {
        let mut next = unsafe { walker.GetFirstChildElement(node) };
        while let Ok(child) = next {
            if let Some(item) = visit(walker, &child, w, depth + 1, budget) {
                result.children.push(item)
            }
            if *budget == 0 {
                break;
            }
            next = unsafe { walker.GetNextSiblingElement(&child) };
        }
    }
    (owned() && !unsafe { node.CurrentIsPassword() }.ok()?.as_bool()).then_some(result)
}
