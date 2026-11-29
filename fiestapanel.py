#!/usr/bin/env python3
"""
FiestaPanel Cross-Platform CLI Management Utility
Supports Linux, macOS, and Windows
"""
import sys
import os
import json
import time
import shutil
import hashlib
import platform
import subprocess

try:
    import psutil
except ImportError:
    psutil = None

try:
    import autostart
except ImportError:
    # Fallback to local file lookup
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import autostart

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("FIESTA_DATA_DIR") or os.environ.get("GATEWAY_DATA_DIR") or SCRIPT_DIR
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
USERS_FILE = os.path.join(DATA_DIR, "users.json")
PID_FILE = os.path.join(DATA_DIR, ".fiestapanel.pid")
LOG_FILE = os.path.join(DATA_DIR, "fiestapanel.log")

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"

def load_config():
    is_docker = os.environ.get("DOCKER") == "1" or os.path.exists("/.dockerenv")
    cfg = {
        "admin_user": "admin",
        "admin_pass": None,
        "server_dir": "/server" if is_docker else os.path.join(SCRIPT_DIR, "minecraft_server"),
        "service_name": "fiesta-portal",
        "host": "0.0.0.0",
        "port": 8080,
        "autostart": True
    }
    target_cfg = CONFIG_FILE
    if not os.path.exists(target_cfg) and DATA_DIR != SCRIPT_DIR and os.path.exists(os.path.join(SCRIPT_DIR, "config.json")):
        target_cfg = os.path.join(SCRIPT_DIR, "config.json")
    if os.path.exists(target_cfg):
        try:
            with open(target_cfg, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

def is_panel_running():
    # 1. Systemd check on Linux
    if IS_LINUX and shutil.which("systemctl"):
        try:
            res = subprocess.run(["systemctl", "is-active", "fiesta-portal"], capture_output=True, text=True, timeout=2)
            if res.stdout.strip() == "active":
                return True, "systemd (fiesta-portal.service)"
        except Exception:
            pass
        try:
            res = subprocess.run(["systemctl", "is-active", "fiestapanel"], capture_output=True, text=True, timeout=2)
            if res.stdout.strip() == "active":
                return True, "systemd (fiestapanel.service)"
        except Exception:
            pass

    # 2. Check PID file
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                pid = int(f.read().strip())
            if psutil and psutil.pid_exists(pid):
                proc = psutil.Process(pid)
                if any("app.py" in str(arg) for arg in (proc.cmdline() or [])):
                    return True, f"PID {pid}"
        except Exception:
            pass

    # 3. Process search
    if psutil:
        for p in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                cmd = p.info.get('cmdline') or []
                if any("app.py" in str(arg) for arg in cmd) and any("python" in str(arg).lower() for arg in cmd):
                    return True, f"PID {p.info['pid']}"
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    return False, "Not running"

def cmd_status():
    cfg = load_config()
    running, details = is_panel_running()
    print("==================================================")
    print("         FiestaPanel Management Suite             ")
    print("==================================================")
    print(f"Platform:      {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Panel State:   {'ONLINE (' + details + ')' if running else 'OFFLINE'}")
    as_st = autostart.get_autostart_status(DATA_DIR)
    as_label = "ENABLED" if as_st.get("enabled") else "DISABLED"
    if as_st.get("details"):
        as_label += f" ({as_st['details']})"
    print(f"Auto-Start:    {as_label}")
    print(f"Web Port:      http://{cfg.get('host', '0.0.0.0')}:{cfg.get('port', 8080)}")
    print(f"MC Directory:  {cfg.get('server_dir')}")
    if running and psutil:
        for p in psutil.process_iter(['pid', 'cmdline', 'memory_info', 'cpu_percent']):
            try:
                cmd = p.info.get('cmdline') or []
                if any("app.py" in str(arg) for arg in cmd):
                    mem = round(p.info['memory_info'].rss / (1024 * 1024), 1)
                    print(f"Memory Usage:  {mem} MB")
                    break
            except Exception:
                pass
    print("==================================================")

def cmd_start():
    running, details = is_panel_running()
    if running:
        print(f"FiestaPanel is already running ({details}).")
        return

    # Try systemd if Linux
    if IS_LINUX and shutil.which("systemctl"):
        for svc in ("fiesta-portal", "fiestapanel"):
            try:
                res = subprocess.run(["sudo", "systemctl", "start", svc], capture_output=True, text=True, timeout=5)
                if res.returncode == 0:
                    print(f"FiestaPanel started via systemd ({svc}.service).")
                    return
            except Exception:
                pass

    # Fallback to direct python launch
    py_bin = sys.executable
    venv_py = os.path.join(SCRIPT_DIR, "venv", "Scripts" if IS_WIN else "bin", "python.exe" if IS_WIN else "python3")
    if os.path.exists(venv_py):
        py_bin = venv_py

    log_out = open(LOG_FILE, "a", encoding="utf-8")
    flags = 0
    if IS_WIN:
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

    proc = subprocess.Popen([py_bin, os.path.join(SCRIPT_DIR, "app.py")], cwd=SCRIPT_DIR, stdout=log_out, stderr=subprocess.STDOUT, creationflags=flags)
    with open(PID_FILE, "w") as f:
        f.write(str(proc.pid))
    print(f"FiestaPanel daemon started in background (PID: {proc.pid}).")
    cfg = load_config()
    p = cfg.get('port', 8080)
    h = cfg.get('host', '0.0.0.0')
    print(f"Access panel locally: http://localhost:{p}")
    if h == "0.0.0.0":
        print(f"Access panel via network/public IP: http://<server-ip>:{p}")

def cmd_stop():
    running, details = is_panel_running()
    if not running:
        print("FiestaPanel is not currently running.")
        return

    if IS_LINUX and shutil.which("systemctl"):
        for svc in ("fiesta-portal", "fiestapanel"):
            try:
                res = subprocess.run(["sudo", "systemctl", "stop", svc], timeout=10)
                if res.returncode == 0:
                    print("FiestaPanel stopped via systemd.")
                    return
            except Exception:
                pass

    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, "r") as f:
                pid = int(f.read().strip())
            if psutil and psutil.pid_exists(pid):
                p = psutil.Process(pid)
                p.terminate()
                p.wait(timeout=5)
            os.remove(PID_FILE)
            print(f"FiestaPanel process (PID {pid}) stopped.")
            return
        except Exception:
            pass

    if psutil:
        for p in psutil.process_iter(['pid', 'cmdline']):
            try:
                cmd = p.info.get('cmdline') or []
                if any("app.py" in str(arg) for arg in cmd) and any("python" in str(arg).lower() for arg in cmd):
                    p.terminate()
                    print(f"Stopped FiestaPanel (PID {p.info['pid']}).")
            except Exception:
                pass

