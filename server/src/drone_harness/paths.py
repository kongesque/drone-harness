"""Where the server keeps its files."""
from pathlib import Path


def _project_dir() -> Path:
    """server/ when run from a source checkout (holds providers.json and runtime/), else the current folder."""
    candidate = Path(__file__).resolve().parents[2]
    return candidate if (candidate / "pyproject.toml").is_file() else Path.cwd()


ROOT = _project_dir()
