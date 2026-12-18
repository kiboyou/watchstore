/*
 * Onglet « Comptes & accès » (route /admin, rôle admin) : comptes, rôles et permissions, comptes techniques, accès refusés.
 * Lectures (service auth) : GET /v1/admin/users, /v1/admin/roles, /v1/admin/clients et /v1/admin/denials?limit=100.
 * Écritures : POST /v1/admin/users (mot de passe de 12 caractères minimum), POST /v1/admin/roles {user_id, role,
 * action grant | revoke}, PATCH /v1/admin/users/{user_id} {is_active} (désactiver ferme ses sessions),
 * POST /v1/admin/users/{user_id}/password et DELETE /v1/admin/users/{user_id}.
 * Garde-fous d'écran : on ne peut ni retirer son propre rôle admin, ni se désactiver, ni se supprimer.
 * MATRIX : copie affichée de docs/security/rbac_matrix.md, à tenir à jour à la main (la vérification réelle est dans les API).
 * Export CSV (DataTable exportName) : comptes, comptes-techniques, acces-refuses ; squelettes pendant le chargement.
 */
import { createMemo, createResource, createSignal, For, Show } from "solid-js";
import { apiError, authApi } from "../api/client";
import { session } from "../lib/auth";
import { ago, dateTime } from "../lib/format";
import { DataTable, ICON, IconAction, Person, Pill, Select } from "../components/DataTable";
import { Hint, pending, SkeletonCards } from "../components/Loader";

type User = { user_id: string; email: string; display_name: string; is_active: boolean; roles: string[]; created_at: string; last_login_at: string | null };
type RoleRow = { name: string; description: string; active_members: number };
type Client = { client_id: string; allowed_scopes: string[]; is_active: boolean; created_at: string };
type Denial = { occurred_at: string; user_sub: string | null; http_code: number; method: string; path: string; reason: string };

const HUMAN_ROLES = ["admin", "catalog_manager", "analyst", "logistics"] as const;
export const ROLE_NAMES: Record<string, string> = { admin: "Admin", catalog_manager: "Catalogue", analyst: "Analyste", logistics: "Logistique", service_account: "Service" };

// Reflet de docs/security/rbac_matrix.md (la vérification réelle est faite par chaque API : require_role, @auth)
const MATRIX: [string, string, string, string, string, string][] = [
  ["GET /v1/orders", "L", "—", "L", "L", "L"],
  ["POST /v1/orders", "E", "—", "—", "—", "E"],
  ["PATCH /v1/orders/{id}/status", "E", "—", "—", "E", "—"],
  ["GraphQL : products, product", "L", "L", "L", "L", "L"],
  ["GraphQL : brands", "L", "L", "L", "L", "—"],
  ["GraphQL : create / update / archive / delete", "E", "E", "—", "—", "—"],
  ["GraphQL : launchBlackFriday", "E", "E", "—", "—", "—"],
  ["GET /v1/warehouses", "L", "—", "L", "L", "—"],
  ["GET /v1/inventory/{id}", "L", "L", "L", "L", "L"],
  ["PUT /v1/inventory/{id}", "E", "—", "—", "E", "E"],
  ["POST /v1/reservations (+ release, confirm)", "E", "—", "—", "—", "E"],
  ["POST /v1/payments, GET /v1/payments/{id}", "E", "—", "—", "—", "E"],
  ["GET /v1/dashboard/*", "L", "L", "L", "L", "—"],
  ["GET /v1/logistics/warehouses/fill-rate", "L", "—", "L", "L", "—"],
  ["GET /v1/platform/health, /pipeline", "L", "—", "—", "—", "—"],
  ["/v1/admin/* (comptes, rôles)", "E", "—", "—", "—", "—"],
  ["GET /v1/logs/*, /v1/audit", "L", "—", "—", "—", "—"],
];

