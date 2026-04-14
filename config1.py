"""
Configuration for the TRON transfer bot.
Receive wallets: where funds arrive.
LayerOne: first hop (random from receive).
LayerTwo: mix/diversify (split by USD value from LayerOne).
"""

from decimal import Decimal

# TronGrid API key(s) for balance and broadcast (mainnet: https://api.trongrid.io)
API_KEYS = [
    "",
    "",
    "",
]

# API keys 4 & 6 for L1->L2: check L1 balance and send to LayerTwo (same flow as Receive->L1). Key 6 can also check L2 for stats.
LAYER_TWO_API_KEYS = [
    "",
    "",
]

# Receive wallets: tokens can arrive here
RECEIVE_WALLETS = [
    {"address": "", "private_key": ""},
    {"address": "", "private_key": ""},
    {"address": "", "private_key": ""},
]

# LayerOne: receive sends here (random choice)
LAYER_ONE_WALLETS = [
    {"address": "", "private_key": ""},
    {"address": "", "private_key": ""},
]

# LayerTwo: LayerOne splits and sends here (random choice per part)
LAYER_TWO_WALLETS = [
    {"address": "", "private_key": ""},
    {"address": "", "private_key": ""},
]

# Split rules (USD value at bot start TRX price): > $60 → 3 parts, > $20 → 2 parts, else 1 part
SPLIT_THRESHOLD_2_PARTS_USD = Decimal("20")
SPLIT_THRESHOLD_3_PARTS_USD = Decimal("60")

# Tuned from rate-limit test: ~1 successful req/s per key. 0.34s = ~1 req/s per key (safe margin).
CHECK_INTERVAL = 0.34
# TRON: bandwidth per simple TRX transfer (bytes). If account has free bandwidth >= this, fee = 0 (send full balance).
TRX_BANDWIDTH_PER_TRANSFER = 268
# When account has no free bandwidth, reserve this many SUN per tx (~1.1 TRX). Blockchain will burn it as fee.
FEE_SUN_WHEN_NO_BANDWIDTH = 1_100_000
# When we have free bandwidth, leave this many SUN so node validation passes. Match drainer: 0.5 TRX reserve.
DUST_SUN_WHEN_FREE_BANDWIDTH = 500_000
# Fee limit for TRX transfer tx (SUN). Matches drainer/test.py; simple transfer uses bandwidth, this caps burn.
FEE_LIMIT_SUN = 10_000_000
MIN_TRIGGER_BALANCE = Decimal("0.1")
# Minimum balance (TRX) before attempting Receive→LayerOne. The bot also requires balance > FEE_BUFFER_TRX (2 TRX in bot_core)
# so anything sendable must be > max(this, 2); keep this at 1 to only enforce the fee reserve, or raise for a higher bar.
RECEIVE_MIN_BALANCE_TO_SEND = Decimal("1")
REQUEST_TIMEOUT = 5

# Binance for TRX price at startup (no key needed)
TRX_PRICE_URL = "https://api.binance.com/api/v3/ticker/price?symbol=TRXUSDT"
