import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Phase 8 : image Docker légère pour Kubernetes (.next/standalone + server.js, voir web/Dockerfile).
  output: "standalone",
  // Les pages lisent l'API depuis le navigateur (TanStack Query) : pas de pré-rendu en cache côté serveur.
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
