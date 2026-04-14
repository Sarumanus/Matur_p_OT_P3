<?php
declare(strict_types=1);

require_once __DIR__ . '/auth.inc.php';
require_once __DIR__ . '/config.php';

require_login_json();

header('Content-Type: application/json; charset=utf-8');

if (!is_dir(DATA_DIR)) {
    @mkdir(DATA_DIR, 0755, true);
}

/**
 * @return array{running: bool, pid: int|null, message?: string}
 */
function tron_worker_status(): array
{
    $pidFile = DATA_DIR . DIRECTORY_SEPARATOR . 'worker.pid';
    if (!is_readable($pidFile)) {
        return ['running' => false, 'pid' => null];
    }
    $raw = trim((string) file_get_contents($pidFile));
    $pid = (int) $raw;
    if ($pid <= 0) {
        return ['running' => false, 'pid' => null];
    }
    $alive = tron_pid_alive($pid);
    return ['running' => $alive, 'pid' => $pid];
}

function tron_pid_alive(int $pid): bool
{
    if ($pid <= 0) {
        return false;
    }
    if (PHP_OS_FAMILY === 'Windows') {
        $cmd = 'tasklist /FI "PID eq ' . $pid . '" /NH 2>NUL';
        $out = shell_exec($cmd);
        return $out !== null && $out !== '' && strpos($out, (string) $pid) !== false;
    }
    if (function_exists('posix_kill')) {
        return posix_kill($pid, 0);
    }
    // Fallback when ext-posix is not enabled
    $rc = 1;
    exec('kill -0 ' . (int) $pid . ' >/dev/null 2>&1', $out, $rc);
    return $rc === 0;
}

/**
 * Windows: find a real python.exe. Do not use "py -3" (often points at a broken Store / 3.14 stub).
 *
 * @return non-empty-string|null
 */
function tron_resolve_python_exe_windows(): ?string
{
    $ordered = [];
    $add = static function (string $p) use (&$ordered): void {
        $p = trim($p);
        if ($p === '') {
            return;
        }
        $ordered[] = $p;
    };

    $pathFile = __DIR__ . DIRECTORY_SEPARATOR . 'python_path.txt';
    if (is_readable($pathFile)) {
        $bytes = (string) file_get_contents($pathFile);
        foreach (preg_split('/\r\n|\n|\r/', $bytes) as $row) {
            $row = trim($row);
            if ($row === '' || strpos($row, '#') === 0) {
                continue;
            }
            $add($row);
            break;
        }
    }
    $env = getenv('TRON_WEB_PYTHON') ?: '';
    $add($env);

    $local = getenv('LOCALAPPDATA') ?: '';
    if ($local !== '') {
        $base = $local . DIRECTORY_SEPARATOR . 'Programs' . DIRECTORY_SEPARATOR . 'Python' . DIRECTORY_SEPARATOR;
        foreach (['Python311', 'Python312', 'Python310', 'Python313', 'Python314'] as $dir) {
            $add($base . $dir . DIRECTORY_SEPARATOR . 'python.exe');
        }
    }

    $seen = [];
    foreach ($ordered as $candidate) {
        if (isset($seen[$candidate])) {
            continue;
        }
        $seen[$candidate] = true;
        if (!is_file($candidate)) {
            continue;
        }
        $real = realpath($candidate);
        if ($real !== false && is_file($real)) {
            return $real;
        }
    }

    $out = shell_exec('cmd /c where.exe python 2>NUL');
    if (is_string($out) && $out !== '') {
        $lines = preg_split('/\r\n|\n|\r/', trim($out));
        foreach ($lines as $line) {
            $line = trim((string) $line);
            if ($line === '' || !is_file($line)) {
                continue;
            }
            if (stripos($line, 'WindowsApps') !== false) {
                continue;
            }
            $real = realpath($line);
            if ($real !== false) {
                return $real;
            }
        }
        foreach ($lines as $line) {
            $line = trim((string) $line);
            if ($line === '' || !is_file($line)) {
                continue;
            }
            $real = realpath($line);
            if ($real !== false) {
                return $real;
            }
        }
    }

    return null;
}

