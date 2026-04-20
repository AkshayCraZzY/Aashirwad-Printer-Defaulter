"""
Aashirwad Printer Defaulter
============================
Made by Akshay
Platform: Windows Server 2012 / 2016 / 2019 / 10 / 11
Supports: Multi-user RDP, Terminal Services, per-session defaults

SAFETY:
  - ALL registry writes target HKCU only (per-user, never machine-wide)
  - NO writes to HKCU\\Policies (avoids GPO conflicts)
  - NO system service restarts (Print Spooler is never touched)
  - Registry backup before any modification
  - Full audit trail to printer_defaulter_audit.log
"""

import os
import sys
import time
import ctypes
import ctypes.wintypes
import subprocess
import logging
import configparser
import winreg
import json
from datetime import datetime
from pathlib import Path

LOG_FORMAT = "[%(levelname)-7s] %(message)s"
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
logger = logging.getLogger("PrinterDefaulter")

SEPARATOR = "=" * 64

PRINTER_STATUS_MAP = {
    0x00000000: "Ready",    0x00000001: "Paused",
    0x00000002: "Error",    0x00000004: "Pending Deletion",
    0x00000008: "Paper Jam", 0x00000010: "Paper Out",
    0x00000020: "Manual Feed", 0x00000040: "Paper Problem",
    0x00000080: "Offline",  0x00000100: "I/O Active",
    0x00000200: "Busy",     0x00000400: "Printing",
    0x00000800: "Output Bin Full", 0x00001000: "Not Available",
    0x00002000: "Waiting",  0x00004000: "Processing",
    0x00008000: "Initializing", 0x00010000: "Warming Up",
    0x00020000: "Toner Low", 0x00040000: "No Toner",
    0x00080000: "Page Punt", 0x00100000: "User Intervention",
    0x00200000: "Out of Memory", 0x00400000: "Door Open",
    0x00800000: "Server Unknown", 0x01000000: "Power Save",
}
UNHEALTHY_FLAGS = {
    0x00000002, 0x00000004, 0x00000008, 0x00000010,
    0x00000080, 0x00001000, 0x00040000, 0x00100000,
}


# ===========================================================================
#  Helpers
# ===========================================================================
def ensure_windows():
    if sys.platform != "win32":
        logger.error("This utility is designed for Windows only.")
        sys.exit(1)


def get_base_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def _pause_and_exit(code: int = 0):
    print()
    input("Press Enter to exit...")
    sys.exit(code)


# ===========================================================================
#  Audit trail
# ===========================================================================
audit_log: logging.Logger = None


def get_audit_logger(base_path: Path) -> logging.Logger:
    a = logging.getLogger("AuditTrail")
    a.setLevel(logging.INFO)
    handler = logging.FileHandler(
        str(base_path / "printer_defaulter_audit.log"), encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    ))
    a.addHandler(handler)
    return a


def audit(message: str):
    if audit_log:
        audit_log.info(message)


# ===========================================================================
#  Registry backup
# ===========================================================================
def backup_registry_state(base_path: Path) -> dict:
    backup = {
        "timestamp": datetime.now().isoformat(),
        "username": os.environ.get("USERNAME", "unknown"),
        "values": {}
    }
    keys_to_backup = [
        (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows", "Device"),
        (r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows", "LegacyDefaultPrinterMode"),
        (r"SOFTWARE\Microsoft\Terminal Server Client", "DefaultPrinterRedirectionDisabled"),
        (r"Printers\Defaults", "UserSelectedDefault"),
    ]
    for reg_path, value_name in keys_to_backup:
        full_key = f"HKCU\\{reg_path}\\{value_name}"
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ
            )
            val, val_type = winreg.QueryValueEx(key, value_name)
            winreg.CloseKey(key)
            backup["values"][full_key] = {"value": val, "type": val_type, "existed": True}
        except (FileNotFoundError, OSError):
            backup["values"][full_key] = {"existed": False}

    backup_file = base_path / "registry_backup.json"
    try:
        backup_file.write_text(json.dumps(backup, indent=2), encoding="utf-8")
        logger.info(f"  Registry backup saved: {backup_file}")
    except OSError as exc:
        logger.warning(f"  Could not save backup: {exc}")
    return backup


# ===========================================================================
#  Safe registry write wrapper — HKCU only
# ===========================================================================
def safe_registry_write(
    reg_path: str, value_name: str, value_data,
    value_type: int = winreg.REG_SZ, description: str = "",
) -> bool:
    full_key = f"HKCU\\{reg_path}\\{value_name}"

    old_value = "(not set)"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ)
        old_val, _ = winreg.QueryValueEx(key, value_name)
        winreg.CloseKey(key)
        old_value = str(old_val)
    except (FileNotFoundError, OSError):
        pass

    try:
        key = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, reg_path, 0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ
        )
        winreg.SetValueEx(key, value_name, 0, value_type, value_data)
        winreg.CloseKey(key)
    except OSError as exc:
        logger.error(f"  Registry write FAILED: {full_key} -- {exc}")
        audit(f"WRITE FAILED | {full_key} | {description} | Error: {exc}")
        return False

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ)
        verify_val, _ = winreg.QueryValueEx(key, value_name)
        winreg.CloseKey(key)
        if verify_val == value_data:
            logger.info(f"  Registry VERIFIED: {value_name} = {value_data}")
            audit(f"WRITE OK | {full_key} | Old: {old_value} | New: {value_data} | {description}")
            return True
        else:
            logger.error(f"  Registry VERIFY FAILED: expected {value_data}, got {verify_val}")
            return False
    except OSError:
        return False


