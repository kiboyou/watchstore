<?php
/**
 * Bundles Symfony chargés par App\Kernel (MicroKernelTrait), dans tous les environnements.
 *
 * Entrées : aucune (fichier lu au démarrage du noyau).
 * Sorties : FrameworkBundle (conteneur, routage, HttpKernel) et MonologBundle (logs JSON sur la sortie
 *           standard, voir config/packages/monolog.yaml).
 * Pas de SecurityBundle : l'authentification JWT est faite par GraphQLController et SchemaFactory
 * avec la bibliothèque watchstore/common (libs/php/watchstore-common), pas par le pare-feu Symfony.
 */
return [
    Symfony\Bundle\FrameworkBundle\FrameworkBundle::class => ['all' => true],
    Symfony\Bundle\MonologBundle\MonologBundle::class => ['all' => true],
];
