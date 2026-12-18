/*
 * Formulaire de création ou de modification d'une montre (service catalog en PHP, GraphQL via gql()).
 * Création : mutation createProduct (SKU, marque, catégorie, prix en centimes, attributs, stock initial dans WH-REI).
 * Modification : lit la fiche (query product) puis updateProduct avec expectedVersion (verrou optimiste :
 * VERSION_CONFLICT si la fiche a changé entre-temps).
 * Champs d'attributs par catégorie (AUTOMATIQUE, QUARTZ, CONNECTEE, BRACELET) : reflet écrit à la main de
 * contracts/catalog/attribute_templates.json ; les listes se saisissent séparées par des virgules.
 * Erreurs GraphQL (VALIDATION_FAILED, VERSION_CONFLICT, FORBIDDEN...) affichées sous le formulaire ; onDone() referme.
 * Réservé à admin et catalog_manager (boutons masqués par RoleGuard dans Catalog.tsx, FORBIDDEN côté API).
 */
import { createResource, createSignal, For, Show } from "solid-js";
import { gql } from "../api/client";
import { Hint } from "./Loader";

// Champs du formulaire par catégorie : reflet de contracts/catalog/attribute_templates.json
const FIELDS: Record<string, { key: string; label: string; type: "text" | "number" | "list" }[]> = {
  AUTOMATIQUE: [{ key: "calibre", label: "Calibre", type: "text" }, { key: "reserve_marche_h", label: "Réserve de marche (h)", type: "number" },
    { key: "etancheite_m", label: "Étanchéité (m)", type: "number" }, { key: "diametre_mm", label: "Diamètre (mm)", type: "number" },
    { key: "materiau_boitier", label: "Matériau du boîtier", type: "text" }],
  QUARTZ: [{ key: "type_pile", label: "Type de pile", type: "text" }, { key: "etancheite_m", label: "Étanchéité (m)", type: "number" },
    { key: "diametre_mm", label: "Diamètre (mm)", type: "number" }, { key: "materiau_boitier", label: "Matériau du boîtier", type: "text" }],
  CONNECTEE: [{ key: "autonomie_jours", label: "Autonomie (jours)", type: "number" }, { key: "os", label: "Système", type: "text" },
    { key: "capteurs", label: "Capteurs (séparés par des virgules)", type: "list" }, { key: "compatibilite", label: "Compatibilité", type: "list" }],
  BRACELET: [{ key: "largeur_mm", label: "Largeur (mm)", type: "number" }, { key: "matiere", label: "Matière", type: "text" }],
};

const CREATE = `mutation($input: CreateProductInput!) { createProduct(input: $input) { product { productId } } }`;
const UPDATE = `mutation($id: ID!, $input: UpdateProductInput!) { updateProduct(productId: $id, input: $input) { product { productId version } } }`;
const GET = `query($id: ID!) { product(productId: $id) { name brand sku category priceCents: price { cents } description rawAttributes version } }`;

export function ProductForm(props: { productId: string | null; onDone: () => void }) {
  const [existing] = createResource(() => props.productId, (id) => gql<{ product: any }>(GET, { id }));
  const [category, setCategory] = createSignal("AUTOMATIQUE");
  const [error, setError] = createSignal<string | null>(null);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    const f = new FormData(e.currentTarget as HTMLFormElement);
    const cat = props.productId ? existing()!.product.category : category();
    const attributes = Object.fromEntries(FIELDS[cat]!.map(({ key, type }) => {
      const v = String(f.get(key) ?? "");
      return [key, type === "number" ? Number(v) : type === "list" ? v.split(",").map((s) => s.trim()).filter(Boolean) : v];
    }));
    try {
      if (props.productId) {
        await gql(UPDATE, { id: props.productId, input: { name: f.get("name"), priceCents: Math.round(Number(f.get("price")) * 100),
          description: f.get("description"), attributes, expectedVersion: existing()!.product.version } });
      } else {
        await gql(CREATE, { input: { sku: f.get("sku"), name: f.get("name"), brand: f.get("brand"), category: cat,
          priceCents: Math.round(Number(f.get("price")) * 100), launchDate: new Date().toISOString(), description: f.get("description"),
          attributes, initialStock: [{ warehouseId: "WH-REI", quantity: Number(f.get("stock") ?? 0) }] } });
      }
      props.onDone();
    } catch (err) { setError((err as Error).message); }   // ex. VALIDATION_FAILED, VERSION_CONFLICT, FORBIDDEN
  }

  const val = (k: string) => existing()?.product?.rawAttributes?.[k] ?? "";
  return (
    <form class="card form" onSubmit={submit}>
      <h3>{props.productId ? `Modifier ${props.productId}` : "Nouvelle montre"}</h3>
      <Show when={!props.productId}>
        <label>Catégorie <Hint text="Détermine les caractéristiques à saisir (calibre, pile, capteurs…). Non modifiable ensuite." /><select onChange={(e) => setCategory(e.currentTarget.value)}>
          <For each={Object.keys(FIELDS)}>{(c) => <option value={c}>{c.toLowerCase()}</option>}</For></select></label>
        <label>SKU <Hint text="Référence unique du produit, ex. SEI-SRPB41. Sert d'identifiant au stock et aux commandes." /><input name="sku" required title="Référence unique du produit" /></label>
        <label>Marque<input name="brand" required title="Fabricant, ex. Seiko, Tissot" /></label>
        <label>Stock initial (Reims) <Hint text="Pièces déposées dans l'entrepôt de Reims à la création. Les autres entrepôts se gèrent ensuite dans Stock." /><input name="stock" title="Nombre de pièces" type="number" min="0" value="0" /></label>
      </Show>
      <label>Nom<input name="name" value={existing()?.product?.name ?? ""} required /></label>
      <label>Prix (€) <Hint text="Prix de vente TTC. La Saga relit ce prix au moment de la commande." /><input name="price" title="Prix TTC en euros" type="number" step="0.01" min="0.01" value={existing() ? existing()!.product.priceCents.cents / 100 : ""} required /></label>
      <label>Description<textarea name="description">{existing()?.product?.description ?? ""}</textarea></label>
      <For each={FIELDS[props.productId ? existing()?.product?.category ?? "AUTOMATIQUE" : category()]}>{(fld) =>
        <label>{fld.label}<input name={fld.key} type={fld.type === "number" ? "number" : "text"}
          value={Array.isArray(val(fld.key)) ? val(fld.key).join(", ") : val(fld.key)} required /></label>}</For>
      {error() && <p class="error">{error()}</p>}
      <div><button type="submit">Enregistrer</button> <button type="button" class="ghost" onClick={props.onDone}>Annuler</button></div>
    </form>
  );
}