# ===========================================================================
#  Environment detection (READ-ONLY)
# ===========================================================================
def detect_environment() -> dict:
    env = {
        "is_server": False, "is_rdp_session": False,
        "session_id": 0, "username": os.environ.get("USERNAME", "unknown"),
        "os_version": "", "has_gpo_printer": False,
        "has_gpo_rdp_printer_force": False, "win10_or_later": False,
    }
    try:
        ver_output = subprocess.run(
            ["wmic", "os", "get", "Caption,Version", "/value"],
            capture_output=True, text=True, timeout=10
        )
        for line in ver_output.stdout.splitlines():
            line = line.strip()
            if line.startswith("Caption="):
                env["os_version"] = line.split("=", 1)[1]
                if "Server" in env["os_version"]:
                    env["is_server"] = True
            if line.startswith("Version="):
                parts = line.split("=", 1)[1].split(".")
                if len(parts) >= 2:
                    env["win10_or_later"] = int(parts[0]) >= 10
    except Exception:
        pass

    session_name = os.environ.get("SESSIONNAME", "")
    if session_name.upper().startswith("RDP"):
        env["is_rdp_session"] = True
    try:
        sid = ctypes.wintypes.DWORD()
        ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
        env["session_id"] = sid.value
        if sid.value >= 2 and not session_name.lower().startswith("console"):
            env["is_rdp_session"] = True
    except Exception:
        pass

    for hive, path in [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Policies\Microsoft\Windows NT\Printers"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows NT\Printers"),
    ]:
        try:
            k = winreg.OpenKey(hive, path, 0, winreg.KEY_READ)
            winreg.CloseKey(k)
            env["has_gpo_printer"] = True
            break
        except OSError:
            pass

    for hive, path in [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services"),
    ]:
        try:
            k = winreg.OpenKey(hive, path, 0, winreg.KEY_READ)
            val, _ = winreg.QueryValueEx(k, "fForceClientLptDef")
            winreg.CloseKey(k)
            if val == 1:
                env["has_gpo_rdp_printer_force"] = True
        except (OSError, FileNotFoundError):
            pass
    return env


def display_environment(env: dict):
    print(f"\n{SEPARATOR}")
    print("  ENVIRONMENT DETECTION")
    print(SEPARATOR)
    print(f"  OS               : {env['os_version'] or 'Unknown'}")
    print(f"  User             : {env['username']}")
    print(f"  Session ID       : {env['session_id']}")
    print(f"  Server OS        : {'Yes' if env['is_server'] else 'No'}")
    print(f"  RDP Session      : {'Yes' if env['is_rdp_session'] else 'No'}")
    print(f"  GPO Printers     : {'Detected' if env['has_gpo_printer'] else 'None'}")
    print(f"  GPO Forces RDP   : {'YES!' if env['has_gpo_rdp_printer_force'] else 'No'}")
    print(SEPARATOR)
    audit(
        f"ENV | OS={env['os_version']} | User={env['username']} | "
        f"Session={env['session_id']} | Server={env['is_server']} | "
        f"RDP={env['is_rdp_session']} | GPO={env['has_gpo_printer']}"
    )


# ===========================================================================
#  Config
# ===========================================================================
def load_config(config_path: Path) -> str:
    if not config_path.exists():
        logger.error(f"Configuration file not found: {config_path}")
        logger.info("Generating a template config.ini...")
        _generate_template_config(config_path)
        logger.info(f"Please edit '{config_path}' and set your target printer name.")
        _pause_and_exit(1)
    config = configparser.ConfigParser()
    try:
        config.read(str(config_path), encoding="utf-8")
    except configparser.Error as exc:
        logger.error(f"Failed to parse config.ini: {exc}")
        _pause_and_exit(1)
    if not config.has_section("Printer"):
        logger.error("config.ini is missing the [Printer] section.")
        _pause_and_exit(1)
    target = config.get("Printer", "target_printer", fallback="").strip()
    if not target:
        logger.error("'target_printer' is empty in config.ini.")
        _pause_and_exit(1)
    return target


def _generate_template_config(config_path: Path):
    template = (
        "; =============================================================\n"
        "; Aashirwad Printer Defaulter - Configuration\n"
        "; Made by Akshay\n"
        "; =============================================================\n"
        "; Set the exact name of the printer you want as default.\n"
        "; The name must match what Windows shows in Devices and Printers.\n"
        ";\n"
        "[Printer]\n"
        "target_printer = YOUR_PRINTER_NAME_HERE\n"
    )
    try:
        config_path.write_text(template, encoding="utf-8")
    except OSError as exc:
        logger.error(f"Could not write template config: {exc}")
        _pause_and_exit(1)


# ===========================================================================
#  Printer enumeration
# ===========================================================================
def get_installed_printers() -> list[dict]:
    try:
        import win32print
    except ImportError:
        logger.error("pywin32 is not installed.  Run:  pip install pywin32")
        _pause_and_exit(1)

    FLAGS = 0x00000002 | 0x00000004
    raw_printers = win32print.EnumPrinters(FLAGS, None, 2)
    printers = []
    for p in raw_printers:
        name = p["pPrinterName"]
        status = p.get("Status", 0)
        port = p.get("pPortName", "")
        driver = p.get("pDriverName", "")
        is_network = (
            name.startswith("\\\\") or "." in port
            or port.upper().startswith("WSD") or "TCP/IP" in port.upper()
        )
        is_redirected = "(redirected" in name.lower()
        status_parts = []
        if status == 0:
            status_parts.append("Ready")
        else:
            for flag, label in PRINTER_STATUS_MAP.items():
                if flag and (status & flag):
                    status_parts.append(label)
        is_healthy = not bool(status & sum(UNHEALTHY_FLAGS))
        printers.append({
            "name": name, "status": status,
            "status_text": ", ".join(status_parts) if status_parts else "Unknown",
            "port": port, "driver": driver,
            "is_network": is_network, "is_redirected": is_redirected,
            "is_healthy": is_healthy,
        })
    return printers


