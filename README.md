<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20Server%20|%2010%20|%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white" />
  <img src="https://img.shields.io/badge/Language-Python%203.9+-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/Packaging-PyInstaller-FFDD44?style=for-the-badge&logo=pyinstaller&logoColor=black" />
  <img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" />
</p>

<h1 align="center">Aashirwad Printer Defaulter</h1>

<p align="center">
  <strong>Enterprise-grade default printer enforcement for Windows Server & RDP environments.</strong><br/>
  One config. One click. Every session. Every time.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Made%20by-Akshay-blue?style=flat-square" />
  <img src="https://img.shields.io/badge/Multi--User-Supported-teal?style=flat-square" />
  <img src="https://img.shields.io/badge/Admin-Not%20Required-green?style=flat-square" />
  <img src="https://img.shields.io/badge/Registry-HKCU%20Only-orange?style=flat-square" />
</p>

---

## The Problem

On multi-user Windows Servers and RDP environments, default printers have a mind of their own. Group policies overwrite them. RDP redirection fights them. Logon scripts reset them. Users call IT. IT blames the network. The network blames the server. Nobody prints.

**Aashirwad Printer Defaulter** fixes this permanently — one tool per user desktop, one config file, and the correct printer stays default across every logon, every session, every time.

---

## Features

**Core Engine**

- Detects all installed printers — local, network, WSD, TCP/IP, and RDP-redirected
- Establishes a real connection before setting default (equivalent to right-click → Connect)
- 6-strategy cascade to set the default printer — if one method fails, the next fires automatically
- Reset-before-set cache flush — switches to a decoy printer first, forcing Windows to register the real change

**Detection & Validation**

- 3-source deep detection — cross-checks Registry, WMI, and win32 API to eliminate false positives
- Stale cache immunity — spawns a fresh process for WMI queries so cached API values can't lie
- Retry loop with per-source diagnosis — identifies exactly which source disagrees and retries only that path

**Session Persistence**

- Survives logoff/logon — installs a per-user logon trigger (HKCU Run key + Startup folder)
- Runs after GPO and RDP redirection — gets the final word on the default printer
- Clean removal — `--remove-startup` flag or double-click `remove_startup.bat`

**Server Safety**

- HKCU-only registry writes — never touches HKLM, never affects other users
- Never restarts Print Spooler — safe for shared servers with active print jobs
- Never writes to Group Policy keys — reads them for diagnostics, never modifies
- Full registry backup before any change — `registry_backup.json` created automatically
- Audit trail — every action logged with timestamps to `printer_defaulter_audit.log`

**Environment Intelligence**

- Auto-detects Server OS, RDP sessions, session IDs, and GPO restrictions
- Disables "Let Windows manage my default printer" (Win10+/Server 2016+)
- Disables RDP client printer redirection override
- Warns about blocking Group Policies with exact IT remediation steps

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.9+ |
| Windows API | `pywin32` (`win32print`, `win32api`) |
| Registry | `winreg` (stdlib) |
| System Calls | `ctypes` → `winspool.drv`, `user32.dll` |
| Shell Integration | `rundll32 printui.dll` / PowerShell WMI |
| Packaging | PyInstaller → standalone `.exe` |
| Config | `configparser` → `config.ini` |

---

## Quick Start

### Option A — Run the `.exe` (End Users)

```
1.  Edit config.ini → set your printer name
2.  Double-click AashirwadPrinterDefaulter.exe
3.  Done. It persists across logon sessions automatically.
```

### Option B — Run from Source (Developers)

```bash
pip install pywin32
# Edit config.ini with your target printer name
python printer_manager.py
```

---

## Installation

### Prerequisites

- Windows 10 / 11 / Server 2012 / 2016 / 2019 / 2022
- Python 3.9+ (only for building — not needed to run the `.exe`)

### Step-by-Step

```bash
# 1. Clone or download the project
git clone https://github.com/your-org/aashirwad-printer-defaulter.git
cd aashirwad-printer-defaulter

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure your target printer
#    Open config.ini and replace YOUR_PRINTER_NAME_HERE
#    with the exact printer name from Windows settings

# 4. Run
python printer_manager.py
```

> **Finding your printer's exact name:**
> Open **Devices and Printers** in Control Panel, or run the tool once with any value — it lists every installed printer with exact names, ports, and drivers.

---

## Configuration

The `config.ini` file must live alongside the `.exe` or script:

```ini
[Printer]
target_printer = HP LaserJet Pro MFP M428fdw
```

Network printer example:

```ini
[Printer]
target_printer = \\PRINTSERVER\Floor3-HP-Color
```

---

## Usage

### Set Default Printer (normal operation)

```bash
AashirwadPrinterDefaulter.exe
# or
python printer_manager.py
```

### Remove Startup Persistence

```bash
AashirwadPrinterDefaulter.exe --remove-startup
```

Or double-click `remove_startup.bat` for a no-CLI experience.

---

## Build & Deployment

### Build the `.exe`

