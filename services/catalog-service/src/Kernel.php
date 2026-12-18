<?php
/**
 * Noyau Symfony minimal du service catalog (MicroKernelTrait).
 *
 * Charge config/bundles.php, les fichiers de config/packages, config/services.yaml et config/routes.yaml
 * (routes déclarées par attributs dans src/Controller).
 * Instancié par public/index.php ; exclu de l'autowiring (config/services.yaml).
 */
declare(strict_types=1);

namespace App;

use Symfony\Bundle\FrameworkBundle\Kernel\MicroKernelTrait;
use Symfony\Component\HttpKernel\Kernel as BaseKernel;

final class Kernel extends BaseKernel
{
    use MicroKernelTrait;
}
