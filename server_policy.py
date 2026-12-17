"""Read-only backend identification and panel-side release selection."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import zipfile

BOOT = re.compile(
    r"\[bootstrap\] Loading (Paper|Purpur|Folia) (\S+) .*?for Minecraft ([\w.+-]+)"
)
PLUGIN_LOADERS = {"paper", "spigot", "bukkit", "purpur"}


def _read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _boot_identity(root, jar):
    log = root / "logs" / "latest.log"
    try:
        if log.stat().st_mtime_ns < jar.stat().st_mtime_ns:
            return None
        with log.open("rb") as stream:
            header = stream.read(65536).decode("utf-8", "replace")
        for line in header.splitlines():
            if "[ServerMain/INFO]" in line:
                match = BOOT.search(line)
                if match:
                    return match.groups()
    except OSError:
        pass
    return None


@lru_cache(maxsize=16)
def _jar_version(jar, stamp):
    try:
        with zipfile.ZipFile(jar) as archive:
            if archive.getinfo("version.json").file_size <= 65536:
                data = json.loads(archive.read("version.json"))
                if isinstance(data, dict):
                    return data.get("id") or data.get("name")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, RuntimeError):
        pass
    return None


def backend_identity(server_dir):
    root = Path(server_dir)
    jar = root / "server.jar"
    metadata = root / "installed_software.json"
    meta = _read_json(metadata)
    software, version, build = (str(meta.get(k) or "") for k in ("software", "version", "build"))
    boot = _boot_identity(root, jar)
    stale = False
    if boot:
        software, build, version = boot
    elif jar.is_file():
        # During restart or log rotation an externally replaced JAR must
        # never inherit the old installer's software/build or update channel.
        try:
            stat = jar.stat()
            stale = not meta or metadata.stat().st_mtime_ns < stat.st_mtime_ns
            embedded = _jar_version(jar, (stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except OSError:
            stale, embedded = True, None
        if stale:
            software, build = "", ""
        version = embedded if isinstance(embedded, str) else ("" if stale else version)

    custom = software.lower() in {"paper", "purpur", "folia"} and bool(
        re.search(r"(?:^|[-+])(?:DEV|HEAD|CUSTOM)(?:$|[-+@.])", build, re.I)
    )
    protected = stale or custom or os.getenv("FIESTA_PROTECT_SERVER_JAR", "").lower() in {"1", "yes", "true", "on"}
    lock = os.getenv("FIESTA_MC_VERSION_LOCK", "").strip() or (version if custom else "")
    label = " ".join(filter(None, (software, version)))
    return dict(software=software or "Unknown", version=version, build=build or "Unknown",
                label=label or "Minecraft Server", custom_build=custom,
                protected=protected, version_lock=lock, identity_source="startup" if boot else ("unverified" if stale else "local"))


def replacement_error(identity, version=None, software=None):
    if identity["protected"]:
        return "Server JAR protected. Manage this build outside FiestaPanel."
    lock = identity["version_lock"]
    if lock and (version != lock or software not in {"paper", "purpur", "folia", "vanilla", "fabric", "quilt"}):
        return f"Minecraft is locked to {lock}. This operation cannot guarantee that version."
    return None


def ping_versions(identity, advertised):
    if str(advertised).lower().startswith("velocity"):
        return {"version": identity["label"], "proxy_version": advertised}
    return {"version": advertised or identity["label"], "proxy_version": None}


def compatible_plugin(release, version):
    if not version:
        return True
    games = release.get("game_versions") or release.get("gameVersions") or []
    loaders = {str(x).lower() for x in release.get("loaders", [])}
    if "gameVersions" in release:
        loaders = {str(x).lower() for x in games} & (PLUGIN_LOADERS | {"forge", "fabric", "neoforge", "quilt", "velocity"})
    return (isinstance(games, list) and version in games
            and (bool(loaders & PLUGIN_LOADERS) or ("gameVersions" in release and not loaders)))