function tron_spawn_worker(): void
{
    $spawnLog = DATA_DIR . DIRECTORY_SEPARATOR . 'php_spawn.log';
    $script = WEB_WORKER_SCRIPT;
    if (PHP_OS_FAMILY === 'Windows') {
        $exe = tron_resolve_python_exe_windows();
        if ($exe === null) {
            $msg = date('c') . " No usable python.exe found. Put the full path in web/python_path.txt (run: where python)\r\n";
            file_put_contents($spawnLog, $msg, FILE_APPEND);
            return;
        }
        $line = date('c') . ' Using ' . $exe . "\r\n";
        file_put_contents($spawnLog, $line, FILE_APPEND);
        $inner = escapeshellarg($exe) . ' ' . escapeshellarg($script)
            . ' >> ' . escapeshellarg($spawnLog) . ' 2>&1';
        pclose(popen('start /B cmd /c ' . escapeshellarg($inner), 'r'));
        return;
    }
    $logOut = DATA_DIR . DIRECTORY_SEPARATOR . 'worker_stdout.log';
    $line = sprintf(
        'cd %s && nohup %s %s >>%s 2>&1 &',
        escapeshellarg(BOT_PROJECT_ROOT),
        escapeshellarg(PYTHON_CMD),
        escapeshellarg(WEB_WORKER_SCRIPT),
        escapeshellarg($logOut)
    );
    exec($line);
}

function tron_stop_worker(int $pid): void
{
    if (PHP_OS_FAMILY === 'Windows') {
        exec('taskkill /PID ' . $pid . ' /F /T 2>NUL');
    } else {
        if (function_exists('posix_kill')) {
            posix_kill($pid, 15);
        } else {
            exec('kill -15 ' . (int) $pid . ' >/dev/null 2>&1');
        }
    }
    $pidFile = DATA_DIR . DIRECTORY_SEPARATOR . 'worker.pid';
    if (is_file($pidFile)) {
        @unlink($pidFile);
    }
}

/**
 * @return array{text: string, offset: int}
 */
function tron_read_from_offset(string $path, int $offset): array
{
    if (!is_readable($path)) {
        return ['text' => '', 'offset' => 0];
    }
    $size = (int) filesize($path);
    if ($offset < 0 || $offset > $size) {
        $offset = 0;
    }
    $fp = fopen($path, 'rb');
    if ($fp === false) {
        return ['text' => '', 'offset' => $size];
    }
    fseek($fp, $offset);
    $text = (string) stream_get_contents($fp);
    fclose($fp);
    return ['text' => $text, 'offset' => $size];
}

$action = $_GET['action'] ?? $_POST['action'] ?? '';

