//! Single-source WGC session. Never substitute a monitor for a window.
use crate::process::{NativeWindow, native_windows};
use freefall_client_core::{
    backend::{Capture, Frame},
    privacy::{CapturePlan, WindowInfo},
    protocol::DisplayInfo,
};
use std::time::{Duration, Instant};
use windows::{
    Graphics::{
        Capture::*,
        DirectX::{Direct3D11::IDirect3DDevice, DirectXPixelFormat},
    },
    Win32::{
        Foundation::{HWND, POINT},
        Graphics::{
            Direct3D::D3D_DRIVER_TYPE_HARDWARE,
            Direct3D11::*,
            Dxgi::{Common::DXGI_FORMAT_B8G8R8A8_UNORM, IDXGIDevice},
            Gdi::*,
        },
        System::WinRT::{Direct3D11::*, Graphics::Capture::IGraphicsCaptureItemInterop},
    },
    core::{Interface, factory},
};

pub struct Source {
    window: Option<NativeWindow>,
    item: GraphicsCaptureItem,
    bounds: [f64; 4],
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
}

pub(crate) fn validate(w: &NativeWindow) -> Result<(), String> {
    if native_windows()?
        .iter()
        .any(|now| now.hwnd == w.hwnd && now.owner == w.owner && now.rect == w.rect)
    {
        Ok(())
    } else {
        Err("Window changed or disappeared. Select it again.".into())
    }
}