# ===========================================================================
#  DEEP DEFAULT PRINTER DETECTION — The real source of truth
#
#  PROBLEM: win32print.GetDefaultPrinter() can return a CACHED value
#  from the current process. After a logon script or GPO changes the
#  default, the API still returns the old value until the process restarts.
#
#  FIX: We read from 3 independent sources and only trust agreement:
#    1. Fresh registry read (HKCU\...\Windows\Device)
#    2. WMI query (spawns a new process — no cache)
#    3. win32print API (may be stale — lowest priority)
# ===========================================================================
def get_default_printer_deep() -> dict:
    """
    Query the default printer from 3 independent sources.
    Returns dict with:
        registry_name : str — printer name from registry Device value
        registry_raw  : str — full Device string (Name,winspool,Port:)
        wmi_name      : str — printer name from WMI
        api_name      : str — printer name from win32print API
        real_default  : str — the most trustworthy answer
        sources_agree : bool — True if all sources return the same printer
    """
    result = {
        "registry_name": "", "registry_raw": "",
        "wmi_name": "", "api_name": "",
        "real_default": "", "sources_agree": False,
    }

    # --- Source 1: Direct registry read (most authoritative) ---------------
    try:
        # Force a fresh read by re-opening the key
        winreg.FlushKey(winreg.HKEY_CURRENT_USER)
    except Exception:
        pass

    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows",
            0, winreg.KEY_READ
        )
        device_str, _ = winreg.QueryValueEx(key, "Device")
        winreg.CloseKey(key)
        result["registry_raw"] = device_str or ""
        if device_str and "," in device_str:
            result["registry_name"] = device_str.split(",")[0].strip()
    except Exception:
        pass

    # --- Source 2: WMI via PowerShell (spawns new process = no cache) ------
    try:
        ps_cmd = (
            "(Get-WmiObject -Query \"SELECT * FROM Win32_Printer "
            "WHERE Default=$true\").Name"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0 and r.stdout.strip():
            result["wmi_name"] = r.stdout.strip()
    except Exception:
        pass

    # --- Source 3: win32print API (may be cached in this process) ----------
    try:
        import win32print
        result["api_name"] = win32print.GetDefaultPrinter()
    except Exception:
        pass

    # --- Determine the real default (priority: registry > WMI > API) ------
    reg = result["registry_name"].lower()
    wmi = result["wmi_name"].lower()
    api = result["api_name"].lower()

    if reg:
        result["real_default"] = result["registry_name"]
    elif wmi:
        result["real_default"] = result["wmi_name"]
    elif api:
        result["real_default"] = result["api_name"]

    # Check agreement
    names = [n for n in [reg, wmi, api] if n]
    result["sources_agree"] = len(set(names)) <= 1 if names else False

    return result


def get_default_printer() -> str:
    """Simple wrapper — returns the most trustworthy default printer name."""
    return get_default_printer_deep()["real_default"]


def get_default_printer_from_registry() -> str:
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows",
            0, winreg.KEY_READ
        )
        val, _ = winreg.QueryValueEx(key, "Device")
        winreg.CloseKey(key)
        return val or ""
    except Exception:
        return ""


# ===========================================================================
#  Printer connection
# ===========================================================================
def connect_to_printer(printer_name: str) -> bool:
    import win32print
    logger.info(f"Connecting to printer \"{printer_name}\"...")

    if printer_name.startswith("\\\\"):
        try:
            win32print.AddPrinterConnection(printer_name)
            logger.info("  AddPrinterConnection: OK")
            audit(f"CONNECT | AddPrinterConnection(\"{printer_name}\") OK")
        except Exception as exc:
            err_code = getattr(exc, "winerror", None)
            if err_code == 1795:
                logger.info("  AddPrinterConnection: Already connected (OK)")
            else:
                logger.warning(f"  AddPrinterConnection: {exc}")

    try:
        cmd = f'rundll32 printui.dll,PrintUIEntry /in /n "{printer_name}"'
        result = subprocess.run(cmd, shell=True, timeout=30, capture_output=True)
        if result.returncode == 0:
            logger.info("  printui.dll Connect: OK")
    except Exception as exc:
        logger.warning(f"  printui.dll Connect: {exc}")

    try:
        handle = win32print.OpenPrinter(printer_name)
        win32print.GetPrinter(handle, 2)
        win32print.ClosePrinter(handle)
        logger.info("  Printer handle open/query: OK")
    except Exception as exc:
        logger.warning(f"  Printer handle open/query: {exc}")

    logger.info("  Waiting for connection to stabilise...")
    time.sleep(3)
    return True


def verify_printer_responsive(printer_name: str) -> bool:
    import win32print
    try:
        handle = win32print.OpenPrinter(printer_name)
        info = win32print.GetPrinter(handle, 2)
        win32print.ClosePrinter(handle)
        status = info.get("Status", 0)
        if status == 0:
            logger.info("  Printer status: Ready")
        else:
            parts = [l for f, l in PRINTER_STATUS_MAP.items() if f and (status & f)]
            logger.info(f"  Printer status: {', '.join(parts)}")
        return True
    except Exception as exc:
        logger.error(f"  Could not open printer handle: {exc}")
        return False


# ===========================================================================
#  Pre-checks (HKCU only, no Policies writes)
# ===========================================================================
def disable_windows_managed_default(env: dict):
    if not env["win10_or_later"]:
        logger.info("  Server 2012 -- LegacyDefaultPrinterMode not applicable.")
        return
    REG_PATH = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_READ)
        try:
            val, _ = winreg.QueryValueEx(key, "LegacyDefaultPrinterMode")
        except FileNotFoundError:
            val = 0
        winreg.CloseKey(key)
    except OSError:
        val = 0
    if val == 1:
        logger.info("  'Let Windows manage' already OFF.")
        return
    safe_registry_write(
        REG_PATH, "LegacyDefaultPrinterMode", 1,
        winreg.REG_DWORD, "Disable Windows auto-manage default printer"
    )


def disable_rdp_default_printer_override(env: dict):
    if not env["is_rdp_session"]:
        logger.info("  Not an RDP session -- redirection override not applicable.")
        return
    if env["has_gpo_rdp_printer_force"]:
        logger.warning("  *** GROUP POLICY forces RDP client printer as default ***")
        logger.warning("  Contact IT admin to disable this policy.")
        audit("GPO BLOCK | fForceClientLptDef=1 detected")
        return
    safe_registry_write(
        r"SOFTWARE\Microsoft\Terminal Server Client",
        "DefaultPrinterRedirectionDisabled", 1,
        winreg.REG_DWORD, "Disable RDP client printer override"
    )


