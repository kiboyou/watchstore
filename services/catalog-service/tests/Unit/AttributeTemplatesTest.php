<?php
/**
 * Tests unitaires de App\Catalog\AttributeTemplates sur le vrai contracts/catalog/attribute_templates.json.
 *
 * Cas couverts : montre automatique complète acceptée ; montre connectée sans autonomie_jours refusée
 * (attribut obligatoire manquant) ; bracelet portant un calibre refusé (attribut non prévu).
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service (job php de la CI). Aucun service requis.
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use App\Catalog\AttributeTemplates;
use PHPUnit\Framework\TestCase;

final class AttributeTemplatesTest extends TestCase
{
    private AttributeTemplates $t;

    protected function setUp(): void
    {
        $this->t = new AttributeTemplates(__DIR__ . '/../../../../contracts/catalog/attribute_templates.json');
    }

    public function testAutomatiqueComplete(): void
    {
        self::assertSame([], $this->t->validate('automatique', ['calibre' => 'VC-21', 'reserve_marche_h' => 72,
            'etancheite_m' => 100, 'diametre_mm' => 40, 'materiau_boitier' => 'acier']));
    }

    public function testConnecteeSansAutonomieRefusee(): void
    {
        $errors = $this->t->validate('connectee', ['os' => 'KairosOS', 'capteurs' => [], 'compatibilite' => []]);
        self::assertContains('Attribut obligatoire manquant pour connectee : autonomie_jours', $errors);
    }

    public function testAttributHorsGabaritRefuse(): void
    {
        $errors = $this->t->validate('bracelet', ['largeur_mm' => 20, 'matiere' => 'cuir', 'calibre' => 'X']);
        self::assertContains('Attribut non prévu pour bracelet : calibre', $errors);
    }
}
