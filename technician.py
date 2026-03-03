import subprocess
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
    return run_cmd(build_command, cwd=repo_path)


def upload(repo_path: str, upload_command: str = "platformio run -t upload"):
    if not Path(repo_path).exists():
        return 1, f"[ERROR] Repo path does not exist: {repo_path}"
    return run_cmd(upload_command, cwd=repo_path)
