<?php
// Point de départ du service __NAME__ (PHP) : à remplacer par le vrai code (Symfony).
// Respecte déjà les conventions : /healthz, /metrics, logs JSON au format commun sur la sortie standard.
// Copié par scripts/new-service.sh (make new-service LANG=php) dans services/__DIR__/public/, nom et route
// substitués ; servi par FrankenPHP (Dockerfile du service, même recette que services/catalog-service, port 8000).
// Entrées : toute requête HTTP ; SERVICE_NAME lu dans l'environnement (posé par le compose.yaml du service).
// Sorties : une ligne de log JSON (category access) par requête sur la sortie standard ;
//   GET /healthz -> {"status": "ok", "service": ...} ; GET /metrics -> jauge watchstore_up sans label (format
//   Prometheus : le label service est ajouté par Prometheus à la collecte, comme pour HttpMetrics du catalogue) ;
//   tout autre chemin -> 404 {code: NOT_FOUND, message, trace_id}.
// Aucune authentification ici : le jeton est vérifié en amont par Traefik (ForwardAuth vers Auth).
declare(strict_types=1);

$service = getenv('SERVICE_NAME') ?: '__NAME__';
$path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH);
file_put_contents('php://stdout', json_encode(['ts' => date(DATE_ATOM), 'level' => 'info', 'service' => $service,
    'language' => 'php', 'category' => 'access', 'msg' => 'request', 'method' => $_SERVER['REQUEST_METHOD'] ?? '', 'path' => $path]) . "\n");

if ($path === '/healthz') {
    header('Content-Type: application/json');
    echo json_encode(['status' => 'ok', 'service' => $service]);
} elseif ($path === '/metrics') {
    header('Content-Type: text/plain; version=0.0.4');
    // Pas de label service : Prometheus l'ajoute (sinon il renommerait le nôtre en exported_service).
    echo "# HELP watchstore_up Service démarré\n# TYPE watchstore_up gauge\nwatchstore_up 1\n";
} else {
    http_response_code(404);
    header('Content-Type: application/json');
    echo json_encode(['code' => 'NOT_FOUND', 'message' => 'Route non implémentée', 'trace_id' => null]);
}
