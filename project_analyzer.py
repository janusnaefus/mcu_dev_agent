import os
from typing import List, Dict


def scan_project(repo_path: str) -> Dict[str, List[str]]:
    """Walk the tree under ``repo_path`` and categorize file paths.

    The returned dictionary has keys:
      * ``sources``: C/C++/Arduino source files
      * ``headers``: header files
      * ``tests``: any file or path that looks like a test (contains ``test`` in
        the directory name or filename)
      * ``configs``: known config files like ``platformio.ini``
      * ``others``: everything else

    Paths are relative to ``repo_path`` and use forward slashes.
    """
    categories: Dict[str, List[str]] = {
        "sources": [],
        "headers": [],
        "tests": [],
        "configs": [],
        "others": [],
    }

    for root, dirs, files in os.walk(repo_path):
        # skip git metadata and virtual envs
        rel_root = os.path.relpath(root, repo_path)
        if rel_root.startswith(".git") or "__pycache__" in rel_root:
            continue

        for fname in files:
            rel_path = os.path.normpath(os.path.join(rel_root, fname))
            lname = fname.lower()
            if lname.endswith(('.c', '.cpp', '.cc', '.ino', '.cxx')):
                categories['sources'].append(rel_path)
            elif lname.endswith(('.h', '.hpp')):
                categories['headers'].append(rel_path)
            elif 'test' in rel_root.lower() or lname.startswith('test'):
                categories['tests'].append(rel_path)
            elif lname in ('platformio.ini', 'piofile.ini', 'board.json'):
                categories['configs'].append(rel_path)
            else:
                categories['others'].append(rel_path)

    return categories


def summarize_project(repo_path: str) -> str:
    """Return a human-readable summary of the project structure."""
    cats = scan_project(repo_path)
    lines: List[str] = []
    for k in ['sources', 'headers', 'configs', 'tests', 'others']:
        lst = cats.get(k, [])
        lines.append(f"{k.capitalize()}: {len(lst)} file(s)")
        if lst:
            for p in lst:
                lines.append(f"  - {p}")
    return "\n".join(lines)


def get_file_content(repo_path: str, rel_path: str) -> str:
    """Return the text content of a project-relative file.

    If the file does not exist, returns an error message prefixed with
    ``[ERROR]`` so callers can detect it.
    """
    path = os.path.join(repo_path, rel_path)
    if not os.path.exists(path):
        return f"[ERROR] File not found: {rel_path}"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"[ERROR] Could not read {rel_path}: {e}"


def collect_project_context(repo_path: str, max_chars_per_file: int = 2000) -> str:
    """Gather the contents of all source and header files.

    For each file discovered by :func:`scan_project`, include its relative
    path and first ``max_chars_per_file`` characters of content.  Truncation
    markers are added when necessary.
    """
    cats = scan_project(repo_path)
    sections: List[str] = []
    for key in ("sources", "headers"):
        for rel in cats.get(key, []):
            content = get_file_content(repo_path, rel)
            if content.startswith("[ERROR]"):
                continue
            if len(content) > max_chars_per_file:
                content = content[:max_chars_per_file] + "\n...[truncated]\n"
            sections.append(f"Path: {rel}\n{content}\n")
    return "\n".join(sections)
