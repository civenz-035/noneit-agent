"""Terminal profile discovery and clean launch plans for local and SSH terminals.

Profiles are probed once per node and cached. Every launch starts the chosen
interpreter directly in the workspace directory with native arguments or
environment, so no ``cd ...\\n`` is typed into a fresh PowerShell PSReadLine.
"""
import base64
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from app.workspace.security import to_windows_native_path

_PROFILE_RE = re.compile(r"^PROFILE:([a-z0-9-]+)=(.+)$", re.IGNORECASE)
WINDOWS_ORDER = (
    ("default", "Default"),
    ("pwsh", "PowerShell 7"),
    ("powershell", "Windows PowerShell"),
    ("cmd", "CMD"),
    ("git-bash", "Git Bash"),
    ("msys2", "MSYS2"),
)
POSIX_ORDER = (
    ("default", "Default"),
    ("bash", "bash"),
    ("zsh", "zsh"),
    ("fish", "fish"),
    ("sh", "sh"),
)
_WINDOWS_IDS = {item[0] for item in WINDOWS_ORDER}
_POSIX_IDS = {item[0] for item in POSIX_ORDER}
_probe_cache: Dict[str, List["TerminalProfile"]] = {}


@dataclass(frozen=True)
class TerminalProfile:
    id: str
    label: str
    path: str = ""
    platform: str = "posix"

    def public(self) -> Dict[str, str]:
        return {"id": self.id, "label": self.label}

def clear_profile_cache() -> None:
    _probe_cache.clear()

def normalize_windows_cwd(path_str: str) -> str:
    """Normalize Windows SFTP/MSYS paths (``/C:/Work/demo``) to ``C:\\Work\\demo``."""
    raw = (path_str or "").strip()
    return to_windows_native_path(raw) if raw else "C:\\"

def ps_quote(value: str) -> str:
    """Quote a value as a PowerShell single-quoted literal."""
    return "'" + str(value).replace("'", "''") + "'"

