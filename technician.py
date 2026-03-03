import subprocess
import sys
from pathlib import Path


def run_cmd(cmd: str, cwd: str):
    """Run a shell command and return (exit_code, output_str)."""
    p = subprocess.Popen(
        cmd,
        cwd=cwd,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    out, _ = p.communicate()
    return p.returncode, out


def build(repo_path: str, build_command: str = "platformio run"):
    if not Path(repo_path).exists():
        return 1, f"[ERROR] Repo path does not exist: {repo_path}"
    rc, out = run_cmd(build_command, cwd=repo_path)
    if rc != 0 and ("platformio: not found" in out or "not found" in out or "No such file" in out):
        # try running platformio as a module via the active Python interpreter
        parts = build_command.split()
        # replace leading 'platformio' with 'python -m platformio'
        alt = f"{sys.executable} -m platformio"
        if len(parts) > 1:
            alt += " " + " ".join(parts[1:])
        return run_cmd(alt, cwd=repo_path)
    return rc, out


def upload(repo_path: str, upload_command: str = "platformio run -t upload"):
    if not Path(repo_path).exists():
        return 1, f"[ERROR] Repo path does not exist: {repo_path}"
    rc, out = run_cmd(upload_command, cwd=repo_path)
    if rc != 0 and ("platformio: not found" in out or "not found" in out or "No such file" in out):
        parts = upload_command.split()
        alt = f"{sys.executable} -m platformio"
        if len(parts) > 1:
            alt += " " + " ".join(parts[1:])
        return run_cmd(alt, cwd=repo_path)
    return rc, out


def test(repo_path: str, test_command: str = "platformio test"):
    """Run PlatformIO unit tests in the repository."""
    if not Path(repo_path).exists():
        return 1, f"[ERROR] Repo path does not exist: {repo_path}"
    rc, out = run_cmd(test_command, cwd=repo_path)
    if rc != 0 and ("platformio: not found" in out or "not found" in out or "No such file" in out):
        parts = test_command.split()
        alt = f"{sys.executable} -m platformio"
        if len(parts) > 1:
            alt += " " + " ".join(parts[1:])
        return run_cmd(alt, cwd=repo_path)
    return rc, out
