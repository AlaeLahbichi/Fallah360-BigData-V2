# Fellah360 · HydroTwin — plateforme web

Next.js 16 (App Router) · React 19 · Tailwind v4 · TanStack Query · motion · recharts · Leaflet. Français et arabe (droite à gauche).

## Lancer en local

```bash
make docker-api     # l'API sur http://localhost:8000 (depuis la racine du projet)
make web            # le site sur http://localhost:3000
```

Connexion avec les comptes de l'API (`agriculteur`, `conseiller`, `admin` ; mots de passe dans `.env`).

## Pages

| Page | Modèle | Ce qu'on y voit |
|---|---|---|
| `/` | M1, M2, M4 + alertes | indicateurs du jour, carte de la région, dernières alertes |
| `/saison` | M1 | saison sèche / normale / humide, probabilités, 15 dernières saisons |
| `/eau` | M2, M4 | risque de crue demain, débit sur 14 jours ; remplissage des 5 barrages |
| `/rendement` | M3 | écart de rendement prévu par produit, fourchette, historique |
| `/alertes` | M1, M2, M4 | toutes les alertes, filtrées par niveau |
| `/modeles` | registre | champions chargés ; admin : rechargement et temps de réponse |
| `/explication` | SHAP (admin) | ce qui compte pour chaque champion : variables les plus importantes, une prévision expliquée |

Sur toutes les pages, le bouton **Assistant IA** (en bas à droite) ouvre la conversation : questions guidées ou
question libre, réponses avec une fiche colorée et un lien vers la page détaillée
(`src/components/assistant.tsx`, voir le README principal).

## Comment c'est branché

- Le navigateur n'appelle jamais l'API directement : `src/app/api/f360/[...chemin]` relaie les requêtes (liste blanche) en ajoutant le jeton, gardé dans un cookie httpOnly.
- `src/proxy.ts` renvoie vers `/connexion` sans session ; une réponse 401 de l'API déconnecte.
- Types générés depuis le contrat de l'API : `npm run api:types` (après `make openapi`).

## Tests

```bash
make web-test       # Vitest (logique, composants) puis Playwright (parcours complets dans Chrome)
```