def encode_powershell_command(script: str) -> str:
    """Wrap a PowerShell script in a shell-neutral -EncodedCommand invocation."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return f"powershell.exe -NoProfile -NoLogo -EncodedCommand {encoded}"


def windows_probe_script() -> str:
    """PowerShell probe printing ``PROFILE:<id>=<path>`` for installed tools."""
    return (
        "$ErrorActionPreference='SilentlyContinue';"
        "function Show($id,$p){ if($p -and (Test-Path -LiteralPath $p)){"
        " Write-Output \"PROFILE:$id=$p\" } };"
        "$pwsh=(Get-Command pwsh.exe -ErrorAction SilentlyContinue |"
        " Select-Object -First 1).Source; Show 'pwsh' $pwsh;"
        "$sys=$env:SystemRoot;"
        "Show 'powershell' (Join-Path $sys 'System32\\WindowsPowerShell\\v1.0\\powershell.exe');"
        "Show 'cmd' (Join-Path $sys 'System32\\cmd.exe');"
        "$git=@("
        "(Join-Path $env:ProgramFiles 'Git\\bin\\bash.exe'),"
        "(Join-Path $env:ProgramW6432 'Git\\bin\\bash.exe'),"
        "(Join-Path $env:LOCALAPPDATA 'Programs\\Git\\bin\\bash.exe'));"
        "foreach($c in $git){ if($c -and (Test-Path -LiteralPath $c)){"
        " Write-Output \"PROFILE:git-bash=$c\"; break } };"
        "$msys=@('C:\\msys64\\usr\\bin\\bash.exe',"
        " (Join-Path $env:SystemDrive 'msys64\\usr\\bin\\bash.exe'));"
        "foreach($c in $msys){ if($c -and (Test-Path -LiteralPath $c)){"
        " Write-Output \"PROFILE:msys2=$c\"; break } }"
    )


POSIX_PROBE_SCRIPT = (
    "for c in bash zsh fish sh; do "
    "p=$(command -v \"$c\" 2>/dev/null) && printf 'PROFILE:%s=%s\\n' \"$c\" \"$p\"; "
    "done"
)


def parse_probe_output(text: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for line in str(text or "").splitlines():
        match = _PROFILE_RE.match(line.strip())
        if match:
            found.setdefault(match.group(1).lower(), match.group(2).strip())
    return found


def windows_profiles_from_probe(found: Dict[str, str]) -> List[TerminalProfile]:
    profiles = [TerminalProfile("default", "Default", "", "windows")]
    for profile_id, label in WINDOWS_ORDER[1:]:
        if found.get(profile_id):
            profiles.append(TerminalProfile(profile_id, label, found[profile_id], "windows"))
    return profiles


def posix_profiles_from_probe(found: Dict[str, str]) -> List[TerminalProfile]:
    profiles = [TerminalProfile("default", "Default", "", "posix")]
    for profile_id, label in POSIX_ORDER[1:]:
        if found.get(profile_id):
            profiles.append(TerminalProfile(profile_id, label, found[profile_id], "posix"))
    return profiles


def _find_profile(profiles: Optional[List[TerminalProfile]], profile_id: str):
    for item in profiles or []:
        if item.id == profile_id:
            return item
    return None


def _run_local_probe() -> str:
    if sys.platform == "win32":
        encoded = base64.b64encode(windows_probe_script().encode("utf-16-le")).decode("ascii")
        cmd = ["powershell.exe", "-NoProfile", "-NoLogo", "-NonInteractive", "-EncodedCommand", encoded]
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout or ""
        except Exception:
            return ""
    try:
        done = subprocess.run(["/bin/sh", "-c", POSIX_PROBE_SCRIPT],
                              capture_output=True, text=True, timeout=8)
        return done.stdout or ""
    except Exception:
        found = {name: shutil.which(name) for name in ("bash", "zsh", "fish", "sh")}
        return "\n".join(f"PROFILE:{k}={v}" for k, v in found.items() if v)


async def get_terminal_profiles(backend: Any, pool: Any = None) -> List[TerminalProfile]:
    """Return cached available profiles for *backend* (local or SSH node)."""
    key = f"ssh:{backend.node_id}" if backend.kind == "ssh" else f"local:{sys.platform}"
    cached = _probe_cache.get(key)
    if cached is not None:
        return cached
    if backend.kind == "ssh":
        conn, caps = await pool.get(backend.node)
        if caps.platform_kind == "windows":
            proc = await conn.run(encode_powershell_command(windows_probe_script()), check=False)
            profiles = windows_profiles_from_probe(parse_probe_output(str(proc.stdout or "")))
        else:
            proc = await conn.run(POSIX_PROBE_SCRIPT, check=False)
            profiles = posix_profiles_from_probe(parse_probe_output(str(proc.stdout or "")))
    elif sys.platform == "win32":
        profiles = windows_profiles_from_probe(parse_probe_output(_run_local_probe()))
    else:
        profiles = posix_profiles_from_probe(parse_probe_output(_run_local_probe()))
    _probe_cache[key] = profiles
    return profiles


def _windows_local_launch(profile: TerminalProfile, win_cwd: str) -> Tuple[List[str], Dict[str, str]]:
    if profile.id == "pwsh":
        return [profile.path, "-NoLogo", "-WorkingDirectory", win_cwd], {}
    if profile.id == "powershell":
        return [profile.path, "-NoLogo", "-NoExit", "-Command",
                f"Set-Location -LiteralPath {ps_quote(win_cwd)}"], {}
    if profile.id == "cmd":
        return [profile.path, "/d", "/k", "cd", "/d", win_cwd], {}
    if profile.id == "git-bash":
        return [profile.path, "--login", "-i"], {"CHERE_INVOKING": "1"}
    if profile.id == "msys2":
        return [profile.path, "--login", "-i"], {"CHERE_INVOKING": "1", "MSYSTEM": "UCRT64"}
    raise ValueError(f"Unknown terminal profile: {profile.id}")


def build_local_launch(
    profile_id: str,
    cwd: str,
    profiles: Optional[List[TerminalProfile]],
    platform_kind: str,
) -> Tuple[List[str], Dict[str, str]]:
    """Return ``(argv, env_extra)`` for launching a local profile directly in *cwd*."""
    if profile_id == "default":
        raise ValueError("default profile uses the default shell")
    profile = _find_profile(profiles, profile_id)
    if profile is None:
        raise ValueError(f"Terminal profile not available: {profile_id}")
    if platform_kind == "windows":
        if profile_id not in _WINDOWS_IDS:
            raise ValueError(f"Unknown terminal profile: {profile_id}")
        return _windows_local_launch(profile, normalize_windows_cwd(cwd))
    if profile_id not in _POSIX_IDS:
        raise ValueError(f"Unknown terminal profile: {profile_id}")
    return [profile.path or profile_id, "-l"], {}


def windows_remote_launch_script(profile: TerminalProfile, win_cwd: str) -> str:
    """PowerShell script that starts *profile* interactively in *win_cwd*."""
    exe = ps_quote(profile.path)
    prefix = f"Set-Location -LiteralPath {ps_quote(win_cwd)}; "
    if profile.id == "pwsh":
        return f"{prefix}& {exe} -NoLogo -WorkingDirectory {ps_quote(win_cwd)}"
    if profile.id == "powershell":
        cmd = "Set-Location -LiteralPath " + ps_quote(win_cwd)
        return f"{prefix}& {exe} -NoLogo -NoExit -Command {ps_quote(cmd)}"
    if profile.id == "cmd":
        return f"{prefix}& {exe} /d /k {ps_quote('cd /d ' + chr(34) + win_cwd + chr(34))}"
    if profile.id == "git-bash":
        return f"{prefix}$env:CHERE_INVOKING='1'; & {exe} --login -i"
    if profile.id == "msys2":
        return (
            f"{prefix}$env:CHERE_INVOKING='1'; $env:MSYSTEM='UCRT64'; "
            f"& {exe} --login -i"
        )
    raise ValueError(f"Unknown terminal profile: {profile.id}")


def build_remote_windows_launch(
    profile_id: str,
    root_path: str,
    profiles: Optional[List[TerminalProfile]],
) -> Optional[Tuple[str, str, str]]:
    """Return ``(remote_command, shell_label, cwd)`` or ``None`` for default."""
    if profile_id in ("", "default"):
        return None
    profile = _find_profile(profiles, profile_id)
    if profile is None or profile.platform != "windows":
        raise ValueError(f"Terminal profile not available: {profile_id}")
    win_cwd = normalize_windows_cwd(root_path)
    script = windows_remote_launch_script(profile, win_cwd)
    return encode_powershell_command(script), profile.id, win_cwd


def build_remote_posix_launch(
    profile_id: str,
    effective_cwd: str,
    profiles: Optional[List[TerminalProfile]],
) -> Optional[Tuple[str, str, str]]:
    """Return ``(remote_command, shell_label, cwd)`` or ``None`` for default."""
    if profile_id in ("", "default"):
        return None
    profile = _find_profile(profiles, profile_id)
    if profile is None or profile.platform != "posix":
        raise ValueError(f"Terminal profile not available: {profile_id}")
    exe = shlex.quote(profile.path or profile.id)
    cmd = f"cd {shlex.quote(effective_cwd)} && exec {exe} -l"
    return cmd, profile.id, effective_cwd

def windows_startup_bytes(startup_line: str) -> bytes:
    """Encode a startup cd line with CR only (never bare LF) for PSReadLine."""
    return (startup_line.rstrip("\r\n") + "\r").encode("utf-8")
