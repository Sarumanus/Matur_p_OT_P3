<?php
declare(strict_types=1);

session_start();

function tron_web_logged_in(): bool
{
    return !empty($_SESSION['tron_web_auth']);
}

function require_login(): void
{
    if (!tron_web_logged_in()) {
        header('Location: login.php');
        exit;
    }
}

function require_login_json(): void
{
    if (!tron_web_logged_in()) {
        http_response_code(401);
        header('Content-Type: application/json; charset=utf-8');
        echo json_encode(['ok' => false, 'error' => 'Unauthorized']);
        exit;
    }
}
