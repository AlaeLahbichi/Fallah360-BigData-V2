// Parcours complet dans un vrai navigateur (Chrome installé sur la machine), contre l'API qui tourne en local.
// Lancer : API en marche (make docker-api), puis  F360_MDP_AGRICULTEUR=... F360_MDP_ADMIN=... npm run test:e2e
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  use: { baseURL: "http://localhost:3000", channel: "chrome", locale: "fr-FR", viewport: { width: 1440, height: 900 } },
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3000/connexion",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
