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


def parse_multi_file_response(text: str, default_path: str = "src/main.cpp") -> dict:
    """Turn an LLM reply into a mapping of relative paths to file content.

    The AI can signal updates to multiple files by including lines like:

        FILE: path/to/file
        <file contents>
        FILE: other/file
        <other contents>

    If no such markers are present the entire reply is assumed to be an
    update to ``default_path``.
    """
    files = {}
    current_path = None
    buffer_lines = []
    for line in text.splitlines():
        if line.startswith("FILE:"):
            # flush previous
            if current_path is not None:
                files[current_path] = "\n".join(buffer_lines).rstrip("\n")
            current_path = line[len("FILE:"):].strip()
            buffer_lines = []
        else:
            buffer_lines.append(line)
    # flush last
    if current_path is not None:
        files[current_path] = "\n".join(buffer_lines).rstrip("\n")
    if not files:
        # no markers found
        files[default_path] = text
    return files
