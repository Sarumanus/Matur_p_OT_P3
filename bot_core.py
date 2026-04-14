"""
TRON transfer bot: Receive → random LayerOne → split by USD value → random LayerTwo(s).
TRX price fetched once at start for split thresholds.
"""

import os
import random
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable

# Detailed send debug log (file + console + callback). All lines prefixed with [TX-DBG].
TX_DEBUG_LOG = "tx_debug.log"


def _safe_stdout_line(text: str) -> None:
    """Windows consoles often use cp1252; avoid UnicodeEncodeError on arrows (→) etc."""
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        try:
            print(text.encode(enc, errors="replace").decode(enc), flush=True)
        except Exception:
            print(text.encode("ascii", errors="replace").decode("ascii"), flush=True)


def _tx_debug(msg: str, on_log: Callable[[str], None] | None = None) -> None:
    """Write to tx_debug.log, stdout, and on_log so we never lose send flow details."""
    line = f"[TX-DBG] {msg}"
    try:
        with open(TX_DEBUG_LOG, "a", encoding="utf-8") as f:
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            f.write(f"{ts} {line}\n")
            f.flush()
    except Exception:
        pass
    _safe_stdout_line(line)
    if on_log:
        try:
            on_log(line)
        except Exception:
            pass

import requests
from tronpy import Tron
from tronpy.keys import PrivateKey  # type: ignore[import-untyped]
from tronpy.providers import HTTPProvider
from tronpy.tron import Transaction

from config import (
    API_KEYS,
    CHECK_INTERVAL,
    DUST_SUN_WHEN_FREE_BANDWIDTH,
    FEE_LIMIT_SUN,
    FEE_SUN_WHEN_NO_BANDWIDTH,
    LAYER_ONE_WALLETS,
    LAYER_TWO_API_KEYS,
    LAYER_TWO_WALLETS,
    MIN_TRIGGER_BALANCE,
    RECEIVE_MIN_BALANCE_TO_SEND,
    RECEIVE_WALLETS,
    REQUEST_TIMEOUT,
    SPLIT_THRESHOLD_2_PARTS_USD,
    SPLIT_THRESHOLD_3_PARTS_USD,
    TRX_BANDWIDTH_PER_TRANSFER,
    TRX_PRICE_URL,
)


def _send_via_tronapi(
    from_addr: str,
    to_addr: str,
    amount_trx: Decimal,
    private_key_hex: str,
    api_keys: list[str],
    on_log: Callable[[str], None] | None,
) -> bool:
    """Try sending TRX using tronapi (Tron + private_key + trx.send_transaction). Returns True if sent, False otherwise."""
    _tx_debug("tronapi: importing Tron...", on_log)
    try:
        from tronapi import Tron  # noqa: PLC0415
    except ImportError as e:
        _tx_debug(f"tronapi: ImportError {e}", on_log)
        return False
    keys = [k for k in api_keys if k and k != "your_trongrid_api_key_here"] or [""]
    base = "https://api.trongrid.io"
    _tx_debug(f"tronapi: {len(keys)} key(s), to={to_addr[:12]}... amount_trx={amount_trx}", on_log)
    for ki, api_key in enumerate(keys):
        try:
            _tx_debug(f"tronapi attempt {ki}: building Tron client...", on_log)
            full_node = f"{base}?api_key={api_key}" if api_key else base
            solidity_node = full_node
            event_server = full_node
            tron = Tron(
                full_node=full_node,
                solidity_node=solidity_node,
                event_server=event_server,
            )
            tron.private_key = private_key_hex.strip()
            tron.default_address = tron.address.from_private_key(tron.private_key)
            amount_float = float(amount_trx)
            _tx_debug(f"tronapi attempt {ki}: send_transaction(to={to_addr[:12]}..., amount={amount_float})...", on_log)
            result = tron.trx.send_transaction(to_addr, amount_float)
            _tx_debug(f"tronapi attempt {ki}: result={result!r}" if result else f"tronapi attempt {ki}: result is None/empty", on_log)
            if result and (result.get("result") is True or result.get("txid") or result.get("txID")):
                if on_log:
                    txid = result.get("txid") or result.get("txID")
                    if txid:
                        on_log(f"[BROADCAST] txid: {txid}")
                return True
        except Exception as e:
            _tx_debug(f"tronapi attempt {ki} exception: {type(e).__name__}: {str(e)[:300]}", on_log)
            _tx_debug(traceback.format_exc(), on_log)
            if on_log:
                on_log(f"[tronapi] {type(e).__name__}: {str(e)[:120]}")
    _tx_debug("tronapi: all attempts failed", on_log)
    return False


