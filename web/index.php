<?php
declare(strict_types=1);

require_once __DIR__ . '/auth.inc.php';

require_login();
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TRON Transfer Bot</title>
    <link rel="stylesheet" href="styles.css">
</head>
<body>
    <div class="app">
        <header class="toolbar">
            <div class="toolbar-buttons">
                <button type="button" id="btn-start" class="btn primary">Start</button>
                <button type="button" id="btn-stop" class="btn" disabled>Stop</button>
                <button type="button" id="btn-stats" class="btn">Statistics</button>
                <button type="button" id="btn-clear" class="btn">Clear logs</button>
                <button type="button" id="btn-debug" class="btn">Open debug log</button>
                <a href="logout.php" class="btn link">Log out</a>
            </div>
            <p id="status" class="status">Ready. Click Start to begin.</p>
        </header>

        <div class="logs-split">
            <section class="log-panel">
                <h2 class="log-title">Receive → Layer One</h2>
                <pre id="log-receive" class="log-text" aria-label="Receive to Layer One log"></pre>
            </section>
            <section class="log-panel">
                <h2 class="log-title">Layer One → Layer Two</h2>
                <pre id="log-l1l2" class="log-text" aria-label="Layer One to Layer Two log"></pre>
            </section>
        </div>
    </div>

    <dialog id="dlg-stats" class="modal">
        <div class="modal-inner">
            <header class="modal-head">
                <h2>Transfer statistics</h2>
                <button type="button" class="btn icon-close" id="stats-close" aria-label="Close">&times;</button>
            </header>
            <div class="filter-row">
                <label for="wallet-filter">Wallet</label>
                <select id="wallet-filter"></select>
            </div>
            <section class="summary-box">
                <h3>Summary</h3>
                <pre id="stats-summary" class="summary-text"></pre>
            </section>
            <section class="table-wrap">
                <h3>Transfer history</h3>
                <div class="table-scroll">
                    <table class="stats-table">
                        <thead>
                            <tr>
                                <th>Time</th>
                                <th>From</th>
                                <th>To</th>
                                <th>TRX</th>
                            </tr>
                        </thead>
                        <tbody id="stats-tbody"></tbody>
                    </table>
                </div>
            </section>
            <footer class="modal-foot">
                <button type="button" class="btn primary" id="stats-done">Close</button>
            </footer>
        </div>
    </dialog>

    <dialog id="dlg-debug" class="modal modal-wide">
        <div class="modal-inner">
            <header class="modal-head">
                <h2>tx_debug.log (tail)</h2>
                <button type="button" class="btn icon-close" id="debug-close" aria-label="Close">&times;</button>
            </header>
            <pre id="debug-body" class="debug-text"></pre>
            <footer class="modal-foot">
                <button type="button" class="btn primary" id="debug-done">Close</button>
            </footer>
        </div>
    </dialog>

    <script src="app.js"></script>
</body>
</html>