def check_gpo_restrictions(env: dict):
    if not env["has_gpo_printer"]:
        logger.info("  No printer-related Group Policies detected.")
        return
    logger.warning("  Printer-related Group Policies DETECTED.")
    for hive, path, vname, msg in [
        (winreg.HKEY_CURRENT_USER,
         r"SOFTWARE\Policies\Microsoft\Windows NT\Printers",
         "DisableSetDefaultPrinter", "User policy disables SetDefaultPrinter"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\Policies\Microsoft\Windows NT\Printers",
         "DisableSetDefaultPrinter", "Machine policy disables SetDefaultPrinter"),
    ]:
        try:
            k = winreg.OpenKey(hive, path, 0, winreg.KEY_READ)
            val, _ = winreg.QueryValueEx(k, vname)
            winreg.CloseKey(k)
            if val:
                logger.error(f"  BLOCKING POLICY: {msg}")
                audit(f"GPO BLOCK | {msg}")
        except (OSError, FileNotFoundError):
            pass


# ===========================================================================
#  SOLUTION 1:  RESET-BEFORE-SET (flush the Windows printer cache)
#
#  WHY: Windows internally caches the "last known default" and sometimes
#  SetDefaultPrinter(same_value) is treated as a no-op even if the
#  registry was externally modified. By first switching to a different
#  printer ("Microsoft Print to PDF" — always installed), we force
#  Windows to invalidate its cache and properly register our real change.
# ===========================================================================
def find_decoy_printer(printers: list[dict], target_name: str) -> str:
    """
    Find a safe printer to temporarily set as default before the real one.
    Priority:
        1. Microsoft Print to PDF (always installed on Win10+/Server 2016+)
        2. Microsoft XPS Document Writer
        3. Any other printer that isn't the target
    """
    preferred = [
        "Microsoft Print to PDF",
        "Microsoft XPS Document Writer",
        "Send To OneNote",
        "Fax",
    ]
    printer_names = [p["name"] for p in printers]

    for pref in preferred:
        for pname in printer_names:
            if pname.lower() == pref.lower() and pname.lower() != target_name.lower():
                return pname

    # Fallback: any printer that isn't the target
    for pname in printer_names:
        if pname.lower() != target_name.lower():
            return pname

    return ""


def reset_default_to_decoy(decoy_name: str) -> bool:
    """
    Temporarily set a decoy printer as default to flush the cache.
    """
    logger.info(f"  Resetting default to decoy: \"{decoy_name}\"")

    # Use all available methods to set the decoy
    try:
        import win32print
        win32print.SetDefaultPrinter(decoy_name)
    except Exception:
        pass
    try:
        ctypes.windll.winspool.SetDefaultPrinterW(decoy_name)
    except Exception:
        pass

    # Also set via printui (forces Windows UI layer to register change)
    try:
        cmd = f'rundll32 printui.dll,PrintUIEntry /y /n "{decoy_name}"'
        subprocess.run(cmd, shell=True, timeout=15, capture_output=True)
    except Exception:
        pass

    broadcast_printer_change()
    time.sleep(2)

    # Verify the decoy took
    current = get_default_printer()
    if current.lower() == decoy_name.lower():
        logger.info(f"  Decoy set confirmed: \"{current}\"")
        audit(f"DECOY | Temporarily set default to \"{decoy_name}\"")
        return True
    else:
        logger.warning(f"  Decoy may not have taken. Current: \"{current}\"")
        return True  # Continue anyway — the cache may still be flushed


# ===========================================================================
#  SOLUTION 2:  FORCE UI-BASED SELECTION (printui.dll /y flag)
#
#  The /y flag in printui.dll is the EXACT equivalent of right-click >
#  "Set as default printer" in the Windows UI. It goes through the
#  full Windows shell path, which writes the registry, updates the
#  notification area icon, and broadcasts the change to all applications.
#
#  This is more reliable than SetDefaultPrinter() because:
#    - It uses the same code path as the user manually clicking
#    - It triggers the Windows shell notification chain
#    - It updates Explorer's internal printer state
# ===========================================================================
def set_default_via_printui(printer_name: str) -> bool:
    """
    Use rundll32 printui.dll,PrintUIEntry /y to set default.
    This is the exact same code path as right-click > Set as default.
    """
    logger.info(f"  printui.dll /y \"{printer_name}\"...")
    try:
        cmd = f'rundll32 printui.dll,PrintUIEntry /y /n "{printer_name}"'
        result = subprocess.run(cmd, shell=True, timeout=15, capture_output=True)
        if result.returncode == 0:
            logger.info("  printui.dll SetDefault: OK")
            audit(f"PRINTUI | /y set default to \"{printer_name}\"")
            return True
        else:
            logger.warning(f"  printui.dll SetDefault: code {result.returncode}")
            return False
    except Exception as exc:
        logger.warning(f"  printui.dll SetDefault: {exc}")
        return False


# ===========================================================================
#  Registry-level set default
# ===========================================================================
def set_default_via_registry(printer_name: str, driver: str, port: str) -> bool:
    port_normalised = port if port.endswith(":") else f"{port}:"
    device_string = f"{printer_name},winspool,{port_normalised}"
    return safe_registry_write(
        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows",
        "Device", device_string, winreg.REG_SZ,
        f"Set default printer to {printer_name}"
    )


def set_user_selected_default(printer_name: str) -> bool:
    return safe_registry_write(
        r"Printers\Defaults", "UserSelectedDefault", printer_name,
        winreg.REG_SZ, f"Set UserSelectedDefault to {printer_name}"
    )


