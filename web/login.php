<?php
declare(strict_types=1);

require_once __DIR__ . '/auth.inc.php';

if (tron_web_logged_in()) {
    header('Location: index.php');
    exit;
}

$error = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $pwd = (string)($_POST['password'] ?? '');
    if ($pwd === '123456') {
        $_SESSION['tron_web_auth'] = true;
        header('Location: index.php');
        exit;
    }
    $error = 'Invalid password.';
}
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TRON Transfer Bot — Login</title>
    <link rel="stylesheet" href="styles.css">
</head>
<body class="login-body">
    <main class="login-card">
        <h1>TRON Transfer Bot</h1>
        <p class="login-hint">Web control panel</p>
        <form method="post" class="login-form">
            <label for="password">Password</label>
            <input type="password" name="password" id="password" autocomplete="current-password" autofocus required>
            <?php if ($error !== ''): ?>
                <p class="login-error"><?= htmlspecialchars($error, ENT_QUOTES, 'UTF-8') ?></p>
            <?php endif; ?>
            <button type="submit">Sign in</button>
        </form>
    </main>
</body>
</html>
