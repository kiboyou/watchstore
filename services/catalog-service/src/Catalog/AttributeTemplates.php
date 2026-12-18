<?php
/**
 * Validation des attributs d'une montre selon sa catégorie (gabarits, ADR-002).
 *
 * Entrées : le fichier contracts/catalog/attribute_templates.json (ATTRIBUTE_TEMPLATES_PATH, copié sous
 *           /contracts dans l'image), puis une catégorie (automatique, quartz, connectee, bracelet) et
 *           un tableau d'attributs en snake_case.
 * Sortie : la liste des erreurs en français, vide si valide : catégorie inconnue, attribut obligatoire
 *          manquant, attribut non prévu par le gabarit.
 * Utilisé par Resolvers (createProduct, updateProduct), qui renvoie VALIDATION_FAILED si la liste n'est
 * pas vide. Testé par tests/Unit/AttributeTemplatesTest.php.
 */
declare(strict_types=1);

namespace App\Catalog;

/** Vérifie les attributs d'une montre contre le gabarit de sa catégorie (ADR-002). */
final class AttributeTemplates
{
    /** @var array<string, array{required: list<string>, optional: list<string>}> */
    private array $templates;

    public function __construct(string $path)
    {
        $data = json_decode((string) file_get_contents($path), true, flags: JSON_THROW_ON_ERROR);
        unset($data['_comment']);
        $this->templates = $data;
    }

    /**
     * @param array<string, mixed> $attributes
     * @return list<string> erreurs (vide si valide)
     */
    public function validate(string $category, array $attributes): array
    {
        $tpl = $this->templates[$category] ?? null;
        if ($tpl === null) {
            return ["Catégorie inconnue : $category"];
        }
        $errors = [];
        foreach ($tpl['required'] as $field) {
            if (!array_key_exists($field, $attributes)) {
                $errors[] = "Attribut obligatoire manquant pour $category : $field";
            }
        }
        foreach (array_keys($attributes) as $field) {
            if (!in_array($field, [...$tpl['required'], ...$tpl['optional']], true)) {
                $errors[] = "Attribut non prévu pour $category : $field";
            }
        }
        return $errors;
    }
}