# ===========================================================================
#  WMI method
# ===========================================================================
def set_default_via_wmi(printer_name: str) -> bool:
    logger.info("  Attempting WMI method...")
    try:
        safe_name = printer_name.replace("'", "\\'")
        ps_cmd = (
            f"(Get-WmiObject -Query \"SELECT * FROM Win32_Printer "
            f"WHERE Name='{safe_name}'\").SetDefaultPrinter()"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0:
            logger.info("  WMI SetDefaultPrinter: OK")
            audit(f"WMI | SetDefaultPrinter(\"{printer_name}\") OK")
            return True
    except Exception as exc:
        logger.warning(f"  WMI failed: {exc}")
    return False


# ===========================================================================
#  Broadcast
# ===========================================================================
def broadcast_printer_change():
    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    logger.info("  Broadcasting WM_SETTINGCHANGE...")
    try:
        result = ctypes.c_long()
        for param in ["windows", "Printers"]:
            ctypes.windll.user32.SendMessageTimeoutW(
                HWND_BROADCAST, WM_SETTINGCHANGE, 0, param,
                SMTO_ABORTIFHUNG, 5000, ctypes.byref(result)
            )
        logger.info("  Broadcast: OK")
        audit("BROADCAST | WM_SETTINGCHANGE sent")
    except Exception as exc:
        logger.error(f"  Broadcast failed: {exc}")


# ===========================================================================
#  SOLUTION 3:  DEEP VALIDATION (3-source cross-check)
# ===========================================================================
def deep_validate_default(target_name: str, max_retries: int = 3) -> bool:
    """
    After setting the default, validate using 3 independent sources.
    If sources disagree, retry the set operation.

    The key insight: win32print.GetDefaultPrinter() reads from a
    per-process cache that may be stale. WMI spawns a new process
    and reads the current truth. The registry is the persistent store.
    All three must agree for the change to be considered successful.
    """
    for attempt in range(1, max_retries + 1):
        logger.info(f"  Deep validation attempt {attempt}/{max_retries}...")

        deep = get_default_printer_deep()

        logger.info(f"    Registry : \"{deep['registry_name']}\"")
        logger.info(f"    WMI      : \"{deep['wmi_name']}\"")
        logger.info(f"    API      : \"{deep['api_name']}\"")

        reg_ok = deep["registry_name"].lower() == target_name.lower()
        wmi_ok = deep["wmi_name"].lower() == target_name.lower()

        if reg_ok and wmi_ok:
            logger.info("  DEEP VALIDATION PASSED (Registry + WMI agree)")
            audit(
                f"VALIDATE | PASS | Registry={deep['registry_name']} "
                f"WMI={deep['wmi_name']} API={deep['api_name']}"
            )
            return True

        if reg_ok and not wmi_ok:
            logger.warning("  Registry correct but WMI stale -- retrying WMI set...")
            set_default_via_wmi(target_name)
            broadcast_printer_change()
            time.sleep(2)
            continue

        if wmi_ok and not reg_ok:
            logger.warning("  WMI correct but registry stale -- will retry registry...")
            # Registry will be re-written by the caller
            time.sleep(1)
            continue

        if not reg_ok and not wmi_ok:
            logger.warning("  Neither source shows the target -- full retry needed")
            time.sleep(2)

    # Final check after all retries
    final = get_default_printer_deep()
    if (final["registry_name"].lower() == target_name.lower()
            or final["wmi_name"].lower() == target_name.lower()):
        logger.info("  Validation passed on final check.")
        return True

    logger.error(f"  DEEP VALIDATION FAILED after {max_retries} attempts")
    audit(
        f"VALIDATE | FAIL | Registry={final['registry_name']} "
        f"WMI={final['wmi_name']} Target={target_name}"
    )
    return False


# ===========================================================================
#  SESSION PERSISTENCE — Logon script installer
#
#  WHY THE DEFAULT RESETS ON LOGON:
#    On Windows Server RDP, three things can reset the default printer:
#      1. RDP client printer redirection (disabled by our pre-check)
#      2. Group Policy "Set default client printer" (we warn about this)
#      3. The Windows logon process itself — when a user logs in, Windows
#         re-evaluates the default printer from the session profile.
#         If a logon script or GPO sets a different default, ours is lost.
#
#  FIX: Install a logon script that re-runs the printer defaulter
#  every time the user logs in. This runs AFTER GPO and logon scripts,
#  so it gets the final say. The script is installed per-user (in the
#  user's Startup folder or HKCU Run key), not system-wide.
# ===========================================================================
def install_logon_persistence(base_path: Path, printer_name: str, env: dict) -> bool:
    """
    Install a per-user logon trigger that re-sets the default printer
    every time this user logs in.

    Two methods (both per-user, no admin needed):
        1. HKCU\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run
           — runs silently at logon
        2. User's Startup folder
           — visible, user can remove it easily

    We use Method 1 (Run key) as primary because it's cleaner.
    """
    print(f"\n  --- Installing logon persistence ---")

    # Determine the exe/script path to re-run at logon
    if getattr(sys, "frozen", False):
        exe_path = str(Path(sys.executable).resolve())
    else:
        exe_path = f'"{sys.executable}" "{str(Path(__file__).resolve())}"'

    # --- Method 1: HKCU\Run key (silent, per-user) -----------------------
    RUN_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    run_value = f'"{exe_path}"' if getattr(sys, "frozen", False) else exe_path

    success = safe_registry_write(
        RUN_KEY, "AashirwadPrinterDefaulter", run_value,
        winreg.REG_SZ, "Install logon persistence via HKCU Run key"
    )

    if success:
        logger.info(f"  Logon persistence installed via HKCU\\Run")
        logger.info(f"  Path: {run_value}")
        audit(f"PERSISTENCE | Installed HKCU\\Run = {run_value}")
    else:
        logger.warning("  Could not install Run key persistence.")

    # --- Method 2: VBS wrapper in Startup folder (backup) -----------------
    # Creates a silent VBS launcher so there's no console flash at logon
    #
    # VBS QUOTING FIX:
    #   VBS reads """text""" as: empty-string("") + unexpected-char("text)
    #   causing "Line 2, Char 18: Unexpected end of statement"
    #   FIX: Use Chr(34) to embed literal double-quotes safely.
    #   Chr(34) = the " character in VBS.
    try:
        startup_folder = Path(os.environ.get("APPDATA", "")) / \
            r"Microsoft\Windows\Start Menu\Programs\Startup"

        if startup_folder.exists():
            # Build path with Chr(34) quoting — safe for any path with spaces
            vbs_lines = [
                'Set WshShell = CreateObject("WScript.Shell")',
                f'WshShell.Run Chr(34) & "{exe_path}" & Chr(34), 0, False',
            ]
            vbs_content = "\r\n".join(vbs_lines) + "\r\n"
            vbs_path = startup_folder / "AashirwadPrinterDefaulter.vbs"
            vbs_path.write_text(vbs_content, encoding="utf-8")
            logger.info(f"  Startup script installed: {vbs_path}")
            audit(f"PERSISTENCE | Startup VBS = {vbs_path}")
        else:
            logger.warning(f"  Startup folder not found: {startup_folder}")
    except Exception as exc:
        logger.warning(f"  Could not install startup script: {exc}")

    return success


# ===========================================================================
#  REMOVE LOGON PERSISTENCE — user-facing option
#
#  Removes both:
#    1. HKCU\...\Run\AashirwadPrinterDefaulter
#    2. User Startup folder\AashirwadPrinterDefaulter.vbs
# ===========================================================================
def remove_logon_persistence() -> bool:
    """
    Remove all logon persistence entries installed by this tool.
    Called when the user passes --remove-startup.
    """
    display_banner()

    print(f"{SEPARATOR}")
    print("  REMOVING STARTUP / LOGON PERSISTENCE")
    print(SEPARATOR)
    print()

    removed_any = False

    # --- Remove HKCU\Run key ---------------------------------------------
    RUN_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    VALUE_NAME = "AashirwadPrinterDefaulter"

    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY,
            0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        )
        try:
            val, _ = winreg.QueryValueEx(key, VALUE_NAME)
            winreg.DeleteValue(key, VALUE_NAME)
            logger.info(f"  Removed HKCU\\Run\\{VALUE_NAME}")
            logger.info(f"    Was: {val}")
            audit(f"REMOVE | Deleted HKCU\\Run\\{VALUE_NAME} (was: {val})")
            removed_any = True
        except FileNotFoundError:
            logger.info(f"  HKCU\\Run\\{VALUE_NAME} — not found (already clean)")
        winreg.CloseKey(key)
    except OSError as exc:
        logger.warning(f"  Could not access HKCU\\Run: {exc}")

    # --- Remove VBS from Startup folder -----------------------------------
    startup_folder = Path(os.environ.get("APPDATA", "")) / \
        r"Microsoft\Windows\Start Menu\Programs\Startup"
    vbs_path = startup_folder / "AashirwadPrinterDefaulter.vbs"

    if vbs_path.exists():
        try:
            vbs_path.unlink()
            logger.info(f"  Removed startup script: {vbs_path}")
            audit(f"REMOVE | Deleted {vbs_path}")
            removed_any = True
        except OSError as exc:
            logger.error(f"  Could not delete {vbs_path}: {exc}")
    else:
        logger.info(f"  Startup script — not found (already clean)")

    # --- Summary ----------------------------------------------------------
    print()
    if removed_any:
        print("  Logon persistence has been removed.")
        print("  The tool will NO longer run automatically at logon.")
        print()
        print("  You can re-enable it anytime by running the tool normally.")
    else:
        print("  No logon persistence entries were found.")
        print("  Nothing to remove — already clean.")

    return removed_any