def fetch_trx_price_usd() -> Decimal:
    """Fetch TRX/USDT price once (e.g. from Binance). Used for split thresholds."""
    try:
        r = requests.get(TRX_PRICE_URL, timeout=10)
        if r.status_code == 200:
            data = r.json()
            return Decimal(data.get("price", "0"))
    except Exception:
        pass
    return Decimal("0")


class APIRotationManager:
    """One request per call, then rotate to next API key (~1 req/s per key with 0.34s interval)."""

    def __init__(self, api_keys: list[str]) -> None:
        if not api_keys or api_keys == ["your_trongrid_api_key_here"]:
            api_keys = [""]
        self.api_endpoints = [
            f"https://api.trongrid.io/v1/accounts/{{address}}?api_key={key}" if key else "https://api.trongrid.io/v1/accounts/{address}"
            for key in api_keys
        ]
        self.api_queue = deque(self.api_endpoints)

    def get_balance_once(self, address: str) -> Decimal:
        """Single balance request with current key, then rotate. Use for polling (one check per CHECK_INTERVAL)."""
        url = self.api_queue[0]
        try:
            resp = requests.get(url.format(address=address), timeout=REQUEST_TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("data") and len(data["data"]) > 0:
                    balance = data["data"][0].get("balance", 0)
                    self.api_queue.rotate(-1)
                    return Decimal(balance) / Decimal(1_000_000)
        except Exception:
            pass
        self.api_queue.rotate(-1)
        return Decimal("0")

    def get_balance(self, address: str) -> Decimal:
        """Try all keys (for send flows that need a balance)."""
        for _ in range(len(self.api_endpoints)):
            url = self.api_queue[0]
            try:
                resp = requests.get(url.format(address=address), timeout=REQUEST_TIMEOUT)
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("data") and len(data["data"]) > 0:
                        balance = data["data"][0].get("balance", 0)
                        self.api_queue.rotate(-1)
                        return Decimal(balance) / Decimal(1_000_000)
            except Exception:
                pass
            self.api_queue.rotate(-1)
        return Decimal("0")

    def _base_url(self) -> str:
        url = self.api_queue[0]
        return url.split("/accounts/")[0].split("?")[0]

    def _wallet_base_url(self) -> str:
        """Wallet API is at root (e.g. api.trongrid.io), not under /v1. See TronGrid docs."""
        base = self._base_url()
        if base.endswith("/v1"):
            return base[:-3]
        return base

    def _api_key_suffix(self) -> str:
        """Query string with API key for POST requests (TronGrid requires it)."""
        url = self.api_queue[0]
        if "api_key=" in url:
            key = url.split("api_key=")[-1].strip()
            return f"?api_key={key}"
        return ""

    def get_account_net(self, address: str) -> int | None:
        """Free bandwidth available (freeNetLimit - freeNetUsed). None if API fails. Used to send full balance when fee=0."""
        base = self._wallet_base_url()
        suffix = self._api_key_suffix()
        url = f"{base}/wallet/getaccountnet{suffix}"
        try:
            resp = requests.post(url, json={"address": address, "visible": True}, timeout=REQUEST_TIMEOUT)
            if resp.status_code != 200:
                return None
            data = resp.json()
            if "Error" in data or "error" in data:
                return None
            used = int(data.get("freeNetUsed", 0))
            limit = int(data.get("freeNetLimit", 0))
            return max(0, limit - used)
        except Exception:
            return None

    def create_and_broadcast_drainer_style(
        self,
        from_address: str,
        to_address: str,
        amount_sun: int,
        key: PrivateKey,
        on_log: Callable[[str], None] | None = None,
    ) -> bool:
        """Create → sign → broadcast (wallet API at /wallet/..., not /v1/accounts/...)."""
        base_wallet = "https://api.trongrid.io"
        for endpoint in self.api_endpoints:
            try:
                suffix = ""
                if "api_key=" in endpoint:
                    key_part = endpoint.split("api_key=")[-1].strip()
                    suffix = f"?api_key={key_part}"
                create_url = f"{base_wallet}/wallet/createtransaction{suffix}"
                broadcast_url = f"{base_wallet}/wallet/broadcasttransaction{suffix}"
                payload = {
                    "owner_address": from_address,
                    "to_address": to_address,
                    "amount": amount_sun,
                    "visible": True,
                }
                response = requests.post(create_url, json=payload, timeout=REQUEST_TIMEOUT)
                if response.status_code != 200:
                    continue
                txn = response.json()
                if txn.get("Error") or txn.get("error"):
                    continue
                sign_tx_fn = getattr(key, "sign_tx", None)
                if callable(sign_tx_fn):
                    signed_txn = sign_tx_fn(txn)
                else:
                    signed_txn = _sign_txn_with_key(txn, key)
                broadcast_response = requests.post(broadcast_url, json=signed_txn, timeout=REQUEST_TIMEOUT)
                if broadcast_response.status_code == 200:
                    try:
                        br = broadcast_response.json()
                    except Exception:
                        continue
                    if br.get("result") is not True:
                        continue
                    if on_log:
                        txid = br.get("txid") or br.get("txID")
                        if txid:
                            on_log(f"[BROADCAST] txid: {txid}")
                    return True
            except Exception:
                continue
        return False


def _sign_txn_with_key(txn_dict: dict, key: PrivateKey) -> dict:
    """Sign TronGrid createtransaction response with tronpy; preserve visible/raw_data_hex for broadcast."""
    txn_dict = dict(txn_dict)
    if "txID" not in txn_dict and "txid" in txn_dict:
        txn_dict["txID"] = txn_dict.pop("txid")
    txn_dict.setdefault("signature", [])
    txn_dict.setdefault("permission", None)
    visible = txn_dict.get("visible")
    raw_data_hex = txn_dict.get("raw_data_hex")
    tx = Transaction.from_json(txn_dict, client=None)
    tx.sign(key)
    out = tx.to_json()
    if visible is not None:
        out["visible"] = visible
    if raw_data_hex is not None:
        out["raw_data_hex"] = raw_data_hex
    return out


def _broadcast_via_tronpy(
    from_addr: str,
    to_addr: str,
    amount_sun: int,
    key: PrivateKey,
    api_keys: list[str],
    on_log: Callable[[str], None] | None = None,
) -> bool:
    """Create, sign, and broadcast a TRX transfer using TronPy's native flow (drainer/test.py style)."""
    keys = [k for k in api_keys if k and k != "your_trongrid_api_key_here"] or [""]
    _tx_debug(f"TronPy: {len(keys)} key(s), from={from_addr[:12]}... to={to_addr[:12]}... amount_sun={amount_sun}", on_log)
    for ki, api_key in enumerate(keys):
        try:
            _tx_debug(f"TronPy attempt {ki}: building client...", on_log)
            provider = HTTPProvider(api_key=api_key) if api_key else HTTPProvider()
            client = Tron(provider)
            _tx_debug(f"TronPy attempt {ki}: transfer→fee_limit→build→sign...", on_log)
            txn = (
                client.trx.transfer(from_addr, to_addr, amount_sun)
                .fee_limit(FEE_LIMIT_SUN)
                .build()
                .sign(key)
            )
            _tx_debug(f"TronPy attempt {ki}: broadcasting...", on_log)
            ret = txn.broadcast()
            txid = getattr(ret, "txid", None) or (ret.get("txid") if isinstance(ret, dict) else None) or getattr(txn, "txid", None)
            if on_log and txid:
                on_log(f"[BROADCAST] txid: {txid}")
            return True
        except Exception as e:
            _tx_debug(f"TronPy attempt {ki} exception: {type(e).__name__}: {str(e)[:300]}", on_log)
            _tx_debug(traceback.format_exc(), on_log)
            if on_log:
                on_log(f"[TX ERROR] {type(e).__name__}: {str(e)[:250]}")
    _tx_debug("TronPy: all attempts failed", on_log)
    return False


# Reserve TRX on sender for tx fee (node checks balance >= amount + fee). 2 TRX safe when no free bandwidth.
FEE_BUFFER_TRX = Decimal("2")


def _broadcast_via_hex_style(
    from_addr: str,
    to_addr: str,
    amount_sun: int,
    key: PrivateKey,
    api_keys: list[str],
    on_log: Callable[[str], None] | None = None,
) -> bool:
    """Tronapi-style: createtransaction with hex addresses (no visible), then sign and broadcast. Uses API key in URL."""
    _tx_debug("hex-style: converting addresses to hex...", on_log)
    try:
        hex_from = Tron.to_hex_address(from_addr)
        hex_to = Tron.to_hex_address(to_addr)
        _tx_debug(f"hex-style: hex_from={hex_from[:20]}... hex_to={hex_to[:20]}...", on_log)
    except Exception as e:
        _tx_debug(f"hex-style: to_hex_address failed: {type(e).__name__}: {e}", on_log)
        _tx_debug(traceback.format_exc(), on_log)
        return False
    base = "https://api.trongrid.io"
    keys = [k for k in api_keys if k and k != "your_trongrid_api_key_here"] or [""]
    _tx_debug(f"hex-style: {len(keys)} key(s), amount_sun={amount_sun}", on_log)
    for ki, api_key in enumerate(keys):
        try:
            suffix = f"?api_key={api_key}" if api_key else ""
            create_url = f"{base}/wallet/createtransaction{suffix}"
            broadcast_url = f"{base}/wallet/broadcasttransaction{suffix}"
            payload = {
                "owner_address": hex_from,
                "to_address": hex_to,
                "amount": amount_sun,
            }
            _tx_debug(f"hex-style attempt {ki}: POST createtransaction...", on_log)
            resp = requests.post(create_url, json=payload, timeout=REQUEST_TIMEOUT)
            _tx_debug(f"hex-style attempt {ki}: create status={resp.status_code} body={resp.text[:250]}", on_log)
            if resp.status_code != 200:
                continue
            txn = resp.json()
            if txn.get("Error") or txn.get("error"):
                _tx_debug(f"hex-style attempt {ki}: create API error: {txn.get('Error') or txn.get('error')}", on_log)
                continue
            if "txID" not in txn and "txid" not in txn:
                _tx_debug(f"hex-style attempt {ki}: create response has no txID/txid", on_log)
                continue
            _tx_debug(f"hex-style attempt {ki}: signing and broadcasting...", on_log)
            signed = _sign_txn_with_key(txn, key)
            br = requests.post(broadcast_url, json=signed, timeout=REQUEST_TIMEOUT)
            _tx_debug(f"hex-style attempt {ki}: broadcast status={br.status_code} body={br.text[:250]}", on_log)
            if br.status_code != 200:
                continue
            data = br.json()
            if data.get("result") is not True:
                _tx_debug(f"hex-style attempt {ki}: broadcast result not True: {data}", on_log)
                continue
            if on_log:
                txid = data.get("txid") or data.get("txID")
                if txid:
                    on_log(f"[BROADCAST] txid: {txid}")
            return True
        except Exception as e:
            _tx_debug(f"hex-style attempt {ki} exception: {type(e).__name__}: {str(e)[:200]}", on_log)
            _tx_debug(traceback.format_exc(), on_log)
            continue
    _tx_debug("hex-style: all attempts failed", on_log)
    return False


def _log_tx(on_log: Callable[[str], None] | None, msg: str) -> None:
    """Log send step to callback and to stdout (so it's visible even if GUI queue drops it)."""
    if on_log:
        on_log(msg)
    _safe_stdout_line(msg)


def send_all_trx(
    api: APIRotationManager,
    key: PrivateKey,
    to_address: str,
    balance_from_poll: Decimal | None = None,
    on_log: Callable[[str], None] | None = None,
    on_transfer: Callable[[str, str, Decimal], None] | None = None,
    private_key_hex: str | None = None,
) -> bool:
    """Send TRX: try tronapi first if private_key_hex given; else drainer-style create → sign → broadcast."""
    addr = key.public_key.to_base58check_address()
    _tx_debug(f"ENTER send_all_trx from={addr} to={to_address} balance_from_poll={balance_from_poll}", on_log)
    try:
        if balance_from_poll is not None and balance_from_poll > 0:
            balance = balance_from_poll
            _tx_debug(f"using balance_from_poll: {balance}", on_log)
        else:
            balance = api.get_balance(addr)
            _tx_debug(f"get_balance returned: {balance}", on_log)
    except Exception as e:
        _tx_debug(f"exception getting balance: {type(e).__name__}: {e}", on_log)
        _tx_debug(traceback.format_exc(), on_log)
        return False
    if on_log:
        on_log(f"[CHECK] Balance: {balance:.6f} TRX")
    if balance <= FEE_BUFFER_TRX:
        _tx_debug(f"EXIT early: balance {balance} <= FEE_BUFFER_TRX {FEE_BUFFER_TRX}", on_log)
        return False
    amount_trx = balance - FEE_BUFFER_TRX
    amount_sun = int(amount_trx * 1_000_000)
    if amount_sun <= 0:
        _tx_debug(f"EXIT early: amount_sun={amount_sun} <= 0", on_log)
        return False
    _tx_debug(f"amount_trx={amount_trx} amount_sun={amount_sun} FEE_BUFFER_TRX={FEE_BUFFER_TRX}", on_log)

    # 1) Try TronPy native (client.trx.transfer with API key) — most reliable
    _tx_debug("step 1: trying TronPy (transfer→build→sign→broadcast)", on_log)
    if _broadcast_via_tronpy(addr, to_address, amount_sun, key, API_KEYS, on_log):
        _tx_debug("TronPy SUCCESS", on_log)
        if on_log:
            on_log(f"[TX SENT] {amount_trx:.6f} TRX → {to_address}")
        if on_transfer:
            on_transfer(addr, to_address, amount_trx)
        return True
    _tx_debug("step 1 failed: TronPy; trying tronapi", on_log)

    # 2) Try tronapi (Tron + private_key + send_transaction)
    if private_key_hex:
        _tx_debug("step 2: trying tronapi (private_key_hex present)", on_log)
        if _send_via_tronapi(addr, to_address, amount_trx, private_key_hex, API_KEYS, on_log):
            _tx_debug("tronapi SUCCESS", on_log)
            if on_log:
                on_log(f"[TX SENT] {amount_trx:.6f} TRX → {to_address}")
            if on_transfer:
                on_transfer(addr, to_address, amount_trx)
            return True
        _tx_debug("step 2 failed: tronapi; trying hex-style", on_log)
    else:
        _tx_debug("step 2 skip: no private_key_hex", on_log)

    # 3) Tronapi-style: createtransaction with hex addresses (no visible), API key in URL
    _tx_debug("step 3: trying hex-style create (hex addresses, no visible)", on_log)
    if _broadcast_via_hex_style(addr, to_address, amount_sun, key, API_KEYS, on_log):
        _tx_debug("hex-style SUCCESS", on_log)
        if on_log:
            on_log(f"[TX SENT] {amount_trx:.6f} TRX → {to_address}")
        if on_transfer:
            on_transfer(addr, to_address, amount_trx)
        return True
    _tx_debug("step 3 failed: hex-style; trying drainer-style", on_log)

    # 4) Drainer-style: raw create → sign → broadcast (wallet API at /wallet/..., not /v1/accounts/...)
    _tx_debug("step 4: trying drainer-style (base58 visible=True)", on_log)
    last_error: str | None = None
    base_wallet = "https://api.trongrid.io"
    try:
        for idx, api_url in enumerate(api.api_endpoints):
            try:
                # Build wallet URL from endpoint: .../v1/accounts/{address}?api_key=key → .../wallet/createtransaction?api_key=key
                suffix = ""
                if "api_key=" in api_url:
                    key_part = api_url.split("api_key=")[-1].strip()
                    suffix = f"?api_key={key_part}"
                create_url = f"{base_wallet}/wallet/createtransaction{suffix}"
                broadcast_url = f"{base_wallet}/wallet/broadcasttransaction{suffix}"
                _tx_debug(f"drainer attempt {idx}: create_url={create_url[:60]}...", on_log)
                payload = {
                    "owner_address": addr,
                    "to_address": to_address,
                    "amount": amount_sun,
                    "visible": True,
                }
                response = requests.post(create_url, json=payload, timeout=REQUEST_TIMEOUT)
                _tx_debug(f"drainer create response: status={response.status_code} body={response.text[:300]}", on_log)
                if response.status_code != 200:
                    last_error = f"CREATE HTTP {response.status_code}"
                    continue
                txn = response.json()
                if txn.get("Error") or txn.get("error"):
                    last_error = str(txn.get("Error") or txn.get("error"))[:200]
                    _tx_debug(f"drainer create API error: {last_error}", on_log)
                    continue
                sign_tx_fn = getattr(key, "sign_tx", None)
                if callable(sign_tx_fn):
                    signed_txn = sign_tx_fn(txn)
                else:
                    signed_txn = _sign_txn_with_key(txn, key)
                _tx_debug("drainer signed; broadcasting...", on_log)
                broadcast_response = requests.post(broadcast_url, json=signed_txn, timeout=REQUEST_TIMEOUT)
                _tx_debug(f"drainer broadcast response: status={broadcast_response.status_code} body={broadcast_response.text[:300]}", on_log)
                if broadcast_response.status_code == 200:
                    try:
                        br = broadcast_response.json()
                        if br.get("result") is not True:
                            last_error = br.get("message") or br.get("code") or str(br)[:150]
                            _tx_debug(f"drainer broadcast result not True: {last_error}", on_log)
                            continue
                    except Exception:
                        pass
                    _tx_debug("drainer SUCCESS", on_log)
                    if on_log:
                        on_log(f"[TX SENT] {(balance - FEE_BUFFER_TRX):.6f} TRX → {to_address}")
                    if on_transfer:
                        on_transfer(addr, to_address, balance - FEE_BUFFER_TRX)
                    return True
                last_error = f"BROADCAST HTTP {broadcast_response.status_code}"
            except Exception as e:
                last_error = f"{type(e).__name__}: {str(e)[:100]}"
                _tx_debug(f"drainer exception: {last_error}", on_log)
                _tx_debug(traceback.format_exc(), on_log)
                continue
    except Exception as e:
        _tx_debug(f"EXIT exception: {type(e).__name__}: {e}", on_log)
        _tx_debug(traceback.format_exc(), on_log)
        _log_tx(on_log, f"[TX FAILED] {str(e)[:200]}")
        return False
    msg = "[TX FAILED] All methods failed (TronPy + tronapi + hex-style + drainer)" + (f" — {last_error}" if last_error else "")
    _tx_debug(f"EXIT all failed: {msg}", on_log)
    _log_tx(on_log, msg)
    return False


def send_amount_trx(
    api: APIRotationManager,
    key: PrivateKey,
    to_address: str,
    amount_trx: Decimal,
    on_log: Callable[[str], None] | None = None,
    on_transfer: Callable[[str, str, Decimal], None] | None = None,
) -> bool:
    """Send a fixed amount of TRX (for LayerOne → LayerTwo splits). Try TronPy first, then drainer-style."""
    if amount_trx <= Decimal("0"):
        return False
    amount_sun = int(amount_trx * 1_000_000)
    addr = key.public_key.to_base58check_address()

    if _broadcast_via_tronpy(addr, to_address, amount_sun, key, API_KEYS, on_log):
        if on_log:
            on_log(f"[TX SENT] {amount_trx:.6f} TRX → {to_address}")
        if on_transfer:
            on_transfer(addr, to_address, amount_trx)
        return True
    if api.create_and_broadcast_drainer_style(addr, to_address, amount_sun, key, on_log=on_log):
        if on_log:
            on_log(f"[TX SENT] {amount_trx:.6f} TRX → {to_address}")
        if on_transfer:
            on_transfer(addr, to_address, amount_trx)
        return True
    if on_log:
        on_log(f"[TX FAILED] {amount_trx:.6f} TRX → {to_address}")
    return False


def _do_layer_one_to_layer_two(
    api: APIRotationManager,
    key: PrivateKey,
    addr: str,
    trx_price: Decimal,
    layer_two_addrs: list[str],
    on_log: Callable[[str], None],
    on_transfer: Callable[[str, str, Decimal], None],
    balance_override: Decimal | None = None,
) -> None:
    """Split balance from one LayerOne wallet to random LayerTwo(s). Fee: use free bandwidth or reserve per tx.
    If balance_override is set (e.g. from drain process), use it instead of re-fetching (avoids stale 0)."""
    balance = balance_override if balance_override is not None else api.get_balance(addr)
    if balance <= MIN_TRIGGER_BALANCE:
        return
    balance_sun = int(balance * 1_000_000)
    value_usd = balance * trx_price

    if value_usd > SPLIT_THRESHOLD_3_PARTS_USD and len(layer_two_addrs) >= 3:
        parts = 3
    elif value_usd > SPLIT_THRESHOLD_2_PARTS_USD and len(layer_two_addrs) >= 2:
        parts = 2
    else:
        parts = 1

    free_bw = api.get_account_net(addr)
    if free_bw is not None and free_bw >= TRX_BANDWIDTH_PER_TRANSFER * parts:
        reserve_sun = DUST_SUN_WHEN_FREE_BANDWIDTH
    else:
        reserve_sun = parts * FEE_SUN_WHEN_NO_BANDWIDTH
    # Node requires balance >= amount + fee; leave at least FEE_BUFFER_TRX (2 TRX) so validation passes
    min_reserve_sun = int(FEE_BUFFER_TRX * 1_000_000)
    reserve_sun = max(reserve_sun, min_reserve_sun)

    sendable_sun = balance_sun - reserve_sun
    if sendable_sun <= 0:
        return

    part_sun = sendable_sun // parts
    if part_sun <= 0:
        return

    targets = random.sample(layer_two_addrs, min(parts, len(layer_two_addrs)))
    on_log(f"[L1→L2] {addr[:10]}… Value ${value_usd:.2f} → {len(targets)} part(s), reserve {reserve_sun / 1_000_000:.2f} TRX")
    for i, to_addr in enumerate(targets):
        amt_sun = sendable_sun - part_sun * (len(targets) - 1) if i == len(targets) - 1 else part_sun
        if amt_sun > 0:
            send_amount_trx(api, key, to_addr, Decimal(amt_sun) / Decimal(1_000_000), on_log=on_log, on_transfer=on_transfer)


def run_loop(
    stop_event: threading.Event,
    on_log: Callable[[str], None],
    on_transfer: Callable[[str, str, Decimal], None],
    on_l1_drain_log: Callable[[str], None] | None = None,
) -> None:
    """One check every CHECK_INTERVAL. Only monitor Receive wallets; when balance exceeds max(RECEIVE_MIN_BALANCE_TO_SEND, FEE_BUFFER_TRX), send to random LayerOne and trigger L1->L2 drain."""
    api = APIRotationManager(API_KEYS)

    trx_price = fetch_trx_price_usd()
    if trx_price <= 0:
        on_log("[WARN] Could not fetch TRX price; split thresholds will use 0 (no split).")
    else:
        on_log(f"[PRICE] TRX = ${trx_price:.6f} (fixed for this session)")

    receive_keys = [PrivateKey(bytes.fromhex(w["private_key"])) for w in RECEIVE_WALLETS]
    receive_addrs = [k.public_key.to_base58check_address() for k in receive_keys]
    layer_one_addrs = [w["address"] for w in LAYER_ONE_WALLETS]

    on_log(f"[START] Receive: {len(receive_addrs)} | LayerOne: {len(layer_one_addrs)} | LayerTwo: {len(LAYER_TWO_WALLETS)}")
    recv_threshold = max(RECEIVE_MIN_BALANCE_TO_SEND, FEE_BUFFER_TRX)
    on_log(
        f"[POLL] {CHECK_INTERVAL}s per check; only send Receive→L1 when balance > {recv_threshold} TRX "
        f"(config min {RECEIVE_MIN_BALANCE_TO_SEND}, fee reserve {FEE_BUFFER_TRX})"
    )
    on_log(f"[DEBUG] Send flow log file: {os.path.abspath(TX_DEBUG_LOG)} (use 'Open debug log' for full trace)")

    step = 0
    script_dir = os.path.dirname(os.path.abspath(__file__))
    drain_log_dir = os.path.join(script_dir, "drain_l1_logs")
    try:
        os.makedirs(drain_log_dir, exist_ok=True)
    except Exception:
        drain_log_dir = None

    while not stop_event.is_set():
        tick_start = time.time()

        # Rotate through Receive wallets; must exceed fee reserve + configured min so send_all_trx has amount > 0
        recv_idx = step % len(receive_addrs)
        addr = receive_addrs[recv_idx]
        key = receive_keys[recv_idx]
        balance = api.get_balance_once(addr)
        on_log(f"[RECV {recv_idx + 1}] {addr[:10]}… Balance: {balance:.6f} TRX")
        if balance > recv_threshold:
            try:
                to_addr = random.choice(layer_one_addrs)
                l1_idx = layer_one_addrs.index(to_addr)
                on_log(f"[RECV→L1] Sending to {to_addr[:10]}…")
                priv_hex = RECEIVE_WALLETS[recv_idx].get("private_key")
                if send_all_trx(
                    api, key, to_addr, balance,
                    on_log=on_log, on_transfer=on_transfer, private_key_hex=priv_hex
                ):
                    # Run L1->L2 drain: in-thread (GUI) or subprocess (CLI)
                    if on_l1_drain_log is not None:
                        # Same process: run drain in a thread and send logs to second panel
                        def run_drain() -> None:
                            run_l1_drain_process(l1_idx, log_path=None, on_log_callback=on_l1_drain_log)
                        t = threading.Thread(target=run_drain, daemon=True)
                        t.start()
                        on_log(f"[SPAWN] L1 {l1_idx + 1} drain started (L1->L2 log in second panel)")
                    else:
                        # No callback: spawn subprocess and forward stdout to main log (CLI)
                        log_file = os.path.join(drain_log_dir, f"l1_{l1_idx}.log") if drain_log_dir else None
                        cmd = [sys.executable, os.path.join(script_dir, "bot_core.py"), "drain_l1", str(l1_idx)]
                        if log_file:
                            cmd.append(log_file)
                        try:
                            kwargs = {
                                "cwd": script_dir,
                                "stdin": subprocess.DEVNULL,
                                "stdout": subprocess.PIPE,
                                "stderr": subprocess.STDOUT,
                                "bufsize": 1,
                                "universal_newlines": True,
                            }
                            if sys.platform == "win32":
                                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                            proc = subprocess.Popen(cmd, **kwargs)

                            def forward_drain_output() -> None:
                                if proc.stdout:
                                    for line in proc.stdout:
                                        line = (line or "").strip()
                                        if line:
                                            on_log(line)
                                    proc.wait()

                            threading.Thread(target=forward_drain_output, daemon=True).start()
                            on_log(f"[SPAWN] L1 {l1_idx + 1} drain process started (L1->L2 output below)")
                        except Exception as e:
                            on_log(f"[WARN] Could not spawn L1 drain process: {e}")
            except Exception as e:
                on_log(f"[ERROR] Receive {recv_idx + 1}: {str(e)[:200]}")

        step += 1
        elapsed = time.time() - tick_start
        if elapsed < CHECK_INTERVAL and not stop_event.is_set():
            deadline = time.time() + (CHECK_INTERVAL - elapsed)
            while time.time() < deadline and not stop_event.is_set():
                time.sleep(0.05)

    on_log("[STOP] Bot stopped.")


def run_l1_drain_process(
    l1_idx: int,
    log_path: str | None = None,
    on_log_callback: Callable[[str], None] | None = None,
) -> None:
    """Drain LayerOne wallet at l1_idx to LayerTwo until balance below threshold.
    When on_log_callback is set (GUI), log there only (no print). Otherwise print to stdout with ASCII-safe encoding and optionally write to log_path (CLI/subprocess).
    Uses LAYER_TWO_API_KEYS (4 & 6) for balance check and send."""
    api = APIRotationManager(LAYER_TWO_API_KEYS)
    trx_price = fetch_trx_price_usd()
    if trx_price <= 0:
        trx_price = Decimal("0.28")
    layer_one_keys = [PrivateKey(bytes.fromhex(w["private_key"])) for w in LAYER_ONE_WALLETS]
    layer_one_addrs = [w["address"] for w in LAYER_ONE_WALLETS]
    layer_two_addrs = [w["address"] for w in LAYER_TWO_WALLETS]
    if l1_idx < 0 or l1_idx >= len(layer_one_addrs):
        return
    key = layer_one_keys[l1_idx]
    addr = layer_one_addrs[l1_idx]
    drain_l1_idx = l1_idx

    def log(msg: str) -> None:
        line = f"[L1{drain_l1_idx + 1}->L2] {msg}"
        if on_log_callback is not None:
            on_log_callback(line)
        else:
            # Subprocess/CLI: stdout may be cp1252 on Windows; use ASCII-safe output
            safe = line.encode("ascii", "replace").decode("ascii")
            print(safe, flush=True)
        if log_path:
            try:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                    f.flush()
            except Exception:
                pass

    max_rounds = 200
    rounds_with_no_balance = 0
    wait_for_confirm_rounds = 60  # ~20s; Receive→L1 tx usually confirms in a few seconds
    had_balance_once = False
    # Treat as "drained" when balance is at or below reserve (nothing left to send)
    reserve_done = FEE_BUFFER_TRX + Decimal("0.5")
    for _ in range(max_rounds):
        balance = api.get_balance_once(addr)
        if balance > MIN_TRIGGER_BALANCE and not (had_balance_once and balance <= reserve_done):
            rounds_with_no_balance = 0
            had_balance_once = True
            try:
                _do_layer_one_to_layer_two(
                    api, key, addr, trx_price, layer_two_addrs, log, lambda _f, _t, _a: None,
                    balance_override=balance,
                )
            except Exception as e:
                log(f"Error: {e}")
        else:
            rounds_with_no_balance += 1
            if had_balance_once:
                # We already sent to L2; remaining is dust/reserve, done
                log(f"Balance {balance:.6f} TRX (reserve/dust), done.")
                return
            if rounds_with_no_balance == 1:
                log(f"Balance {balance:.6f} TRX, waiting for Receive->L1 tx to confirm...")
            if rounds_with_no_balance >= wait_for_confirm_rounds:
                log(f"Balance still <={MIN_TRIGGER_BALANCE} after {wait_for_confirm_rounds} rounds, exiting.")
                return
        time.sleep(CHECK_INTERVAL)
    log("Max rounds reached, exiting.")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "drain_l1":
        l1_idx = int(sys.argv[2])
        log_path = sys.argv[3] if len(sys.argv) > 3 else None
        run_l1_drain_process(l1_idx, log_path)
        sys.exit(0)
