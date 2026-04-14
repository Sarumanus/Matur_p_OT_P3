(function () {
    'use strict';

    const api = (action, params) => {
        const u = new URL('api.php', window.location.href);
        u.searchParams.set('action', action);
        if (params) {
            Object.entries(params).forEach(([k, v]) => {
                if (v !== undefined && v !== null) u.searchParams.set(k, String(v));
            });
        }
        return fetch(u.toString(), { credentials: 'same-origin' }).then((r) => {
            if (r.status === 401) {
                window.location.href = 'login.php';
                return Promise.reject(new Error('Unauthorized'));
            }
            return r.json();
        });
    };

    const elReceive = document.getElementById('log-receive');
    const elL1 = document.getElementById('log-l1l2');
    const btnStart = document.getElementById('btn-start');
    const btnStop = document.getElementById('btn-stop');
    const btnStats = document.getElementById('btn-stats');
    const btnClear = document.getElementById('btn-clear');
    const btnDebug = document.getElementById('btn-debug');
    const statusEl = document.getElementById('status');

    let receiveOffset = 0;
    let l1Offset = 0;
    let pollTimer = null;

    function shortAddr(addr, maxLen) {
        maxLen = maxLen || 16;
        if (!addr || addr.length <= maxLen) return addr;
        return addr.slice(0, 6) + '…' + addr.slice(-4);
    }

    function startPolling() {
        if (pollTimer) return;
        pollTimer = setInterval(pollLogs, 800);
    }

    function stopPolling() {
        if (pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
        }
    }

    function pollLogs() {
        api('logs', { receive_offset: receiveOffset, l1_offset: l1Offset })
            .then((data) => {
                if (!data.ok) return;
                if (data.receive && data.receive.text) {
                    elReceive.textContent += data.receive.text;
                    elReceive.scrollTop = elReceive.scrollHeight;
                }
                if (data.receive) receiveOffset = data.receive.offset;
                if (data.l1_l2 && data.l1_l2.text) {
                    elL1.textContent += data.l1_l2.text;
                    elL1.scrollTop = elL1.scrollHeight;
                }
                if (data.l1_l2) l1Offset = data.l1_l2.offset;
            })
            .catch(() => {});
    }

    function refreshStatus() {
        return api('status').then((data) => {
            if (!data.ok) return;
            const running = data.running;
            btnStart.disabled = running;
            btnStop.disabled = !running;
            statusEl.textContent = data.status_text || (running ? 'Running…' : 'Stopped.');
            if (running) {
                return api('logs', { receive_offset: 0, l1_offset: 0 }).then((logs) => {
                    if (logs.ok) {
                        elReceive.textContent = (logs.receive && logs.receive.text) || '';
                        elL1.textContent = (logs.l1_l2 && logs.l1_l2.text) || '';
                        receiveOffset = logs.receive ? logs.receive.offset : 0;
                        l1Offset = logs.l1_l2 ? logs.l1_l2.offset : 0;
                    }
                    startPolling();
                });
            }
            stopPolling();
        });
    }

    btnStart.addEventListener('click', () => {
        statusEl.textContent = 'Starting…';
        api('start')
            .then((data) => {
                if (!data.ok) {
                    let msg = data.error || 'Start failed';
                    if (data.detail) {
                        msg += '\n' + data.detail;
                    }
                    statusEl.textContent = msg;
                    return;
                }
                receiveOffset = 0;
                l1Offset = 0;
                elReceive.textContent = '';
                elL1.textContent = '';
                return refreshStatus();
            })
            .catch(() => {
                statusEl.textContent = 'Request failed';
            });
    });

    btnStop.addEventListener('click', () => {
        statusEl.textContent = 'Stopping…';
        api('stop')
            .then(() => refreshStatus())
            .then(() => {
                statusEl.textContent = 'Stopped.';
            })
            .catch(() => {
                statusEl.textContent = 'Stop request failed';
            });
    });

    btnClear.addEventListener('click', () => {
        api('clear_logs').then(() => {
            elReceive.textContent = '';
            elL1.textContent = '';
            receiveOffset = 0;
            l1Offset = 0;
        });
    });

    /* Statistics modal */
    const dlgStats = document.getElementById('dlg-stats');
    const walletFilter = document.getElementById('wallet-filter');
    const statsSummary = document.getElementById('stats-summary');
    const statsTbody = document.getElementById('stats-tbody');
    let walletOptions = [];
    let addrToLabel = {};

    function buildAddrMap() {
        addrToLabel = {};
        walletOptions.forEach((o) => {
            if (o.address) addrToLabel[o.address] = o.label;
        });
    }

    function filterRecords(records, filterAddr) {
        if (!filterAddr) return records;
        return records.filter(
            (r) => r.from_address === filterAddr || r.to_address === filterAddr
        );
    }

    function computeSummary(records, filterAddr) {
        let totalTrx = 0;
        let sent = 0;
        let received = 0;
        const bySource = {};
        records.forEach((r) => {
            const amt = parseFloat(String(r.amount_trx)) || 0;
            totalTrx += amt;
            bySource[r.from_address] = (bySource[r.from_address] || 0) + amt;
            if (filterAddr) {
                if (r.from_address === filterAddr) sent += amt;
                if (r.to_address === filterAddr) received += amt;
            }
        });
        return {
            total_transfers: records.length,
            total_trx: totalTrx,
            by_source: bySource,
            sent_from_wallet: sent,
            received_to_wallet: received,
        };
    }

    function renderStats() {
        const sel = walletFilter.value;
        const opt = walletOptions.find((o) => o.label === sel);
        const filterAddr = opt && opt.address != null ? opt.address : null;

        api('stats').then((data) => {
            if (!data.ok) return;
            const records = filterRecords(data.records || [], filterAddr);
            const summary = computeSummary(records, filterAddr);
            const lines = [
                `Total transfers: ${summary.total_transfers}`,
                `Total TRX: ${summary.total_trx.toFixed(6)}`,
            ];
            if (filterAddr) {
                lines.push(`  Sent from this wallet: ${summary.sent_from_wallet.toFixed(6)} TRX`);
                lines.push(`  Received to this wallet: ${summary.received_to_wallet.toFixed(6)} TRX`);
            } else {
                const bySrc = summary.by_source || {};
                const entries = Object.entries(bySrc).sort((a, b) => b[1] - a[1]);
                if (entries.length) {
                    lines.push('By source:');
                    entries.slice(0, 6).forEach(([addr, amt]) => {
                        const label = addrToLabel[addr] || shortAddr(addr, 22);
                        lines.push(`  ${label}: ${amt.toFixed(6)} TRX`);
                    });
                }
            }
            statsSummary.textContent = lines.join('\n');

            statsTbody.replaceChildren();
            [...records].reverse().forEach((r) => {
                const tr = document.createElement('tr');
                [r.at, shortAddr(r.from_address, 14), shortAddr(r.to_address, 14), parseFloat(String(r.amount_trx)).toFixed(6)].forEach(
                    (cell) => {
                        const td = document.createElement('td');
                        td.textContent = cell;
                        tr.appendChild(td);
                    }
                );
                statsTbody.appendChild(tr);
            });
        });
    }

    walletFilter.addEventListener('change', renderStats);

    btnStats.addEventListener('click', () => {
        api('meta').then((data) => {
            walletOptions = data.wallet_options || [{ label: 'All wallets', address: null }];
            buildAddrMap();
            walletFilter.replaceChildren();
            walletOptions.forEach((o) => {
                const opt = document.createElement('option');
                opt.value = o.label;
                opt.textContent = o.label;
                walletFilter.appendChild(opt);
            });
            renderStats();
            dlgStats.showModal();
        });
    });

    document.getElementById('stats-close').addEventListener('click', () => dlgStats.close());
    document.getElementById('stats-done').addEventListener('click', () => dlgStats.close());

    /* Debug log modal */
    const dlgDebug = document.getElementById('dlg-debug');
    const debugBody = document.getElementById('debug-body');

    btnDebug.addEventListener('click', () => {
        api('debug_tail').then((data) => {
            debugBody.textContent = data.ok ? data.text : data.error || '';
            dlgDebug.showModal();
        });
    });

    document.getElementById('debug-close').addEventListener('click', () => dlgDebug.close());
    document.getElementById('debug-done').addEventListener('click', () => dlgDebug.close());

    refreshStatus();
})();