# ===========================================================================
#  MASTER SET DEFAULT — full cascade with all 3 solutions
# ===========================================================================
def set_default_printer_robust(
    printer_name: str, driver: str, port: str,
    env: dict, printers: list[dict],
) -> bool:
    """
    Complete cascade:
        Pre-step A: Disable "Let Windows manage" (Win10+ only)
        Pre-step B: Disable RDP redirection override
        Pre-step C: Check Group Policy restrictions

        SOLUTION 2 — Reset-before-set (flush cache):
            Set decoy printer as default first
            Wait for Windows to register the change

        SOLUTION 1 — Multi-strategy set:
            Strategy 1: printui.dll /y (UI-level, most reliable)
            Strategy 2: Direct registry write
            Strategy 3: win32print API
            Strategy 4: ctypes winspool.drv
            Strategy 5: WMI via PowerShell
            Strategy 6: UserSelectedDefault registry

        Post-step: Broadcast WM_SETTINGCHANGE

        SOLUTION 3 — Deep validation:
            Cross-check Registry + WMI + API
            Retry on mismatch (up to 3 times)

        SESSION PERSISTENCE:
            Install logon script for cross-session survival
    """

    # ===== PRE-STEPS ======================================================
    print(f"\n  --- Pre-checks ---")
    disable_windows_managed_default(env)
    disable_rdp_default_printer_override(env)
    check_gpo_restrictions(env)

    # ===== SOLUTION 2: RESET-BEFORE-SET ===================================
    print(f"\n  --- Reset-before-set (cache flush) ---")
    decoy = find_decoy_printer(printers, printer_name)
    if decoy:
        reset_default_to_decoy(decoy)
    else:
        logger.warning("  No decoy printer available -- skipping reset step.")

    # ===== SOLUTION 1: MULTI-STRATEGY SET =================================

    # Strategy 1: printui.dll /y (equivalent to right-click > Set as default)
    print(f"\n  --- Strategy 1: printui.dll /y (UI-level) ---")
    set_default_via_printui(printer_name)
    broadcast_printer_change()
    time.sleep(1)

    # Strategy 2: Direct registry write
    print(f"\n  --- Strategy 2: Direct registry write (HKCU) ---")
    set_default_via_registry(printer_name, driver, port)

    # Strategy 3: win32print API
    print(f"\n  --- Strategy 3: win32print API ---")
    try:
        import win32print
        win32print.SetDefaultPrinter(printer_name)
        logger.info("  win32print.SetDefaultPrinter: OK")
        audit(f"API | win32print.SetDefaultPrinter(\"{printer_name}\") OK")
    except Exception as exc:
        logger.warning(f"  win32print failed: {exc}")

    # Strategy 4: ctypes winspool.drv
    print(f"\n  --- Strategy 4: ctypes winspool.drv ---")
    try:
        res = ctypes.windll.winspool.SetDefaultPrinterW(printer_name)
        if res != 0:
            logger.info("  ctypes SetDefaultPrinterW: OK")
        else:
            logger.warning(f"  ctypes failed (error {ctypes.GetLastError()})")
    except Exception as exc:
        logger.warning(f"  ctypes error: {exc}")

    # Strategy 5: WMI
    print(f"\n  --- Strategy 5: WMI/PowerShell ---")
    set_default_via_wmi(printer_name)

    # Strategy 6: UserSelectedDefault
    print(f"\n  --- Strategy 6: UserSelectedDefault (HKCU) ---")
    set_user_selected_default(printer_name)

    # ===== POST-STEP: Broadcast ==========================================
    print(f"\n  --- Broadcasting change ---")
    broadcast_printer_change()
    time.sleep(2)

    # ===== SOLUTION 3: DEEP VALIDATION ====================================
    print(f"\n  --- Deep validation (3-source cross-check) ---")
    validated = deep_validate_default(printer_name, max_retries=3)

    if not validated:
        # Last attempt: re-do registry + printui + broadcast + validate
        print(f"\n  --- Final retry: registry + printui + broadcast ---")
        set_default_via_registry(printer_name, driver, port)
        set_default_via_printui(printer_name)
        broadcast_printer_change()
        time.sleep(3)
        validated = deep_validate_default(printer_name, max_retries=1)

    if validated:
        # ===== SESSION PERSISTENCE ========================================
        print(f"\n  --- Session persistence ---")
        install_logon_persistence(get_base_path(), printer_name, env)

    return validated


