"""Cross-repository smoke test for the real first-party marketplace and moved runner.

Runs when CHAVANNI_EXTENSIONS_DIR points at a chavanni-extensions checkout (core CI does this).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from chavanni_runner import config as runner_config
from chavanni_runner import instances
from chavanni_runner import marketplace as mkt
from chavanni_runner.store import RunnerStore
from chavanni_runner.supervisor import Supervisor


def _wait(predicate, timeout: float = 8.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.05)
    raise AssertionError(f"condition not met: {last!r}")


def test_real_official_marketplace_snapshots_run_in_clean_runner(tmp_path: Path, monkeypatch):
    repo_text = os.environ.get("CHAVANNI_EXTENSIONS_DIR", "").strip()
    if not repo_text:
        pytest.skip("CHAVANNI_EXTENSIONS_DIR is not set")
    repo = Path(repo_text).resolve()
    assert (repo / "chavanni-marketplace.json").is_file()
    monkeypatch.setenv(runner_config.ENV_OFFICIAL_MARKETPLACE_URL, str(repo))
    monkeypatch.setenv(runner_config.ENV_TRUST_OFFICIAL_MARKETPLACE, "1")
    store = RunnerStore(tmp_path / "home")
    mkt.refresh_official_marketplace(store)
    available = {p["id"]: p for p in mkt.list_plugins(store)}
    assert {"mail-fetcher", "corp-action-proposer", "push-cli", "converters"} <= set(available)
    installed = {}
    for pid in ("mail-fetcher", "corp-action-proposer", "push-cli", "converters"):
        rec = mkt.install_plugin(store, pid)
        assert rec["official"] and rec["trusted"]
        snap = mkt.plugin_directory(store, rec)
        assert (snap / "run.py").is_file()
        proc = subprocess.run(
            [sys.executable, str(snap / "run.py"), "--help"],
            cwd=snap,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, (pid, proc.stderr, proc.stdout)
        installed[pid] = rec

    # Execute the real converter plugin tool through the runner snapshot + working folder.
    conv = mkt.plugin_directory(store, installed["converters"])
    fixture = conv / "tests" / "fixtures" / "zerodha_tradebook_sample.csv"
    assert fixture.is_file()
    inst = instances.add_instance(
        store,
        name="Convert smoke",
        plugin_id="converters",
        chavanni_url="http://127.0.0.1:8765",
        extension_id="converters",
        token="smoke-token-value",
    )
    sup = Supervisor(store, start_thread=False, stop_grace=1.0)
    try:
        sup.start(inst["id"], arguments=["zerodha", str(fixture)])
        _wait(
            lambda: sup.status(inst["id"]).get("status") == "exited",
            timeout=15.0,
        )
        assert sup.status(inst["id"])["return_code"] == 0
        logs = sup.logs(inst["id"], lines=500)
        assert "chavanni-statement" in logs
        # A real service plugin must start its own snapshot-local command (not a globally
        # installed console script) and keep running while waiting for actions.
        for pid in ("mail-fetcher", "corp-action-proposer"):
            svc = instances.add_instance(
                store,
                name=f"Service {pid}",
                plugin_id=pid,
                chavanni_url="http://127.0.0.1:9",
                extension_id=pid,
                token="smoke-token-value",
            )
            sup.start(svc["id"])
            status = sup.status(svc["id"])
            assert status["status"] in ("running", "backoff") and status["pid"], (pid, status)
            assert "Traceback" not in sup.logs(svc["id"], lines=100)
            assert "ModuleNotFoundError" not in sup.logs(svc["id"], lines=100)
            sup.stop(svc["id"])
    finally:
        sup.close()
