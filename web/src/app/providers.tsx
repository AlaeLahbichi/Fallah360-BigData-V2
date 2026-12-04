"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ErreurApi } from "@/lib/api/client";
import { FournisseurLangue } from "@/lib/i18n";

function sessionExpiree(e: unknown) {
  if (e instanceof ErreurApi && e.statut === 401 && !window.location.pathname.startsWith("/connexion")) {
    fetch("/api/session", { method: "DELETE" }).finally(() => window.location.assign("/connexion?expiree=1"));
  }
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        queryCache: new QueryCache({ onError: sessionExpiree }),
        mutationCache: new MutationCache({ onError: sessionExpiree }),
        defaultOptions: {
          queries: {
            staleTime: 60_000,
            refetchOnWindowFocus: false,
            // on réessaie seulement les pannes (5xx, API injoignable), pas les demandes refusées (4xx)
            retry: (n, e) => !(e instanceof ErreurApi && e.statut < 500) && n < 2,
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <FournisseurLangue>{children}</FournisseurLangue>
    </QueryClientProvider>
  );
}
