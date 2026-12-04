import { expect, test, type Page } from "@playwright/test";

const MDP_AGRICULTEUR = process.env.F360_MDP_AGRICULTEUR;
const MDP_ADMIN = process.env.F360_MDP_ADMIN;

async function connecter(page: Page, profil: "Agriculteur" | "Administrateur", mdp: string) {
  await page.goto("/connexion");
  await page.getByRole("button", { name: profil }).click();
  await page.getByLabel("Mot de passe").fill(mdp);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page).toHaveURL("/");
}

test("sans session, toute page renvoie vers la connexion", async ({ page }) => {
  await page.goto("/saison");
  await expect(page).toHaveURL(/\/connexion/);
  await expect(page.getByRole("heading", { name: /Bienvenue/ })).toBeVisible();
});

test("mauvais mot de passe : message clair", async ({ page }) => {
  await page.goto("/connexion");
  await page.getByLabel("Mot de passe").fill("pas-le-bon");
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /identifiant/ })).toContainText("identifiant ou mot de passe incorrect");
});

test.describe("agriculteur", () => {
  test.skip(!MDP_AGRICULTEUR, "F360_MDP_AGRICULTEUR non défini");

  test("tableau de bord, saison, eau, alertes ; pas d'accès aux modèles", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await expect(page.getByText("Saison à Agadir")).toBeVisible();
    await expect(page.getByRole("link", { name: "Modèles" })).toHaveCount(0);

    await page.getByRole("link", { name: "Saison de pluie" }).first().click();
    await page.getByRole("tab", { name: "Saisons passées" }).click();
    await expect(page.getByText("Prévision pour la saison")).toBeVisible();
    await expect(page.getByText(/m1_saison · version/)).toBeVisible();
    await page.getByRole("tab", { name: "1 mars" }).click();
    await expect(page.getByText(/· 1 mars/)).toBeVisible();

    await page.getByRole("link", { name: "Eau & barrages" }).first().click();
    await expect(page.getByText("Risque de crue demain")).toBeVisible();
    await page.getByRole("tab", { name: /Barrages/ }).click();
    await page.getByRole("tab", { name: "Saisons passées" }).click();
    await expect(page.getByText(/m4_barrages · version/)).toBeVisible();

    await page.goto("/modeles");
    await expect(page.getByText("réservée aux conseillers")).toBeVisible();
  });

  test("rendement de ma saison en cours : pluie observée, trois scénarios, production", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await page.getByRole("link", { name: "Rendements" }).first().click();
    await expect(page.getByRole("tab", { name: "Ma saison en cours" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText("Pluie depuis le 1er septembre")).toBeVisible();
    for (const s of ["Sèche", "Normale", "Humide"]) await expect(page.getByText(s, { exact: true })).toBeVisible();
    await page.getByPlaceholder("ex. 5").fill("5");
    await expect(page.getByText("Production attendue")).toHaveCount(3);
    await page.getByRole("tab", { name: "Saisons passées" }).click();
    await expect(page.getByText("Toutes les saisons")).toBeVisible();
  });

  test("saison de pluie 2026-2027 : date passée observée, date à venir en trois scénarios", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await page.getByRole("link", { name: "Saison de pluie" }).first().click();
    await expect(page.getByRole("tab", { name: "Ma saison 2026-2027" })).toHaveAttribute("aria-selected", "true");
    await page.getByRole("tab", { name: "1 novembre" }).click();
    await expect(page.getByTestId("scenario-observe")).toBeVisible();
    await page.getByRole("tab", { name: "1 mars" }).click();
    for (const s of ["seche", "normale", "humide"]) await expect(page.getByTestId(`scenario-${s}`)).toBeVisible();
    await expect(page.getByText(/m1_saison · version/)).toBeVisible();
  });

  test("barrages 2026-2027 : réserve fin de mois, trois scénarios", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await page.goto("/eau?onglet=barrages");
    await expect(page.getByRole("tab", { name: "Ma saison 2026-2027" })).toHaveAttribute("aria-selected", "true");
    await page.getByRole("tab", { name: /^mars/ }).click();
    await expect(page.getByText("Réserve prévue fin mars 2027")).toBeVisible();
    for (const s of ["seche", "normale", "humide"]) await expect(page.getByTestId(`barrage-${s}`)).toBeVisible();
    await page.getByRole("tab", { name: /^sept/ }).click();
    await expect(page.getByText("Réserve réelle fin septembre 2026")).toBeVisible();
  });

  test("passage en arabe : de droite à gauche", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await page.getByRole("button", { name: "العربية" }).first().click();
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.getByText("لوحة القيادة").first()).toBeVisible();
  });
});

test.describe("admin", () => {
  test.skip(!MDP_ADMIN, "F360_MDP_ADMIN non défini");

  test("voit les 4 champions et les temps de réponse", async ({ page }) => {
    await connecter(page, "Administrateur", MDP_ADMIN!);
    await page.getByRole("link", { name: "Modèles" }).click();
    for (const nom of ["m1_saison", "m2_debit", "m3_rendement", "m4_barrages"]) await expect(page.getByText(new RegExp(`${nom} · v`))).toBeVisible();
    await expect(page.getByText("Temps de réponse de l'API")).toBeVisible();
  });
});