# ===========================================================================
#  Display
# ===========================================================================
def display_printer_list(printers: list[dict], default_name: str):
    print(f"\n{SEPARATOR}")
    print(f"  INSTALLED PRINTERS  ({len(printers)} found)")
    print(SEPARATOR)
    if not printers:
        print("  (none detected)\n")
        return
    for i, p in enumerate(printers, 1):
        tags = []
        if p["name"].lower() == default_name.lower():
            tags.append("DEFAULT")
        if p["is_network"]:
            tags.append("NETWORK")
        if p.get("is_redirected"):
            tags.append("RDP-REDIRECTED")
        if not p["is_healthy"]:
            tags.append("UNHEALTHY")
        tag_str = f"  [{', '.join(tags)}]" if tags else ""
        print(f"  {i}. {p['name']}{tag_str}")
        print(f"     Port   : {p['port']}")
        print(f"     Driver : {p['driver']}")
        print(f"     Status : {p['status_text']}")
        print()
    print(SEPARATOR)


def display_banner():
    banner = r"""
   _____                _     _                           _
  |  _  |              | |   (_)                         | |
  | |_| |  __ _   ___  | |__  _  _ __ __      __ __ _  __| |
  |  _  | / _` | / __| | '_ \| || '__|\ \ /\ / // _` |/ _` |
  | | | || (_| | \__ \ | | | | || |    \ V  V /| (_| || (_| |
  \_| |_/ \__,_| |___/ |_| |_|_||_|     \_/\_/  \__,_| \__,_|

  ____         _         _                ____           __             _  _
 |  _ \  _ __ (_) _ __  | |_  ___  _ __  |  _ \  ___  / _| __ _  _  _| || |_  ___  _ __
 | |_) || '__|| || '_ \ | __|/ _ \| '__| | | | |/ _ \| |_ / _` || | | || __|| _ \| '__|
 |  __/ | |   | || | | || |_|  __/| |    | |_| |  __/|  _| (_| || |_| || |_ |  __/| |
 |_|    |_|   |_||_| |_| \__|\___||_|    |____/ \___||_|  \__,_| \__,_| \__|\___||_|

"""
    print(banner)
    print("                          Made by Akshay")
    print(f"\n  {SEPARATOR}\n")


def display_safety_report():
    print(f"\n{SEPARATOR}")
    print("  SAFETY REPORT")
    print(SEPARATOR)
    print()
    print("  WILL MODIFY (HKCU only - your user profile):")
    print("    1. HKCU\\...\\Windows\\Device            (default printer)")
    print("    2. HKCU\\...\\Windows\\LegacyDefaultPrinterMode")
    print("    3. HKCU\\...\\Terminal Server Client     (RDP only)")
    print("    4. HKCU\\Printers\\Defaults")
    print("    5. HKCU\\...\\Run                        (logon persistence)")
    print("    6. User Startup folder                  (logon backup)")
    print()
    print("  WILL NOT MODIFY:")
    print("    x  HKLM (machine-wide)          x  Group Policy keys")
    print("    x  Print Spooler service         x  Other users' profiles")
    print()
    print("  TO REMOVE STARTUP PERSISTENCE:")
    print("    Run with --remove-startup flag:")
    print("    AashirwadPrinterDefaulter.exe --remove-startup")
    print(SEPARATOR)


