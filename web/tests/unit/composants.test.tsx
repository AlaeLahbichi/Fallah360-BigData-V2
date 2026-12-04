import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { LigneAlerte } from "@/components/alerte";
import { BarresProbabilites } from "@/components/graphiques/saison";
import { EtatErreur } from "@/components/ui";
import { ErreurApi } from "@/lib/api/client";
import { FournisseurLangue } from "@/lib/i18n";

const avecLangue = (ui: ReactNode) => render(<FournisseurLangue>{ui}</FournisseurLangue>);

describe("BarresProbabilites", () => {
  it("affiche les trois classes et leurs pourcentages", () => {
    avecLangue(<BarresProbabilites p={{ seche: 0.62, normale: 0.25, humide: 0.13 }} prevue="seche" />);
    expect(screen.getByText("Sèche")).toBeInTheDocument();
    expect(screen.getByText("Normale")).toBeInTheDocument();
    expect(screen.getByText("Humide")).toBeInTheDocument();
    expect(screen.getByText(/62\s%/)).toBeInTheDocument();
  });
});

describe("EtatErreur", () => {
  it("message clair et bouton réessayer", async () => {
    const reessayer = vi.fn();
    avecLangue(<EtatErreur erreur={new ErreurApi(422, "donnée introuvable : saisons 1986 à 2024")} reessayer={reessayer} />);
    expect(screen.getByRole("alert")).toHaveTextContent("saisons 1986 à 2024");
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
        <LigneAlerte alerte={{ type: "secheresse", niveau: "alerte", modele: "m1_saison", message: "ait_melloul : saison sèche prévue (probabilité 40%)" }} />
      </ul>,
    );
    expect(screen.getByText(/Aït Melloul : saison sèche/)).toBeInTheDocument();
    expect(screen.getByText("Alerte")).toBeInTheDocument();
  });
});