const initials = (name: string) => name.split(/\s+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase();

/** Onglet admin : comptes, rôles et permissions, comptes techniques, accès refusés. */
export default function Admin() {
  const [tab, setTab] = createSignal<"users" | "roles" | "clients" | "denials">("users");
  const [users, { refetch }] = createResource(async () => ((await authApi.GET("/admin/users")).data ?? []) as unknown as User[]);
  const [roles, { refetch: refetchRoles }] = createResource(async () => ((await authApi.GET("/admin/roles")).data ?? []) as unknown as RoleRow[]);
  const [clients] = createResource(async () => ((await authApi.GET("/admin/clients")).data ?? []) as unknown as Client[]);
  const [denials, { refetch: refetchDenials }] = createResource(async () =>
    ((await authApi.GET("/admin/denials", { params: { query: { limit: 100 } } })).data ?? []) as unknown as Denial[]);
  const [statusF, setStatusF] = createSignal("active");
  const [roleF, setRoleF] = createSignal("");
  const [msg, setMsg] = createSignal<{ ok: boolean; text: string } | null>(null);
  const [confirmDelete, setConfirmDelete] = createSignal<string | null>(null);
  const [pwdFor, setPwdFor] = createSignal<string | null>(null);
  const [creating, setCreating] = createSignal(false);
  const me = () => session()?.sub;

  const shown = createMemo(() => (users() ?? []).filter((u) =>
    (statusF() === "" || (statusF() === "active") === u.is_active) && (!roleF() || u.roles.includes(roleF()))));
  const stats = createMemo(() => {
    const u = users() ?? [], day = Date.now() - 86_400_000;
    return { total: u.length, active: u.filter((x) => x.is_active).length, admins: u.filter((x) => x.is_active && x.roles.includes("admin")).length,
      recent: u.filter((x) => x.last_login_at && new Date(x.last_login_at).getTime() > day).length };
  });
  const emailOf = (sub: string | null) => (sub && users()?.find((u) => u.user_id === sub)?.email) || sub || "anonyme";

  async function run(label: string, call: () => Promise<{ error?: unknown }>) {
    const r = await call();
    setMsg(r.error ? { ok: false, text: apiError(r.error) } : { ok: true, text: label });
    refetch(); refetchRoles();
    setTimeout(() => setMsg(null), 5000);
  }
  const toggleRole = (u: User, role: string) => run(u.roles.includes(role) ? `Rôle ${ROLE_NAMES[role]} retiré à ${u.display_name}` : `Rôle ${ROLE_NAMES[role]} donné à ${u.display_name}`,
    () => authApi.POST("/admin/roles", { body: { user_id: u.user_id, role: role as never, action: u.roles.includes(role) ? "revoke" : "grant" } }));
  const toggleActive = (u: User) => run(u.is_active ? `${u.display_name} désactivé : ses sessions sont fermées` : `${u.display_name} réactivé`,
    () => authApi.PATCH("/admin/users/{user_id}", { params: { path: { user_id: u.user_id } }, body: { is_active: !u.is_active } }));
  const remove = (u: User) => { setConfirmDelete(null); return run(`Compte ${u.email} supprimé`,
    () => authApi.DELETE("/admin/users/{user_id}", { params: { path: { user_id: u.user_id } } })); };

  return (
    <section class="admin">
      <header class="pagehead">
        <div>
          <h2>Comptes & accès <Hint text="Créer et gérer les comptes de la console, leurs rôles, les comptes techniques des services et les accès refusés." below /></h2>
          <p>Qui peut se connecter, avec quels rôles, et ce que chaque rôle a le droit de faire. Chaque action est inscrite au journal d'audit.</p>
        </div>
        <button onClick={() => { setTab("users"); setCreating(true); }}>+ Nouveau compte</button>
      </header>

      <div class="kpis4">
        <article class="card kpi-card"><h3>Comptes <Hint text="Nombre total de comptes de la console, actifs ou désactivés." /></h3><div class="kpi-value"><b>{stats().total}</b></div><p class="kpi-sub">{stats().active} actifs</p></article>
        <article class="card kpi-card"><h3>Administrateurs <Hint text="Comptes actifs ayant le rôle admin (tous les droits)." /></h3><div class="kpi-value"><b>{stats().admins}</b></div><p class="kpi-sub">comptes actifs avec le rôle admin</p></article>
        <article class="card kpi-card"><h3>Connectés sur 24 h <Hint text="Comptes qui se sont connectés au moins une fois ces dernières 24 heures." /></h3><div class="kpi-value"><b>{stats().recent}</b></div><p class="kpi-sub">dernière connexion de moins d'un jour</p></article>
        <article class="card kpi-card"><h3>Accès refusés <Hint text="Requêtes rejetées par les API : 401 sans jeton valide, 403 avec un rôle insuffisant." /></h3><div class="kpi-value"><b>{(denials() ?? []).length}</b></div><p class="kpi-sub">401 et 403 récents</p></article>
      </div>

      <div class="tabs" role="tablist">
        <For each={[["users", "Comptes"], ["roles", "Rôles & permissions"], ["clients", "Comptes techniques"], ["denials", "Accès refusés"]] as const}>{([id, label]) =>
          <button role="tab" aria-selected={tab() === id} onClick={() => { setTab(id); if (id === "denials") refetchDenials(); }}>{label}</button>}</For>
      </div>
      <Show when={msg()}>{(m) => <p class={m().ok ? "notice" : "error"} role="status">{m().text}</p>}</Show>

      <Show when={tab() === "users"}>
        <Show when={creating()}><CreateUser onDone={(text) => { setCreating(false); if (text) { setMsg({ ok: true, text }); refetch(); refetchRoles(); } }} /></Show>
        <Show when={users()?.find((u) => u.user_id === pwdFor())}>{(u) =>
          <div class="card inline-card"><span>Nouveau mot de passe pour <b>{u().display_name}</b></span>
            <ResetPassword user={u()} onDone={(text, ok) => { setPwdFor(null); if (text) setMsg({ ok, text }); }} />
            <button class="ghost small" onClick={() => setPwdFor(null)}>Annuler</button></div>}</Show>
        <DataTable
          rows={shown()}
          loading={users.loading}
          rowKey={(u) => u.user_id}
          searchText={(u) => `${u.display_name} ${u.email}`}
          searchPlaceholder="Nom ou e-mail…"
          defaultSort={{ key: "name", dir: "asc" }}
          empty="Aucun compte ne correspond."
          exportName="comptes"
          rowClass={(u) => (u.is_active ? "" : "inactive")}
          filters={<>
            <Select label="Statut" value={statusF()} onChange={setStatusF} options={[["active", "Actifs"], ["inactive", "Désactivés"], ["", "Tous"]]} />
            <Select label="Rôle" value={roleF()} onChange={setRoleF} options={[["", "Rôle : tous"], ...HUMAN_ROLES.map((r) => [r, ROLE_NAMES[r]!] as [string, string])]} />
          </>}
          columns={[
            { key: "name", label: "Compte", csv: (u) => `${u.display_name} <${u.email}>`, sort: (a, b) => a.display_name.localeCompare(b.display_name),
              render: (u) => <Person name={`${u.display_name}${u.user_id === me() ? " (vous)" : ""}`} sub={u.email} /> },
            { key: "status", label: "Statut", help: "Un compte désactivé ne peut plus se connecter ; ses sessions sont fermées.", csv: (u) => (u.is_active ? "Actif" : "Désactivé"), sort: (a, b) => Number(b.is_active) - Number(a.is_active),
              render: (u) => <Pill tone={u.is_active ? "ok" : "muted"}>{u.is_active ? "Actif" : "Désactivé"}</Pill> },
            { key: "roles", label: "Rôles", help: "Cliquez un rôle pour le donner ou le retirer. Chaque API revérifie le rôle dans le jeton.", csv: (u) => u.roles.join(", "),
              render: (u) => <div class="rolechips"><For each={HUMAN_ROLES}>{(r) =>
                <button class={`rolechip ${u.roles.includes(r) ? "on" : ""}`} aria-pressed={u.roles.includes(r)}
                  disabled={u.user_id === me() && r === "admin"} title={u.user_id === me() && r === "admin" ? "Vous ne pouvez pas retirer votre propre rôle admin" : ""}
                  onClick={() => toggleRole(u, r)}>{ROLE_NAMES[r]}</button>}</For></div> },
            { key: "login", label: "Dernière connexion", csv: (u) => (u.last_login_at ? new Date(u.last_login_at).toLocaleString("fr-FR") : "jamais"), sort: (a, b) => (a.last_login_at ?? "").localeCompare(b.last_login_at ?? ""),
              render: (u) => <span class="cell2"><b>{u.last_login_at ? ago(u.last_login_at) : "jamais"}</b><small>créé le {new Date(u.created_at).toLocaleDateString("fr-FR")}</small></span> },
          ]}
          actions={(u) => <Show when={confirmDelete() === u.user_id} fallback={<>
              <IconAction icon={ICON.key} label="Changer le mot de passe" onClick={() => setPwdFor(u.user_id)} />
              <IconAction icon={u.is_active ? ICON.ban : ICON.restore} label={u.is_active ? "Désactiver (ferme ses sessions)" : "Réactiver"} disabled={u.user_id === me()} onClick={() => toggleActive(u)} />
              <IconAction icon={ICON.trash} label="Supprimer définitivement" danger disabled={u.user_id === me()} onClick={() => setConfirmDelete(u.user_id)} />
            </>}>
              <span class="confirm">Supprimer ?</span>
              <button class="danger small" onClick={() => remove(u)}>Oui</button>
              <button class="ghost small" onClick={() => setConfirmDelete(null)}>Non</button>
            </Show>}
        />
      </Show>

      <Show when={tab() === "roles"}>
        <div class="rolecards">
          <Show when={pending(roles)}><SkeletonCards count={4} /></Show>
          <For each={roles() ?? []}>{(r) =>
            <article class="card"><h3>{ROLE_NAMES[r.name] ?? r.name} <span class="label">{r.name}</span></h3>
              <p class="kpi-sub">{r.description}</p><p class="rolecount"><b>{r.active_members}</b> compte{r.active_members > 1 ? "s" : ""} actif{r.active_members > 1 ? "s" : ""}</p></article>}</For>
        </div>
        <div class="card tablebox">
          <h3>Matrice des permissions <Hint text="Ce que chaque rôle peut lire ou écrire, API par API (docs/security/rbac_matrix.md)." /><span class="label">L = lire · E = écrire · — = refusé (403)</span></h3>
          <table class="matrix">
            <thead><tr><th>Action (API)</th><For each={["admin", "catalog_manager", "analyst", "logistics", "service_account"]}>{(r) => <th class="num">{ROLE_NAMES[r]}</th>}</For></tr></thead>
            <tbody><For each={MATRIX}>{([action, ...cells]) =>
              <tr><td class="mono">{action}</td><For each={cells}>{(c) => <td class="num"><span class={`perm p-${c === "—" ? "no" : c}`}>{c}</span></td>}</For></tr>}</For></tbody>
          </table>
          <p class="kpi-sub">Source : docs/security/rbac_matrix.md. Le front masque ce qu'un rôle ne peut pas faire, mais chaque API vérifie elle-même le jeton.</p>
        </div>
      </Show>

      <Show when={tab() === "clients"}>
        <DataTable
          rows={clients()}
          loading={clients.loading}
          rowKey={(c) => c.client_id}
          searchText={(c) => `${c.client_id} ${c.allowed_scopes.join(" ")}`}
          searchPlaceholder="Compte ou scope…"
          empty="Aucun compte technique."
          exportName="comptes-techniques"
          columns={[
            { key: "id", label: "Compte technique", help: "Compte utilisé par un service pour appeler les autres (OAuth client credentials).", csv: (c) => c.client_id, sort: (a, b) => a.client_id.localeCompare(b.client_id), render: (c) => <Person name={c.client_id} sub="rôle service_account" /> },
            { key: "status", label: "Statut", render: (c) => <Pill tone={c.is_active ? "ok" : "muted"}>{c.is_active ? "Actif" : "Désactivé"}</Pill> },
            { key: "scopes", label: "Scopes autorisés", help: "Ce que ce service a le droit de faire.", csv: (c) => c.allowed_scopes.join(", "), render: (c) => <div class="rolechips"><For each={c.allowed_scopes}>{(s) => <span class="tag">{s}</span>}</For></div> },
            { key: "created", label: "Créé le", sort: (a, b) => a.created_at.localeCompare(b.created_at), render: (c) => <span class="mono">{new Date(c.created_at).toLocaleDateString("fr-FR")}</span> },
          ]}
        />
        <p class="kpi-sub">Les services s'authentifient entre eux avec ces comptes. Leur clé n'est jamais affichée.</p>
      </Show>

      <Show when={tab() === "denials"}>
        <DataTable
          rows={denials()}
          loading={denials.loading}
          rowKey={(d) => `${d.occurred_at}${d.path}${d.user_sub}`}
          searchText={(d) => `${d.method} ${d.path} ${emailOf(d.user_sub)} ${d.reason}`}
          searchPlaceholder="Route, compte, motif…"
          defaultSort={{ key: "when", dir: "desc" }}
          empty="Aucun accès refusé enregistré."
          exportName="acces-refuses"
          columns={[
            { key: "who", label: "Compte", csv: (d) => emailOf(d.user_sub), sort: (a, b) => emailOf(a.user_sub).localeCompare(emailOf(b.user_sub)), render: (d) => <Person name={emailOf(d.user_sub)} sub={d.reason} /> },
            { key: "code", label: "Code", help: "401 : pas de jeton ou jeton invalide. 403 : jeton valide mais rôle insuffisant.", csv: (d) => d.http_code, sort: (a, b) => a.http_code - b.http_code,
              render: (d) => <Pill tone={d.http_code === 403 ? "bad" : "warn"}>{d.http_code === 403 ? "403 interdit" : "401 non authentifié"}</Pill> },
            { key: "path", label: "Requête", csv: (d) => `${d.method} ${d.path}`, render: (d) => <span class="mono">{d.method} {d.path}</span> },
            { key: "when", label: "Quand", sort: (a, b) => a.occurred_at.localeCompare(b.occurred_at),
              render: (d) => <span class="cell2"><b>{ago(d.occurred_at)}</b><small>{dateTime(d.occurred_at)}</small></span> },
          ]}
        />
      </Show>
    </section>
  );
}

function CreateUser(props: { onDone: (text: string | null) => void }) {
  const [roles, setRoles] = createSignal<string[]>(["analyst"]);
  const [pwd, setPwd] = createSignal("");
  const [error, setError] = createSignal<string | null>(null);
  const generate = () => setPwd(Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"[b % 56]).join(""));
  return (
    <form class="card form" onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const r = await authApi.POST("/admin/users", { body: { email: String(f.get("email")), display_name: String(f.get("name")), password: pwd(), roles: roles() as never } });
      if (r.error) setError(apiError(r.error)); else props.onDone(`Compte ${f.get("email")} créé`);
    }}>
      <h3>Nouveau compte <Hint text="Le compte peut se connecter immédiatement avec le mot de passe choisi." /></h3>
      <label>Nom affiché<input name="name" required placeholder="Prénom Nom" /></label>
      <label>E-mail<input name="email" type="email" required placeholder="prenom.nom@watchstore.local" /></label>
      <label>Mot de passe (12 caractères min.) <Hint text="Communiquez-le à la personne : il n'est plus affiché ensuite." />
        <span class="inline"><input value={pwd()} onInput={(e) => setPwd(e.currentTarget.value)} minLength={12} required />
          <button type="button" class="ghost" onClick={generate}>Générer</button></span></label>
      <fieldset><legend>Rôles</legend><div class="rolechips">
        <For each={HUMAN_ROLES}>{(r) => <button type="button" class={`rolechip ${roles().includes(r) ? "on" : ""}`} aria-pressed={roles().includes(r)}
          onClick={() => setRoles(roles().includes(r) ? roles().filter((x) => x !== r) : [...roles(), r])}>{ROLE_NAMES[r]}</button>}</For>
      </div></fieldset>
      {error() && <p class="error">{error()}</p>}
      <div><button type="submit">Créer le compte</button> <button type="button" class="ghost" onClick={() => props.onDone(null)}>Annuler</button></div>
    </form>
  );
}

function ResetPassword(props: { user: User; onDone: (text: string | null, ok: boolean) => void }) {
  const [pwd, setPwd] = createSignal("");
  return (
    <form class="inline pwd" onSubmit={async (e) => {
      e.preventDefault();
      const r = await authApi.POST("/admin/users/{user_id}/password", { params: { path: { user_id: props.user.user_id } }, body: { password: pwd() } });
      props.onDone(r.error ? apiError(r.error) : `Mot de passe de ${props.user.display_name} changé : ses sessions sont fermées`, !r.error);
    }}>
      <input aria-label="Nouveau mot de passe" placeholder="Nouveau mot de passe (12 car. min.)" minLength={12} required value={pwd()} onInput={(e) => setPwd(e.currentTarget.value)} />
      <button class="small" type="submit">Enregistrer</button>
    </form>
  );
}
