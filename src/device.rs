//! Small boundary to the official HIDAPI C ABI. All handles stay on their owning thread.
//! The shared library is retained until every borrowed device has been dropped.
use crate::Result;
use serde::Serialize;
use std::{
    ffi::{c_char, c_int, c_void, CStr, CString},
    path::PathBuf,
};

pub const NEUTRAL: [u8; 4] = [0, 1, 0x40, 0x40];

pub fn encode_rumble(mut freq: f64, amp: f64) -> [u8; 4] {
    if !freq.is_finite() || freq <= 0.0 || !amp.is_finite() || amp <= 0.0 {
        return NEUTRAL;
    }
    while freq < 41.0 {
        freq *= 2.0;
    }
    while freq > 1252.0 {
        freq /= 2.0;
    }
    let frequency = ((freq / 10.0).log2() * 32.0).round_ties_even() as i32;
    let hf = (frequency - 0x60) * 4;
    let lf = frequency - 0x40;
    let amp = amp.clamp(0.0, 1.0);
    let x = (amp * 1000.0).log2() * 32.0 - 96.0;
    let code = (if amp < 0.117 {
        x / (5.0 - amp * amp) - 1.0
    } else if amp < 0.23 {
        x - 92.0
    } else {
        x * 2.0 - 246.0
    })
    .round_ties_even()
    .clamp(1.0, 100.0) as i32;
    let ha = (code * 2).min(0x1fc);
    let la = (code / 2 + 0x40).min(0x72);
    [
        (hf & 0xff) as u8,
        (((hf >> 8) & 0xff) | (ha & 0xff)) as u8,
        ((lf & 0x7f) | (((la >> 8) & 1) << 7)) as u8,
        (la & 0xff) as u8,
    ]
}

// Stable prefix of hid_device_info from hidapi/hidapi.h. Wide strings are not read.
#[repr(C)]
struct DeviceInfo {
    path: *mut c_char,
    vendor_id: u16,
    product_id: u16,
    serial_number: *mut c_void,
    release_number: u16,
    manufacturer_string: *mut c_void,
    product_string: *mut c_void,
    usage_page: u16,
    usage: u16,
    interface_number: c_int,
    next: *mut DeviceInfo,
}

struct Library(*mut c_void);
impl Library {
    fn open(path: &str) -> Option<Self> {
        #[cfg(unix)]
        let handle = {
            let path = CString::new(path).ok()?;
            // SAFETY: a valid NUL-terminated path is passed; ownership is released by Drop.
            unsafe { libc::dlopen(path.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL) }
        };
        #[cfg(windows)]
        let handle = {
            let path: Vec<u16> = path.encode_utf16().chain(Some(0)).collect();
            unsafe { LoadLibraryW(path.as_ptr()) }
        };
        if handle.is_null() {
            None
        } else {
            Some(Self(handle))
        }
    }
    fn symbol(&self, name: &CStr) -> Result<*mut c_void> {
        #[cfg(unix)]
        let value = unsafe { libc::dlsym(self.0, name.as_ptr()) };
        #[cfg(windows)]
        let value = unsafe { GetProcAddress(self.0, name.as_ptr()) };
        if value.is_null() {
            Err(format!(
                "HIDAPIの関数が見つかりません: {}",
                name.to_string_lossy()
            ))
        } else {
            Ok(value)
        }
    }
}
impl Drop for Library {
    fn drop(&mut self) {
        #[cfg(unix)]
        unsafe {
            libc::dlclose(self.0);
        }
        #[cfg(windows)]
        unsafe {
            FreeLibrary(self.0);
        }
    }
}
#[cfg(windows)]
#[link(name = "kernel32")]
extern "system" {
    fn LoadLibraryW(path: *const u16) -> *mut c_void;
    fn GetProcAddress(module: *mut c_void, name: *const c_char) -> *mut c_void;
    fn FreeLibrary(module: *mut c_void) -> i32;
}

type Init = unsafe extern "C" fn() -> c_int;
type Enumerate = unsafe extern "C" fn(u16, u16) -> *mut DeviceInfo;
type Free = unsafe extern "C" fn(*mut DeviceInfo);
type Open = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type Write = unsafe extern "C" fn(*mut c_void, *const u8, usize) -> c_int;
type Close = unsafe extern "C" fn(*mut c_void);

pub struct HidApi {
    _library: Library,
    exit: Init,
    enumerate: Enumerate,
    free: Free,
    open: Open,
    write: Write,
    close: Close,
}

#[derive(Clone, Serialize)]
pub struct Discovered {
    pub name: String,
    pub product: String,
    #[serde(skip)]
    path: CString,
    #[serde(skip)]
    side: char,
}

