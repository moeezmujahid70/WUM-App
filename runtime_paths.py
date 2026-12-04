"""Runtime path resolution for development and installed WUM builds."""

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
from typing import Callable


DEFAULT_WUM_API_BASE = "https://dev-enzim.pythonanywhere.com/"


@dataclass(frozen=True)
class RuntimePaths:
    app_dir: Path
    data_dir: Path
    is_frozen_windows: bool


RUNTIME_DATA_DIRECTORIES = (
    "gmonster_config",
    "wum_config",
    "sheets",
    "logs/wum",
)

WUM_DEFAULT_FILENAMES = (
    "config.json",
    "PROMPT1.txt",
    "PROMPT2.txt",
    "EMAIL1.txt",
    "EMAIL2.txt",
    "subject.txt",
    "body.txt",
)


def resolve_runtime_paths(
    *,
    frozen: bool,
    platform_name: str,
    executable: str | Path,
    working_dir: str | Path,
    local_app_data: str | Path,
) -> RuntimePaths:
    """Use shared GMonster data for installed Windows builds only."""
    is_frozen_windows = frozen and platform_name == "win32"
    app_dir = Path(executable).resolve().parent if frozen else Path(working_dir).resolve()
    data_dir = (
        Path(local_app_data).resolve() / "GMonster" / "data"
        if is_frozen_windows
        else app_dir / "data"
    )
    return RuntimePaths(app_dir, data_dir, is_frozen_windows)


def initialize_runtime_data(data_dir: str | Path) -> None:
    """Create the shared directories WUM needs without touching user files."""
    root = Path(data_dir)
    for relative_dir in RUNTIME_DATA_DIRECTORIES:
        (root / relative_dir).mkdir(parents=True, exist_ok=True)


# Starter files that earlier builds seeded. An installed copy that still matches
# one of these was never edited by the customer, so it is replaced by the
# current default; anything else is left alone.
RETIRED_WUM_DEFAULTS = {
    "PROMPT1.txt": (
        "Write a concise, professional outreach email to [TONAME]. Return only "
        "the subject line first and the email body below it. Do not include "
        "labels, a greeting, or a signature.\n",
    ),
    "PROMPT2.txt": (
        "Reply professionally to the email below. Return only the reply body, "
        "with no subject line, greeting, signature, or emojis.\n\n"
        "THE INCOMING EMAIL SHOULD BE HERE\n",
    ),
}


def _is_retired_default(path: Path, filename: str) -> bool:
    retired = RETIRED_WUM_DEFAULTS.get(filename)
    if not retired:
        return False
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return False
    return text in retired


def initialize_wum_defaults(data_dir: str | Path, defaults_dir: str | Path) -> None:
    """Seed WUM starter files while preserving every customer-edited file."""
    source_dir = Path(defaults_dir) / "wum_config"
    target_dir = Path(data_dir) / "wum_config"
    target_dir.mkdir(parents=True, exist_ok=True)

    for filename in WUM_DEFAULT_FILENAMES:
        source = source_dir / filename
        target = target_dir / filename
        if not source.is_file():
            continue
        if not target.exists() or _is_retired_default(target, filename):
            shutil.copy2(source, target)


def resolve_wum_api_base(data_dir: str | Path) -> str:
    """Use GMonster's shared API setting, with a safe first-run fallback."""
    config_path = Path(data_dir) / "gmonster_config" / "config.json"
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        api_base = str(payload.get("config", {}).get("api", "")).strip()
    except (OSError, ValueError, TypeError):
        api_base = ""

    api_base = api_base or DEFAULT_WUM_API_BASE
    return api_base if api_base.endswith("/") else api_base + "/"


def open_sheets_folder(
    data_dir: str | Path, open_directory: Callable[[Path], None]
) -> Path:
    """Ensure the shared sheets directory exists and open it."""
    sheets_dir = Path(data_dir) / "sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    open_directory(sheets_dir)
    return sheets_dir
