<?php
/**
 * URL présignées (10 minutes) des images produit rangées dans MinIO (bucket privé watchstore-media).
 *
 * Entrées : la clé d'objet d'une image (images[].object_key du document MongoDB) ; variables
 *           MEDIA_PUBLIC_ENDPOINT (adresse vue par le navigateur, http://localhost:MINIO_API_PORT),
 *           MINIO_MEDIA_KEY et MINIO_MEDIA_SECRET.
 * Sortie : une URL GetObject signée (SigV4, région us-east-1, adressage par chemin), calculée localement
 *          sans appel réseau à MinIO.
 * Utilisé par le résolveur ProductImage.url de Resolvers ; l'argument GraphQL width n'est pas exploité.
 */
declare(strict_types=1);

namespace App\Catalog;

use Aws\S3\S3Client;

/** URL présignées de courte durée vers le bucket MinIO des images : le bucket reste privé. */
final class MediaUrls
{
    private S3Client $s3;

    public function __construct()
    {
        $this->s3 = new S3Client([
            'version' => 'latest', 'region' => 'us-east-1', 'use_path_style_endpoint' => true,
            'endpoint' => getenv('MEDIA_PUBLIC_ENDPOINT') ?: 'http://localhost:9000',
            'credentials' => ['key' => getenv('MINIO_MEDIA_KEY'), 'secret' => getenv('MINIO_MEDIA_SECRET')],
        ]);
    }

    public function presigned(string $objectKey): string
    {
        $cmd = $this->s3->getCommand('GetObject', ['Bucket' => 'watchstore-media', 'Key' => $objectKey]);
        return (string) $this->s3->createPresignedRequest($cmd, '+10 minutes')->getUri();
    }
}
