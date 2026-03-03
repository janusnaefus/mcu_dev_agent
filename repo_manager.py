import os
import subprocess
from pathlib import Path


def read_file(path: str) -> str:
    """Return the full content of a file, or an error string."""
    if not os.path.exists(path):
        return f"[ERROR] File does not exist: {path}"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"[ERROR] Could not read file: {e}"


def write_file(path: str, content: str) -> str:
    """Overwrite file content. Returns a status message."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return "[OK] File updated."
    except Exception as e:
        return f"[ERROR] Could not write file: {e}"


def git_diff(repo_path: str) -> str:
    """Return the git diff output as a string."""
    try:
        result = subprocess.run(
            ["git", "-C", repo_path, "diff"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return result.stdout
    except Exception as e:
        return f"[ERROR] git diff failed: {e}"


def init_git(repo_path: str) -> None:
    """Ensure repo is under git."""
    if not os.path.exists(os.path.join(repo_path, ".git")):
        subprocess.run(["git", "-C", repo_path, "init"])
        subprocess.run(["git", "-C", repo_path, "add", "."])
        subprocess.run(["git", "-C", repo_path, "commit", "-m", "Initial commit"])
