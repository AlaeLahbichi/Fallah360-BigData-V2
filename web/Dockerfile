# Phase 8 · Image de la plateforme web (Next.js, sortie « standalone ») pour Kubernetes.
#   docker build -t fellah360-web:0.1 web          (make k8s-images)
# API_URL (adresse de l'API vue par le serveur Next.js) est donnée au démarrage : ConfigMap fellah360-config.
FROM node:22-alpine AS dependances
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-alpine AS construction
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=dependances /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
COPY --from=construction --chown=node:node /app/.next/standalone ./
COPY --from=construction --chown=node:node /app/.next/static ./.next/static
COPY --from=construction --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
