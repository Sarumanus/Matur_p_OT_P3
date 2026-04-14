"""
Background worker for the PHP web UI: runs bot_core.run_loop, writes logs and stats to web/data/.
Launch from project root (same as GUI). Stop via Stop in the web UI (taskkill) or normal process exit.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import traceback
from decimal import Decimal

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(SCRIPT_DIR, "web")
DATA_DIR = os.path.join(WEB_DIR, "data")

for path in (SCRIPT_DIR,):
    if path not in sys.path:
        sys.path.insert(0, path)

from bot_core import run_loop  # noqa: E402
from config import (  # noqa: E402
    LAYER_ONE_WALLETS,
    LAYER_TWO_WALLETS,
    RECEIVE_WALLETS,
)
from stats_store import StatsStore  # noqa: E402

receive_log_path = os.path.join(DATA_DIR, "receive_log.txt")
l1_l2_log_path = os.path.join(DATA_DIR, "l1_l2_log.txt")
stats_path = os.path.join(DATA_DIR, "stats.json")
meta_path = os.path.join(DATA_DIR, "meta.json")
pid_path = os.path.join(DATA_DIR, "worker.pid")
error_path = os.path.join(DATA_DIR, "last_error.txt")
_write_lock = threading.Lock()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return str(pid) in (out.stdout or "")
        except OSError:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _ensure_single_instance() -> None:
    if not os.path.isfile(pid_path):
        return
    try:
        old = int(open(pid_path, encoding="utf-8").read().strip())
    except (OSError, ValueError):
        old = -1
    if old > 0 and _pid_alive(old):
        print("Another web worker is already running (PID %s)." % old, file=sys.stderr)
        sys.exit(1)
    try:
        os.remove(pid_path)
    except OSError:
        pass


def _append_line(path: str, line: str) -> None:
    text = line.rstrip("\n") + "\n"
    with _write_lock:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
            f.flush()


def _wallet_meta() -> dict:
    options: list[dict] = [{"label": "All wallets", "address": None}]
    for i, w in enumerate(RECEIVE_WALLETS, 1):
        addr = w["address"]
        short = addr[:8] + "…" + addr[-6:] if len(addr) > 18 else addr
        options.append({"label": f"Receive {i} ({short})", "address": addr})
    for i, w in enumerate(LAYER_ONE_WALLETS, 1):
        addr = w["address"]
        short = addr[:8] + "…" + addr[-6:] if len(addr) > 18 else addr
        options.append({"label": f"LayerOne {i} ({short})", "address": addr})
    for i, w in enumerate(LAYER_TWO_WALLETS, 1):
        addr = w["address"]
        short = addr[:8] + "…" + addr[-6:] if len(addr) > 18 else addr
        options.append({"label": f"LayerTwo {i} ({short})", "address": addr})
    return {"wallet_options": options}


def _persist_stats(stats_store: StatsStore) -> None:
    records = stats_store.get_all(None)
    summary = stats_store.get_summary(None)
    by_src = summary.get("by_source") or {}
    by_src_out = {k: float(v) for k, v in by_src.items()}
    payload = {
        "records": [
            {
                "at": r.at.strftime("%Y-%m-%d %H:%M:%S"),
                "from_address": r.from_address,
                "to_address": r.to_address,
                "amount_trx": str(r.amount_trx),
            }
            for r in records
        ],
        "summary": {
            "total_transfers": summary["total_transfers"],
            "total_trx": float(summary["total_trx"]),
            "by_source": by_src_out,
        },
    }
    with _write_lock:
        with open(stats_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=0)
            f.flush()


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        os.remove(error_path)
    except OSError:
        pass
    _ensure_single_instance()

    try:
        open(receive_log_path, "w", encoding="utf-8").close()
        open(l1_l2_log_path, "w", encoding="utf-8").close()
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(_wallet_meta(), f, indent=0)
        with open(stats_path, "w", encoding="utf-8") as f:
            json.dump(
                {"records": [], "summary": {"total_transfers": 0, "total_trx": 0.0, "by_source": {}}},
                f,
                indent=0,
            )
    except OSError as e:
        print("Failed to init web data files: %s" % e, file=sys.stderr)
        sys.exit(1)

    stats_store = StatsStore()
    stop_event = threading.Event()

    def on_log(msg: str) -> None:
        _append_line(receive_log_path, msg)

    def on_l1_l2(msg: str) -> None:
        _append_line(l1_l2_log_path, msg)

    def on_transfer(from_addr: str, to_addr: str, amount: Decimal) -> None:
        stats_store.add(from_addr, to_addr, amount)
        _persist_stats(stats_store)

    with open(pid_path, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        run_loop(
            stop_event,
            on_log=on_log,
            on_transfer=on_transfer,
            on_l1_drain_log=on_l1_l2,
        )
    finally:
        try:
            os.remove(pid_path)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(error_path, "w", encoding="utf-8") as f:
                f.write(traceback.format_exc())
        except OSError:
            pass
        raise
