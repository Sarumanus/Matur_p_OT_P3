<?php
/**
 * Paths for XAMPP / Apache. Project root = parent of /web.
 *
 * Python for the worker:
 *  - Windows: api.php resolves python.exe (web/python_path.txt, TRON_WEB_PYTHON, then common installs).
 *  - Other: TRON_WEB_PYTHON or web/python_path.txt or "python".
 */
define('BOT_PROJECT_ROOT', realpath(__DIR__ . '/..') ?: __DIR__ . '/..');

$pyOverride = getenv('TRON_WEB_PYTHON') ?: '';
if ($pyOverride === '' && is_readable(__DIR__ . '/python_path.txt')) {
    foreach (preg_split('/\r\n|\n|\r/', (string) file_get_contents(__DIR__ . '/python_path.txt')) as $row) {
        $row = trim((string) $row);
        if ($row === '' || strpos($row, '#') === 0) {
            continue;
        }
        $pyOverride = $row;
        break;
    }
}

define('PYTHON_CMD', $pyOverride !== '' ? $pyOverride : 'python');
define('WEB_WORKER_SCRIPT', BOT_PROJECT_ROOT . DIRECTORY_SEPARATOR . 'web_worker.py');
define('DATA_DIR', __DIR__ . DIRECTORY_SEPARATOR . 'data');