def cmd_restart():
    cmd_stop()
    time.sleep(1)
    cmd_start()

def cmd_logs():
    if IS_LINUX and shutil.which("journalctl"):
        for svc in ("fiesta-portal", "fiestapanel"):
            try:
                res = subprocess.run(["journalctl", "-u", svc, "-f", "-n", "50"])
                if res.returncode == 0:
                    return
            except KeyboardInterrupt:
                return
            except Exception:
                pass

    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
                for l in lines[-50:]:
                    print(l, end="")
        except Exception as e:
            print("Error reading log:", e)
    else:
        print("No log file found.")

def cmd_reset_admin():
    import secrets
    import string
    alphabet = string.ascii_letters + string.digits
    new_pass = secrets.token_urlsafe(16)
    
    users = {}
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r") as f:
                users = json.load(f)
        except Exception:
            pass

    target_user = "admin"
    if isinstance(users, dict):
        for u, d in users.items():
            if isinstance(d, dict) and d.get("role") == "owner":
                target_user = u
                break

    from werkzeug.security import generate_password_hash
    p_hash = generate_password_hash(new_pass, method="scrypt")
    users[target_user] = {
        "username": target_user,
        "password_hash": p_hash,
        "role": "owner",
        "permissions": ["all"],
        "status": "active",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

    print("==================================================")
    print("  Administrator Password Reset Successfully!      ")
    print("==================================================")
    print(f"Username: {target_user}")
    print(f"Password: {new_pass}")
    print("==================================================")

def cmd_set_port(port_str, prog_name="fiestapanel"):
    try:
        p = int(port_str)
        if not (1 <= p <= 65535):
            raise ValueError()
    except Exception:
        print("Invalid port number. Must be between 1 and 65535.")
        return

    cfg = load_config()
    cfg["port"] = p
    save_config(cfg)
    print(f"HTTP Port updated to: {p}")
    print(f"Please restart FiestaPanel for changes to take effect: {prog_name} restart")

def cmd_set_host(host_str, prog_name="fiestapanel"):
    h = host_str.strip()
    if not h:
        print("Invalid host. Specify 0.0.0.0, 127.0.0.1, or a specific IP.")
        return
    cfg = load_config()
    cfg["host"] = h
    save_config(cfg)
    print(f"Bind host updated to: {h}")
    print(f"Please restart FiestaPanel for changes to take effect: {prog_name} restart")

def cmd_set_mc_path(mc_dir, prog_name="fiestapanel"):
    abs_path = os.path.abspath(mc_dir)
    os.makedirs(abs_path, exist_ok=True)
    cfg = load_config()
    cfg["server_dir"] = abs_path
    save_config(cfg)
    print(f"Minecraft Server directory updated to: {abs_path}")
    print(f"Please restart FiestaPanel for changes to take effect: {prog_name} restart")

def cmd_info():
    cfg = load_config()
    print("==================================================")
    print("            FiestaPanel System Info               ")
    print("==================================================")
    print(f"Panel Root:        {SCRIPT_DIR}")
    print(f"Operating System:  {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Python Executable: {sys.executable}")
    
    # Check Java
    j = shutil.which("java") or shutil.which("java.exe")
    if j:
        try:
            res = subprocess.run([j, "-version"], capture_output=True, text=True, timeout=2)
            out = res.stderr or res.stdout
            print(f"Java Runtime:      {out.splitlines()[0] if out else j}")
        except Exception:
            print(f"Java Runtime:      {j}")
    else:
        print("Java Runtime:      NOT FOUND in PATH")

    print(f"Web Host & Port:   {cfg.get('host', '0.0.0.0')}:{cfg.get('port', 8080)}")
    print(f"Minecraft Folder:  {cfg.get('server_dir')}")
    as_st = autostart.get_autostart_status(DATA_DIR)
    as_label = "ENABLED" if as_st.get("enabled") else "DISABLED"
    if as_st.get("details"):
        as_label += f" ({as_st['details']})"
    print(f"Auto-Start Config: {as_label}")
    print("==================================================")

def cmd_autostart(args, prog_name="fiestapanel"):
    sub = args[0].lower() if args else "status"
    if sub in ("status", "check"):
        st = autostart.get_autostart_status(DATA_DIR)
        print("==================================================")
        print("        FiestaPanel Auto-Start Status             ")
        print("==================================================")
        print(f"Platform:       {st.get('platform', platform.system())}")
        print(f"Supported:      {'YES' if st.get('supported') else 'NO'}")
        print(f"State:          {'ENABLED' if st.get('enabled') else 'DISABLED'}")
        print(f"Method:         {st.get('method')}")
        print(f"Details:        {st.get('details')}")
        print(f"Config Setting: autostart={st.get('config_value')}")
        print("==================================================")
        print(f"To change: {prog_name} autostart enable | {prog_name} autostart disable")
    elif sub in ("enable", "on", "1", "yes"):
        ok, msg = autostart.set_autostart(True, DATA_DIR)
        if ok:
            print(f"[✓] {msg}")
        else:
            print(f"[✗] {msg}")
            sys.exit(1)
    elif sub in ("disable", "off", "0", "no"):
        ok, msg = autostart.set_autostart(False, DATA_DIR)
        if ok:
            print(f"[✓] {msg}")
        else:
            print(f"[✗] {msg}")
            sys.exit(1)
    else:
        print(f"Usage: {prog_name} autostart [enable|disable|status]")
        sys.exit(1)

def main():
    prog_name = "fiestapanel"
    if sys.argv and "panelctl" in os.path.basename(sys.argv[0]):
        prog_name = "panelctl"

    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(f"Usage: {prog_name} [command] [args]")
        print("Commands:")
        print("  status              Check panel status & resource usage")
        print("  start               Start panel daemon")
        print("  stop                Stop panel daemon")
        print("  restart             Restart panel daemon")
        print("  logs                View recent panel logs")
        print("  reset-admin         Generate new admin password")
        print("  set-port <port>     Change panel HTTP port")
        print("  set-host <host>     Change panel bind host (e.g. 0.0.0.0)")
        print("  set-mc-path <path>  Change Minecraft server directory")
        print("  autostart [cmd]     Manage auto-start on boot (enable|disable|status)")
        print("  info                Display system and runtime details")
        print("  version             Display version number")
        return

    cmd = sys.argv[1].lower()
    if cmd == "status":
        cmd_status()
    elif cmd == "start":
        cmd_start()
    elif cmd == "stop":
        cmd_stop()
    elif cmd == "restart":
        cmd_restart()
    elif cmd == "logs":
        cmd_logs()
    elif cmd == "reset-admin":
        cmd_reset_admin()
    elif cmd == "set-port":
        if len(sys.argv) < 3:
            print(f"Error: Port required. e.g. {prog_name} set-port 8080")
            sys.exit(1)
        cmd_set_port(sys.argv[2], prog_name=prog_name)
    elif cmd == "set-host":
        if len(sys.argv) < 3:
            print(f"Error: Host required. e.g. {prog_name} set-host 0.0.0.0")
            sys.exit(1)
        cmd_set_host(sys.argv[2], prog_name=prog_name)
    elif cmd == "set-mc-path":
        if len(sys.argv) < 3:
            print(f"Error: Path required. e.g. {prog_name} set-mc-path /opt/minecraft")
            sys.exit(1)
        cmd_set_mc_path(sys.argv[2], prog_name=prog_name)
    elif cmd == "autostart":
        cmd_autostart(sys.argv[2:], prog_name=prog_name)
    elif cmd == "info":
        cmd_info()
    elif cmd == "version":
        print("FiestaPanel Software Suite v2.2.0")
    else:
        print(f"Unknown command: {cmd}. Run '{prog_name} help' for available commands.")

if __name__ == "__main__":
    main()