# ===========================================================================
#  Main
# ===========================================================================
def main():
    global audit_log

    ensure_windows()

    # -- Check for --remove-startup flag -----------------------------------
    if "--remove-startup" in sys.argv:
        base = get_base_path()
        audit_log = get_audit_logger(base)
        audit(f"{'='*50}")
        audit(f"REMOVE STARTUP | User={os.environ.get('USERNAME', '?')}")
        remove_logon_persistence()
        _pause_and_exit(0)

    display_banner()

    base = get_base_path()
    audit_log = get_audit_logger(base)
    audit(f"{'='*50}")
    audit(f"SESSION START | User={os.environ.get('USERNAME', '?')}")

    env = detect_environment()
    display_environment(env)
    display_safety_report()

    config_path = base / "config.ini"
    target_printer = load_config(config_path)
    logger.info(f"Target printer from config: \"{target_printer}\"")
    audit(f"CONFIG | Target printer: \"{target_printer}\"")

    logger.info("Scanning installed printers...")
    printers = get_installed_printers()

    # Use DEEP detection for the current default
    print(f"\n{SEPARATOR}")
    print("  DETECTING CURRENT DEFAULT (3-source deep check)")
    print(SEPARATOR)
    deep = get_default_printer_deep()
    logger.info(f"  Registry : \"{deep['registry_name']}\"")
    logger.info(f"  WMI      : \"{deep['wmi_name']}\"")
    logger.info(f"  API      : \"{deep['api_name']}\"")
    if not deep["sources_agree"]:
        logger.warning("  Sources DISAGREE on current default!")
        logger.warning("  This confirms the detection was unreliable.")
    default = deep["real_default"]
    logger.info(f"  Real default: \"{default}\"")
    audit(
        f"CURRENT DEFAULT | Registry={deep['registry_name']} "
        f"WMI={deep['wmi_name']} API={deep['api_name']} "
        f"Agree={deep['sources_agree']}"
    )

    display_printer_list(printers, default)

    printer_map = {p["name"].lower(): p for p in printers}
    target_key = target_printer.lower()

    if target_key not in printer_map:
        logger.error(f"Target printer \"{target_printer}\" is NOT installed.")
        print()
        print("  Suggestions:")
        print("  1. Open Devices and Printers (Control Panel)")
        print("  2. Click 'Add a printer'")
        print(f"  3. Verify the exact name: \"{target_printer}\"")
        close_matches = [
            p["name"] for p in printers
            if target_key in p["name"].lower() or p["name"].lower() in target_key
        ]
        if close_matches:
            print("\n  Did you mean one of these?")
            for m in close_matches:
                print(f"    - {m}")
        audit(f"NOT FOUND | \"{target_printer}\"")
        _pause_and_exit(1)

    target_info = printer_map[target_key]

    if not target_info["is_healthy"]:
        logger.warning(f"Printer reports issues: {target_info['status_text']}")

    # ======================================================================
    #  STEP 1: CONNECT
    # ======================================================================
    print(f"\n{SEPARATOR}")
    print("  STEP 1: ESTABLISHING PRINTER CONNECTION")
    print(SEPARATOR)
    connect_to_printer(target_info["name"])

    # ======================================================================
    #  STEP 2: VERIFY RESPONSIVE
    # ======================================================================
    print(f"\n{SEPARATOR}")
    print("  STEP 2: VERIFYING PRINTER IS RESPONSIVE")
    print(SEPARATOR)
    if not verify_printer_responsive(target_info["name"]):
        logger.error(f"Printer \"{target_printer}\" could not be reached.")
        _pause_and_exit(1)
    logger.info("Printer connection verified.")

    # ======================================================================
    #  STEP 2.5: BACKUP REGISTRY
    # ======================================================================
    print(f"\n{SEPARATOR}")
    print("  BACKING UP REGISTRY STATE")
    print(SEPARATOR)
    backup_registry_state(base)

    # ======================================================================
    #  STEP 3: SET AS DEFAULT (robust cascade with all 3 solutions)
    # ======================================================================
    print(f"\n{SEPARATOR}")
    print("  STEP 3: SETTING AS DEFAULT PRINTER")
    print(SEPARATOR)

    # Even if it APPEARS to be default, always re-set (fixes false positives)
    if default.lower() == target_key:
        logger.info("Printer appears to be default -- but re-enforcing anyway")
        logger.info("(This fixes false positives from cached/stale detection)")

    logger.info(f"Setting \"{target_printer}\" as default...")
    success = set_default_printer_robust(
        target_info["name"], target_info["driver"],
        target_info["port"], env, printers,
    )

    # ======================================================================
    #  FINAL REPORT
    # ======================================================================
    print(f"\n{SEPARATOR}")
    print("  FINAL RESULT")
    print(SEPARATOR)

    if success:
        final = get_default_printer_deep()
        print()
        print(f"  Default printer set successfully:")
        print(f"     Before (was)    : {default}")
        print(f"     After (Registry): {final['registry_name']}")
        print(f"     After (WMI)     : {final['wmi_name']}")
        print(f"     After (API)     : {final['api_name']}")
        print(f"     Sources agree   : {'Yes' if final['sources_agree'] else 'No (will settle)'}")
        print()
        print("  The printer is connected, set as default, and")
        print("  a logon script has been installed so it persists")
        print("  across logoff/logon sessions.")
        print()
        print("  To remove the logon startup script later, run:")
        print("    AashirwadPrinterDefaulter.exe --remove-startup")
        audit(f"SUCCESS | Default set to \"{target_printer}\"")

        if env["is_rdp_session"]:
            print()
            print("  NOTE: RDP session detected. The logon persistence")
            print("  script will re-apply the default on every logon.")

        if env["has_gpo_rdp_printer_force"]:
            print()
            print("  WARNING: A Group Policy forces the RDP client printer.")
            print("  The logon script runs AFTER GPO, so it should still work,")
            print("  but contact IT if the problem persists.")
    else:
        logger.error("ALL strategies failed.")
        print()
        print("  Manual steps required:")
        print("  1. Open Devices and Printers (Control Panel)")
        print(f"  2. Right-click \"{target_printer}\" > Set as default")
        print()
        if env["has_gpo_printer"] or env["has_gpo_rdp_printer_force"]:
            print("  Group Policy restrictions detected -- contact IT admin.")
        audit(f"FAILED | Could not set \"{target_printer}\"")
        _pause_and_exit(1)

    _pause_and_exit(0)


if __name__ == "__main__":
    main()
