"""
utils/git_preflight.py
Runs when Save & Break is allowed to use git. Commits and pushes the
canonical folder, which is its own private repository.

The code repository is public, so nothing here touches it: the app never
commits or pushes code, notes or settings by itself. Code is released by hand.
"""

import subprocess
from pathlib import Path
from utils.paths import APP_ROOT

# Canonical directory — lives inside the main repo but is a separate git repo
CANONICAL_DIR = APP_ROOT / "canonical"


def push_canonical(message: str) -> dict:
    """
    Commits and pushes the canonical directory as its own git repo.
    The canonical dir is a separate git repo inside the main repo,
    pointed at a private repository.

    Returns a result dict with status and any warnings.
    Silent on success — warnings only surface if something goes wrong.
    """
    canonical_dir = CANONICAL_DIR
    if not canonical_dir.exists():
        return {"status": "skipped", "reason": "canonical directory not found"}

    git_dir = canonical_dir / ".git"
    if not git_dir.exists():
        return {"status": "skipped", "reason": "canonical directory not a git repo — run setup.sh to initialise"}

    try:
        # Stage all changes in canonical
        subprocess.run(
            ["git", "add", "-A"],
            cwd=canonical_dir, check=True, capture_output=True
        )

        # Commit — allow "nothing to commit" without error
        result = subprocess.run(
            ["git", "commit", "-m", message],
            cwd=canonical_dir, capture_output=True, text=True
        )
        if result.returncode != 0 and "nothing to commit" not in result.stdout + result.stderr:
            return {"status": "canonical_error", "message": result.stderr}

        # Push to origin (the private repository)
        push = subprocess.run(
            ["git", "push", "origin", "main"],
            cwd=canonical_dir, capture_output=True, text=True
        )
        if push.returncode != 0:
            return {"status": "canonical_push_failed", "message": push.stderr}

        return {"status": "canonical_pushed"}

    except Exception as e:
        return {"status": "canonical_error", "message": str(e)}


def safe_commit(repo_root: Path, message: str) -> dict:
    """Commit and push the private canonical repository, and nothing else."""
    r = push_canonical(message)
    ok = r["status"] in ("canonical_pushed", "skipped")
    return {
        "ok": ok,
        "status": r["status"],
        "message": r.get("message") or r.get("reason") or "Research data pushed to the private repository",
        "canonical": r["status"],
        "warnings": [] if ok else [f"Canonical backup warning: {r.get('message', r['status'])}"],
    }
