<?php
/**
 * Point d'entrée HTTP du service catalog, servi par FrankenPHP (image services/catalog-service, port 8000).
 *
 * Entrées : chaque requête HTTP (POST /v1/catalog/graphql, GET /healthz, GET /metrics).
 * Sorties : la réponse produite par App\Kernel, démarré par symfony/runtime (vendor/autoload_runtime.php).
 * APP_ENV vient de l'environnement (APP_ENV=prod dans l'image) ; le fichier .env n'est pas lu
 * (extra.runtime.disable_dotenv dans composer.json) : toute la configuration vient des variables
 * posées par services/catalog-service/compose.yaml.
 */
use App\Kernel;

require_once dirname(__DIR__).'/vendor/autoload_runtime.php';

return fn (array $context) => new Kernel($context['APP_ENV'], (bool) $context['APP_DEBUG']);
