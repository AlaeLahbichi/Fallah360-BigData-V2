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

  test("tableau de bord, eau, alertes ; pas d'accès aux modèles", async ({ page }) => {
    await connecter(page, "Agriculteur", MDP_AGRICULTEUR!);
    await expect(page.getByRole("link", { name: "Modèles" })).toHaveCount(0);

    await page.getByRole("link", { name: "Eau & barrages" }).first().click();
    await expect(page.getByText("Risque de crue demain")).toBeVisible();
    await expect(page.getByText(/m2_debit · version/)).toBeVisible();
    await page.getByRole("tab", { name: /Barrages/ }).click();
    await expect(page.getByText(/m4_barrages · version/)).toBeVisible();

    await page.goto("/modeles");
    await expect(page.getByText("réservée aux conseillers")).toBeVisible();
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

  test("voit les 2 champions et les temps de réponse", async ({ page }) => {
    await connecter(page, "Administrateur", MDP_ADMIN!);
    await page.getByRole("link", { name: "Modèles" }).click();
    for (const nom of ["m2_debit", "m4_barrages"]) await expect(page.getByText(new RegExp(`${nom} · v`))).toBeVisible();
    await expect(page.getByText("Temps de réponse de l'API")).toBeVisible();
  });
});
