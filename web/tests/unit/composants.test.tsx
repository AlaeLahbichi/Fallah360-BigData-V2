import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { LigneAlerte } from "@/components/alerte";
import { EtatErreur } from "@/components/ui";
import { ErreurApi } from "@/lib/api/client";
import { FournisseurLangue } from "@/lib/i18n";

const avecLangue = (ui: ReactNode) => render(<FournisseurLangue>{ui}</FournisseurLangue>);

describe("EtatErreur", () => {
  it("message clair et bouton réessayer", async () => {
    const reessayer = vi.fn();
    avecLangue(<EtatErreur erreur={new ErreurApi(422, "donnée introuvable : dates 1970-09-01 à 2026-12-11")} reessayer={reessayer} />);
    expect(screen.getByRole("alert")).toHaveTextContent("dates 1970-09-01 à 2026-12-11");
    await userEvent.click(screen.getByRole("button", { name: /Réessayer/ }));
    expect(reessayer).toHaveBeenCalledOnce();
  });
  it("API arrêtée : explique quoi vérifier", () => {
    avecLangue(<EtatErreur erreur={new ErreurApi(502, "API injoignable")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("port 8000");
  });
});

describe("LigneAlerte", () => {
  it("remplace la clé de station par son nom", () => {
    avecLangue(
      <ul>
        <LigneAlerte alerte={{ type: "crue", niveau: "alerte", modele: "m2_debit", message: "ait_melloul : crue prévue demain (probabilité 40%)" }} />
      </ul>,
    );
    expect(screen.getByText(/Aït Melloul : crue prévue/)).toBeInTheDocument();
    expect(screen.getByText("Alerte")).toBeInTheDocument();
  });
});