impl HidApi {
    pub fn new() -> Result<Self> {
        let mut paths = Vec::new();
        if let Ok(path) = std::env::var("CONTROLLER_MUSIC_HIDAPI") {
            paths.push(PathBuf::from(path));
        }
        let names: &[&str] = if cfg!(target_os = "macos") {
            &[
                "libhidapi.dylib",
                "/opt/homebrew/lib/libhidapi.dylib",
                "/usr/local/lib/libhidapi.dylib",
            ]
        } else if cfg!(windows) {
            &["hidapi.dll"]
        } else {
            &[
                "libhidapi-hidraw.so.0",
                "libhidapi-libusb.so.0",
                "libhidapi.so",
            ]
        };
        if let Ok(exe) = std::env::current_exe() {
            if let Some(parent) = exe.parent() {
                paths.push(parent.join(names[0]));
            }
        }
        paths.extend(names.iter().map(PathBuf::from));
        let library = paths.iter().find_map(|p| Library::open(&p.to_string_lossy())).ok_or(
            "HIDAPI共有ライブラリが見つかりません。macOS: brew install hidapi / Windows: hidapi.dllを実行ファイルの隣に配置。編集・PC試聴は利用できます。"
        )?;
        // SAFETY: symbol names and concrete signatures match the official HIDAPI C ABI.
        macro_rules! function {
            ($name:literal,$ty:ty) => {{
                let name = CString::new($name).unwrap();
                unsafe { std::mem::transmute::<*mut c_void, $ty>(library.symbol(&name)?) }
            }};
        }
        let init = function!("hid_init", Init);
        let api = Self {
            exit: function!("hid_exit", Init),
            enumerate: function!("hid_enumerate", Enumerate),
            free: function!("hid_free_enumeration", Free),
            open: function!("hid_open_path", Open),
            write: function!("hid_write", Write),
            close: function!("hid_close", Close),
            _library: library,
        };
        if unsafe { init() } != 0 {
            return Err("HIDAPIを初期化できません".into());
        }
        Ok(api)
    }

    pub fn discover(&self) -> Vec<Discovered> {
        let head = unsafe { (self.enumerate)(0x057e, 0) };
        let mut ptr = head;
        let mut raw = Vec::new();
        // SAFETY: the enumeration list remains live until free(head) after copying paths.
        while !ptr.is_null() {
            let info = unsafe { &*ptr };
            let side = match info.product_id {
                0x2006 => 'L',
                0x2007 => 'R',
                0x2009 => 'P',
                _ => '?',
            };
            if side != '?' && !info.path.is_null() {
                raw.push((side, unsafe { CStr::from_ptr(info.path).to_owned() }));
            }
            ptr = info.next;
        }
        unsafe {
            (self.free)(head);
        }
        raw.sort_by(|a, b| a.1.cmp(&b.1));
        raw.dedup();
        let mut counts = std::collections::BTreeMap::new();
        raw.into_iter()
            .map(|(side, path)| {
                let count = counts.entry(side).or_insert(0);
                *count += 1;
                Discovered {
                    name: format!("{side}{count}"),
                    product: if side == 'P' {
                        "Pro Controller".into()
                    } else {
                        format!("Joy-Con ({side})")
                    },
                    path,
                    side,
                }
            })
            .collect()
    }

    pub fn open_device(&self, info: &Discovered) -> Result<Device<'_>> {
        let handle = unsafe { (self.open)(info.path.as_ptr()) };
        if handle.is_null() {
            return Err(format!(
                "{} を開けません。接続と他アプリの使用状況を確認してください",
                info.name
            ));
        }
        let mut device = Device {
            api: self,
            handle,
            side: info.side,
            packet: 0,
        };
        let mut enable = [0u8; 64];
        enable[0] = 1;
        enable[1] = device.next_packet();
        enable[2..6].copy_from_slice(&NEUTRAL);
        enable[6..10].copy_from_slice(&NEUTRAL);
        enable[10] = 0x48;
        enable[11] = 1;
        device.write(&enable)?;
        std::thread::sleep(std::time::Duration::from_millis(50));
        Ok(device)
    }
}
impl Drop for HidApi {
    fn drop(&mut self) {
        unsafe {
            (self.exit)();
        }
    }
}

pub struct Device<'a> {
    api: &'a HidApi,
    handle: *mut c_void,
    side: char,
    packet: u8,
}
impl Device<'_> {
    fn next_packet(&mut self) -> u8 {
        let p = self.packet;
        self.packet = (p + 1) & 15;
        p
    }
    fn write(&self, bytes: &[u8]) -> Result<()> {
        let count = unsafe { (self.api.write)(self.handle, bytes.as_ptr(), bytes.len()) };
        if count != bytes.len() as i32 {
            Err("コントローラーへの送信に失敗しました。Bluetooth接続を確認してください".into())
        } else {
            Ok(())
        }
    }
    pub fn rumble(&mut self, packet: &[u8; 4]) -> Result<()> {
        let mut bytes = [0u8; 10];
        bytes[0] = 0x10;
        bytes[1] = self.next_packet();
        bytes[2..6].copy_from_slice(if self.side == 'R' { &NEUTRAL } else { packet });
        bytes[6..10].copy_from_slice(if self.side == 'L' { &NEUTRAL } else { packet });
        self.write(&bytes)
    }
}
impl Drop for Device<'_> {
    fn drop(&mut self) {
        let _ = self.rumble(&NEUTRAL);
        unsafe {
            (self.api.close)(self.handle);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn silent_packet() {
        assert_eq!(encode_rumble(440.0, 0.0), NEUTRAL);
    }
    #[test]
    fn octave_folding() {
        assert_eq!(encode_rumble(20.0, 0.2), encode_rumble(80.0, 0.2));
    }
    #[test]
    fn matches_python_packets() {
        for (hz, amp, expected) in [
            (41.0, 0.18, [132, 255, 1, 90]),
            (80.0, 0.18, [0, 104, 32, 90]),
            (220.0, 0.3, [188, 178, 79, 108]),
            (440.0, 0.18, [60, 105, 111, 90]),
            (880.0, 0.35, [188, 201, 15, 114]),
            (1760.0, 0.3, [188, 179, 15, 108]),
            (55.0, 0.1, [188, 255, 15, 75]),
            (400.0, 0.22, [40, 123, 106, 94]),
        ] {
            assert_eq!(encode_rumble(hz, amp), expected);
        }
    }
}