impl Source {
    pub fn open(window: Option<NativeWindow>) -> Result<Self, String> {
        let factory: IGraphicsCaptureItemInterop =
            factory::<GraphicsCaptureItem, _>().map_err(err)?;
        let (item, bounds): (GraphicsCaptureItem, _) = if let Some(w) = &window {
            validate(w)?;
            let item = unsafe { factory.CreateForWindow(HWND(w.hwnd as _)) }.map_err(err)?;
            validate(w)?;
            (item, w.rect)
        } else {
            let monitor = unsafe { MonitorFromPoint(POINT::default(), MONITOR_DEFAULTTOPRIMARY) };
            let item: GraphicsCaptureItem =
                unsafe { factory.CreateForMonitor(monitor) }.map_err(err)?;
            let size = item.Size().map_err(err)?;
            (item, [0., 0., size.Width as f64, size.Height as f64])
        };
        let size = item.Size().map_err(err)?;
        if size.Width <= 0
            || size.Height <= 0
            || size.Width as i64 * size.Height as i64 > 33_554_432
            || [size.Width as f64, size.Height as f64] != bounds[2..]
        {
            return Err("Unsupported capture dimensions".into());
        }
        let (mut device, mut context) = (None, None);
        unsafe {
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                Default::default(),
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )
        }
        .map_err(err)?;
        let device = device.ok_or("Missing D3D device")?;
        let context = context.ok_or("Missing D3D context")?;
        let dxgi: IDXGIDevice = device.cast().map_err(err)?;
        let runtime: IDirect3DDevice = unsafe { CreateDirect3D11DeviceFromDXGIDevice(&dxgi) }
            .map_err(err)?
            .cast()
            .map_err(err)?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &runtime,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            2,
            size,
        )
        .map_err(err)?;
        let session = pool.CreateCaptureSession(&item).map_err(err)?;
        if window.is_some() {
            session.SetIsCursorCaptureEnabled(false).map_err(err)?;
        }
        session.StartCapture().map_err(err)?;
        Ok(Self {
            window,
            item,
            bounds,
            device,
            context,
            pool,
            session,
        })
    }

    fn pixels(&self) -> Result<Vec<u8>, String> {
        let deadline = Instant::now() + Duration::from_secs(3);
        let frame = loop {
            if let Ok(frame) = self.pool.TryGetNextFrame() {
                break frame;
            }
            if Instant::now() >= deadline {
                return Err("No capture frame".into());
            }
            std::thread::sleep(Duration::from_millis(10));
        };
        let size = frame.ContentSize().map_err(err)?;
        if size != self.item.Size().map_err(err)?
            || [size.Width as f64, size.Height as f64] != self.bounds[2..]
        {
            return Err("Capture size changed".into());
        }
        let surface: IDirect3DDxgiInterfaceAccess =
            frame.Surface().map_err(err)?.cast().map_err(err)?;
        let src: ID3D11Texture2D = unsafe { surface.GetInterface() }.map_err(err)?;
        let mut desc = D3D11_TEXTURE2D_DESC::default();
        unsafe { src.GetDesc(&mut desc) };
        if desc.Width != size.Width as u32
            || desc.Height != size.Height as u32
            || desc.Format != DXGI_FORMAT_B8G8R8A8_UNORM
        {
            return Err("Unexpected texture layout".into());
        }
        desc.Usage = D3D11_USAGE_STAGING;
        desc.BindFlags = 0;
        desc.MiscFlags = 0;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
        let mut dst = None;
        unsafe { self.device.CreateTexture2D(&desc, None, Some(&mut dst)) }.map_err(err)?;
        let dst = dst.ok_or("Missing staging texture")?;
        let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
        let stride = desc.Width as usize * 4;
        let mut pixels = vec![0; stride * desc.Height as usize];
        unsafe {
            self.context.CopyResource(&dst, &src);
            self.context
                .Map(&dst, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
                .map_err(err)?;
            // Map guarantees Height pitched rows until Unmap. Skip padding.
            if mapped.pData.is_null() || (mapped.RowPitch as usize) < stride {
                self.context.Unmap(&dst, 0);
                return Err("Invalid mapped surface".into());
            }
            for (i, row) in pixels.chunks_exact_mut(stride).enumerate() {
                let p = mapped.pData.cast::<u8>().add(i * mapped.RowPitch as usize);
                row.copy_from_slice(std::slice::from_raw_parts(p, stride));
            }
            self.context.Unmap(&dst, 0);
        }
        frame.Close().map_err(err)?;
        Ok(pixels)
    }
}
fn err(e: windows::core::Error) -> String {
    e.to_string()
}
impl Drop for Source {
    fn drop(&mut self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

impl Capture for Source {
    fn displays(&self) -> Vec<DisplayInfo> {
        let [x, y, width_pt, height_pt] = self.bounds;
        vec![DisplayInfo {
            id: 1,
            width_pt,
            height_pt,
            scale: 1.,
            origin: [x, y],
        }]
    }
    fn display_bounds(&self, id: u32) -> Option<[f64; 4]> {
        (id == 1).then_some(self.bounds)
    }
    fn windows(&self) -> Vec<WindowInfo> {
        self.window
            .iter()
            .map(|w| WindowInfo {
                owner: w.owner,
                rect: w.rect,
                on_screen: true,
            })
            .collect()
    }
    fn grab(&mut self, id: u32, plan: &CapturePlan) -> Result<Frame, String> {
        if self.display_bounds(id) != Some(plan.region)
            || plan.keep.as_deref() != self.window.as_ref().map(|w| std::slice::from_ref(&w.rect))
        {
            return Err("Capture scope mismatch".into());
        }
        if let Some(w) = &self.window {
            validate(w)?
        }
        let mut pixels = self.pixels()?;
        if let Some(w) = &self.window {
            validate(w)?;
            for px in pixels.chunks_exact_mut(4) {
                if px[3] == 0 {
                    px.fill(0)
                }
            }
        }
        let width = self.bounds[2] as u32;
        let height = self.bounds[3] as u32;
        let mut jpeg = Vec::new();
        jpeg_encoder::Encoder::new(&mut jpeg, 80)
            .encode(
                &pixels,
                width.try_into().map_err(|_| "Too wide")?,
                height.try_into().map_err(|_| "Too tall")?,
                jpeg_encoder::ColorType::Bgra,
            )
            .map_err(|e| e.to_string())?;
        Ok(Frame {
            jpeg,
            width,
            height,
            owner: self.window.as_ref().map(|w| w.owner),
        })
    }
}