switch ($action) {
    case 'status': {
        $st = tron_worker_status();
        $statusText = $st['running'] ? 'Running…' : 'Ready. Click Start to begin.';
        if (!$st['running'] && is_readable(DATA_DIR . DIRECTORY_SEPARATOR . 'last_error.txt')) {
            $err = (string) file_get_contents(DATA_DIR . DIRECTORY_SEPARATOR . 'last_error.txt');
            if ($err !== '') {
                $statusText = 'Worker stopped. Check last error in Debug log viewer.';
            }
        }
        echo json_encode([
            'ok' => true,
            'running' => $st['running'],
            'pid' => $st['pid'],
            'status_text' => $statusText,
        ]);
        break;
    }

    case 'start': {
        $st = tron_worker_status();
        if ($st['running']) {
            echo json_encode(['ok' => false, 'error' => 'Already running']);
            break;
        }
        if (!is_readable(WEB_WORKER_SCRIPT)) {
            echo json_encode(['ok' => false, 'error' => 'web_worker.py not found at project root']);
            break;
        }
        tron_spawn_worker();
        $st2 = ['running' => false, 'pid' => null];
        for ($i = 0; $i < 25; $i++) {
            usleep(200_000);
            $st2 = tron_worker_status();
            if ($st2['running']) {
                break;
            }
        }
        if (!$st2['running']) {
            $tail = '';
            $spawnLog = DATA_DIR . DIRECTORY_SEPARATOR . 'php_spawn.log';
            if (is_readable($spawnLog) && filesize($spawnLog) > 0) {
                $tail = trim((string) file_get_contents($spawnLog));
                if (strlen($tail) > 800) {
                    $tail = substr($tail, -800);
                }
            }
            $errFile = DATA_DIR . DIRECTORY_SEPARATOR . 'last_error.txt';
            if ($tail === '' && is_readable($errFile)) {
                $tail = trim((string) file_get_contents($errFile));
                if (strlen($tail) > 800) {
                    $tail = substr($tail, -800);
                }
            }
            $hint = 'Could not confirm worker started. Apache may not see Python on PATH. '
                . 'Create web/python_path.txt with the full path to python.exe (see python_path.example.txt), '
                . 'or set system env TRON_WEB_PYTHON for the Apache service. '
                . 'Check web/data/php_spawn.log for console errors.';
            $payload = ['ok' => false, 'error' => $hint];
            if ($tail !== '') {
                $payload['detail'] = $tail;
            }
            echo json_encode($payload);
            break;
        }
        echo json_encode(['ok' => true, 'pid' => $st2['pid']]);
        break;
    }

    case 'stop': {
        $st = tron_worker_status();
        if (!$st['running'] || $st['pid'] === null) {
            echo json_encode(['ok' => true, 'message' => 'Not running']);
            break;
        }
        tron_stop_worker($st['pid']);
        echo json_encode(['ok' => true]);
        break;
    }

    case 'logs': {
        $offR = (int) ($_GET['receive_offset'] ?? 0);
        $offL = (int) ($_GET['l1_offset'] ?? 0);
        $rPath = DATA_DIR . DIRECTORY_SEPARATOR . 'receive_log.txt';
        $lPath = DATA_DIR . DIRECTORY_SEPARATOR . 'l1_l2_log.txt';
        echo json_encode([
            'ok' => true,
            'receive' => tron_read_from_offset($rPath, $offR),
            'l1_l2' => tron_read_from_offset($lPath, $offL),
        ]);
        break;
    }

    case 'clear_logs': {
        $rPath = DATA_DIR . DIRECTORY_SEPARATOR . 'receive_log.txt';
        $lPath = DATA_DIR . DIRECTORY_SEPARATOR . 'l1_l2_log.txt';
        file_put_contents($rPath, '');
        file_put_contents($lPath, '');
        echo json_encode(['ok' => true]);
        break;
    }

    case 'meta': {
        $path = DATA_DIR . DIRECTORY_SEPARATOR . 'meta.json';
        if (!is_readable($path)) {
            echo json_encode(['ok' => true, 'wallet_options' => [['label' => 'All wallets', 'address' => null]]]);
            break;
        }
        $j = json_decode((string) file_get_contents($path), true);
        echo json_encode(['ok' => true, 'wallet_options' => $j['wallet_options'] ?? []]);
        break;
    }

    case 'stats': {
        $path = DATA_DIR . DIRECTORY_SEPARATOR . 'stats.json';
        if (!is_readable($path)) {
            echo json_encode([
                'ok' => true,
                'records' => [],
                'summary' => ['total_transfers' => 0, 'total_trx' => 0.0, 'by_source' => []],
            ]);
            break;
        }
        $j = json_decode((string) file_get_contents($path), true);
        echo json_encode([
            'ok' => true,
            'records' => $j['records'] ?? [],
            'summary' => $j['summary'] ?? [],
        ]);
        break;
    }

    case 'debug_tail': {
        $path = BOT_PROJECT_ROOT . DIRECTORY_SEPARATOR . 'tx_debug.log';
        $maxBytes = 256 * 1024;
        if (!is_readable($path)) {
            $msg = '(Debug log not created yet or not readable)' . "\nPath: " . $path;
            echo json_encode(['ok' => true, 'text' => $msg]);
            break;
        }
        $size = (int) filesize($path);
        $start = max(0, $size - $maxBytes);
        $fp = fopen($path, 'rb');
        if ($fp === false) {
            echo json_encode(['ok' => false, 'error' => 'Could not open debug log']);
            break;
        }
        fseek($fp, $start);
        $text = (string) stream_get_contents($fp);
        fclose($fp);
        if ($start > 0) {
            $text = "(… last " . (int) round($maxBytes / 1024) . " KB)\n" . $text;
        }
        echo json_encode(['ok' => true, 'text' => $text]);
        break;
    }

    default:
        http_response_code(400);
        echo json_encode(['ok' => false, 'error' => 'Unknown action']);
}