```bash
# Double-click build.bat, or run manually:
pip install -r requirements.txt

pyinstaller ^
    --name AashirwadPrinterDefaulter ^
    --onedir ^
    --console ^
    --noconfirm ^
    --clean ^
    --hidden-import=win32print ^
    --hidden-import=win32api ^
    --hidden-import=pywintypes ^
    printer_manager.py

copy config.ini dist\AashirwadPrinterDefaulter\
copy remove_startup.bat dist\AashirwadPrinterDefaulter\
```

### Deploy to Users

```
1.  Copy the entire dist\AashirwadPrinterDefaulter\ folder to the user's desktop
2.  Edit config.ini with that user's designated printer
3.  Have the user double-click the .exe once
4.  The logon persistence installs automatically — no further action needed
```

### Single-File Mode (optional)

Replace `--onedir` with `--onefile` in the build command for a single `.exe`. Trade-off: slower cold startup (~3-5s), but easier to distribute.

---

## Folder Structure

```
AashirwadPrinterDefaulter/
├── AashirwadPrinterDefaulter.exe   Main executable
├── config.ini                      Target printer configuration
├── remove_startup.bat              One-click startup removal
├── registry_backup.json            Auto-generated before changes
└── printer_defaulter_audit.log     Timestamped audit trail
```

Source project:

```
printer_manager/
├── printer_manager.py              Main script (all logic)
├── config.ini                      Template configuration
├── requirements.txt                Python dependencies
├── build.bat                       One-click build script
├── remove_startup.bat              Startup removal helper
└── README.md                       This file
```

---

## How It Works

```
┌──────────────────────────────────────────────────────┐
│                  STARTUP                             │
│  Environment detection → Safety report → Config load │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│              STEP 1: CONNECT                         │
│  AddPrinterConnection → printui.dll → Handle query   │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│              STEP 2: VERIFY                          │
│  Open printer handle → Query status → Health check   │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│          PRE-CHECKS (HKCU only)                      │
│  Disable auto-manage → Disable RDP override → GPO   │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│          RESET-BEFORE-SET                            │
│  Set decoy printer → Wait → Flush cache              │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│          6-STRATEGY CASCADE                          │
│  printui /y → Registry → win32print → ctypes →      │
│  WMI/PowerShell → UserSelectedDefault                │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│          DEEP VALIDATION                             │
│  Registry ✓  ←→  WMI ✓  ←→  API ✓                   │
│  Retry on mismatch (up to 3 attempts)                │
└──────────────────────┬───────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────┐
│          PERSISTENCE                                 │
│  HKCU\Run key + Startup folder VBS launcher          │
└──────────────────────────────────────────────────────┘
```

---

## FAQ

**Q: Does this affect other users on the same server?**
No. Every registry write targets `HKCU` (the current user's hive). User A's default printer has zero effect on User B. Each user runs their own copy with their own `config.ini`.

**Q: Do I need admin rights?**
No. All operations use `HKCU` registry keys and user-level APIs. The tool is designed to run as a standard user. Admin rights are never required and never requested.

**Q: What if Group Policy keeps overriding my default?**
The tool detects GPO restrictions and logs the exact policy name and remediation path. Show the output to your IT admin — it tells them exactly which policy to change and where to find it.

**Q: Will the default printer survive logoff/logon?**
Yes. The tool installs a per-user logon trigger that re-applies the default after every logon — running after GPO and RDP redirection have finished, giving it the final say.

**Q: How do I stop it from running at logon?**
Run `AashirwadPrinterDefaulter.exe --remove-startup` or double-click `remove_startup.bat`. Both remove the Run key and the Startup folder script.

**Q: What if I don't know my printer's exact name?**
Run the tool once with any value in `config.ini`. It will list every installed printer with exact names, ports, drivers, and status — copy the correct name into your config.

**Q: Does it restart the Print Spooler service?**
Never. Restarting the Spooler on a multi-user server kills all active print jobs for all users. The tool explicitly avoids this. If the Spooler needs restarting, the tool advises you to contact IT.

**Q: What does the audit log contain?**
Every registry read/write, every strategy attempted, timestamps, usernames, old values, new values, and verification results. IT can trace exactly who changed what and when.

**Q: Can I deploy this via GPO or SCCM?**
Yes. Place the folder on a network share, customize `config.ini` per user, and create a GPO logon script that runs the `.exe`. Since it's self-contained and writes only to `HKCU`, it's safe for enterprise deployment.

---

## Contributing

Contributions are welcome. Please follow these guidelines:

1. Fork the repository and create a feature branch
2. Keep all registry writes in `HKCU` — never introduce `HKLM` writes
3. Never add Print Spooler restart logic
4. Test on both Windows 10/11 and Windows Server 2012+
5. Update the audit trail for any new write operation
6. Submit a pull request with a clear description

---
---

<p align="center">
  <strong>Aashirwad Printer Defaulter</strong> — Made by Akshay<br/>
  <em>Because printers should just work.</em>
</p>
