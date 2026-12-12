"use client";

import { BadgeAlert, BadgeCheck, BrainCircuit, CloudRain, Droplets, Gauge, Timer, Waves } from "lucide-react";
import { motion } from "motion/react";
import { Carte, EnTetePage, EtatErreur, Squelette, TitreCarte } from "@/components/ui";
import { useMetriques, useModeles, useSession } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const INFOS: Record<string, { cle: Cle; icone: typeof Waves; couleur: string }> = {
  m2_debit_spark: { cle: "modeles.m2", icone: Waves, couleur: "#1684b8" },
  m2_crue_spark: { cle: "modeles.crue", icone: CloudRain, couleur: "#b42318" },
  m4_barrages_spark: { cle: "modeles.m4", icone: Droplets, couleur: "#10557a" },
};

// Métriques affichées (clé MLflow, libellé, clé de la persistance pour comparer, plus petit = meilleur)
type Ligne = { cle: string; libelle: string; reference?: string; bas?: boolean; pct?: boolean };
const METRIQUES: Record<string, Ligne[]> = {
  m2_debit_spark: [
    { cle: "test_rmse", libelle: "RMSE (m³/s)", reference: "test_persistance_rmse", bas: true },
    { cle: "test_mae", libelle: "MAE (m³/s)", reference: "test_persistance_mae", bas: true },
    { cle: "test_r2", libelle: "R²", reference: "test_persistance_r2" },
    { cle: "test_couverture_fourchette_80", libelle: "Couverture fourchette 80 %", pct: true },
  ],
  m2_crue_spark: [
    { cle: "test_rappel", libelle: "Rappel", reference: "test_persistance_rappel", pct: true },
    { cle: "test_precision", libelle: "Précision", reference: "test_persistance_precision", pct: true },
    { cle: "test_f1", libelle: "F1", reference: "test_persistance_f1" },
    { cle: "test_auc_pr", libelle: "AUC-PR" },
    { cle: "test_rappel_debuts_crue", libelle: "Rappel des débuts de crue", reference: "test_persistance_rappel_debuts_crue", pct: true },
  ],
  m4_barrages_spark: [
    { cle: "reel_mae", libelle: "MAE réel (Mm³)", reference: "reel_persistance_mae", bas: true },
    { cle: "reel_rmse", libelle: "RMSE réel (Mm³)", reference: "reel_persistance_rmse", bas: true },
    { cle: "reel_variation_r2", libelle: "R² de la variation à 7 j" },
    { cle: "reel_couverture_fourchette_80", libelle: "Couverture fourchette 80 %", pct: true },
  ],
};

function TableMetriques({ nom, metriques }: { nom: string; metriques: Record<string, number> }) {
  const { t } = useLangue();
  const lignes = (METRIQUES[nom] ?? []).filter((l) => metriques[l.cle] !== undefined);
  if (!lignes.length) return null;
  const f = (v: number | undefined, l: Ligne) => (v === undefined ? "—" : l.pct ? `${(v * 100).toFixed(0)} %` : v.toFixed(3));
  return (
    <div className="mt-4">
      <p className="mb-1.5 text-xs font-semibold text-foret-800/60">{t("modeles.evaluation")}</p>
      <table className="w-full text-sm" dir="ltr">
        <tbody>
          {lignes.map((l) => {
            const v = metriques[l.cle];
            const ref = l.reference ? metriques[l.reference] : undefined;
            const mieux = ref === undefined ? undefined : l.bas ? v < ref : v > ref;
            return (
              <tr key={l.cle} className="border-t border-sable-100">
                <td className="py-1.5 text-foret-800/80">{l.libelle}</td>
                <td className={cn("py-1.5 text-end font-semibold tabular-nums", mieux === false ? "text-attention" : "text-foret-900")}>{f(v, l)}</td>
                <td className="py-1.5 text-end text-xs tabular-nums text-foret-800/50">
                  {ref !== undefined && `${t("modeles.persistance")} ${f(ref, l)}`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function PageModeles() {
  const { t } = useLangue();
  const session = useSession();
  const role = session.data?.role;
  const modeles = useModeles();
  const metriques = useMetriques(role === "admin");

  return (
    <>
      <EnTetePage titre={t("modeles.titre")} intro={t("modeles.intro")} icone={<BrainCircuit className="size-6" />} />

      {modeles.isPending ? (
        <div className="grid gap-4 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Squelette key={i} className="h-52" />
          ))}
        </div>
      ) : modeles.error ? (
        <EtatErreur erreur={modeles.error} reessayer={() => modeles.refetch()} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          {modeles.data.map((m, i) => {
            const info = INFOS[m.nom] ?? { cle: "nav.modeles" as Cle, icone: Gauge, couleur: "#216744" };
            const ok = m.porte_qualite === "passee";
            return (
              <motion.article
                key={m.nom}
                initial={{ opacity: 0, y: 14 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.07 }}
                className="relative overflow-hidden rounded-3xl border border-sable-200/70 bg-white p-6 shadow-[0_12px_32px_-20px_rgb(15_46_32/0.3)]"
              >
                <span className="absolute inset-x-0 top-0 h-1" style={{ background: info.couleur }} />
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span className="grid size-11 place-items-center rounded-2xl text-white" style={{ background: info.couleur }}>
                      <info.icone className="size-5" />
                    </span>
                    <div>
                      <p className="titre text-lg font-bold text-foret-900">{t(info.cle)}</p>
                      <p className="font-mono text-xs text-foret-800/60">
                        {m.nom} · v{m.version}
                      </p>
                    </div>
                  </div>
                  <span dir="ltr" className="rounded-full bg-foret-900 px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide text-white">@champion</span>
                </div>
                <dl className="mt-5 grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <dt className="text-xs text-foret-800/55">{t("modeles.outil")}</dt>
                    <dd className="font-semibold text-foret-900">{m.outil}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-foret-800/55">{t("modeles.execution")}</dt>
                    <dd className="font-mono text-[13px] font-semibold text-foret-900" dir="ltr">{m.execution ?? "—"}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-foret-800/55">{t("modeles.service")}</dt>
                    <dd className="font-semibold text-foret-900">{m.service}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-foret-800/55">{t("modeles.chargeLe")}</dt>
                    <dd className="font-semibold text-foret-900" dir="ltr">{m.charge_le}</dd>
                  </div>
                </dl>
                <TableMetriques nom={m.nom} metriques={m.metriques ?? {}} />
                {m.porte_qualite && (
                  <p className={cn("mt-4 flex items-start gap-2 rounded-xl p-3 text-xs leading-relaxed", ok ? "bg-foret-50 text-foret-800" : "bg-amber-50 text-attention")}>
                    {ok ? <BadgeCheck className="mt-0.5 size-4 shrink-0" /> : <BadgeAlert className="mt-0.5 size-4 shrink-0" />}
                    <span>
                      {t(ok ? "modeles.porte.passee" : "modeles.porte.refusee")}
                      {m.params?.porte_qualite && <span className="block font-mono opacity-70" dir="ltr">{m.params.porte_qualite}</span>}
                    </span>
                  </p>
                )}
              </motion.article>
            );
          })}
        </div>
      )}

      {role === "admin" && (
        <Carte className="mt-6" delai={0.2}>
          <TitreCarte titre={t("modeles.latence")} sousTitre={t("modeles.latenceIntro")} icone={<Timer className="size-4.5" />} />
          {metriques.isPending ? (
            <Squelette className="h-40" />
          ) : metriques.error ? (
            <EtatErreur erreur={metriques.error} />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-start text-xs uppercase tracking-wide text-foret-800/55">
                    <th className="py-2 text-start font-semibold">{t("modeles.route")}</th>
                    <th className="py-2 text-end font-semibold">{t("modeles.requetes")}</th>
                    <th className="py-2 text-end font-semibold">p50</th>
                    <th className="py-2 text-end font-semibold">p95</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(metriques.data)
                    .filter(([r]) => r.includes("predict") || r.includes("alertes"))
                    .map(([route, m]) => (
                      <tr key={route} className="border-t border-sable-100">
                        <td className="py-2.5 font-mono text-xs text-foret-900">{route}</td>
                        <td className="py-2.5 text-end tabular-nums">{m.n}</td>
                        <td className="py-2.5 text-end tabular-nums">{m.p50_ms} ms</td>
                        <td className={cn("py-2.5 text-end font-semibold tabular-nums", m.p95_ms > 200 ? "text-attention" : "text-foret-700")}>{m.p95_ms} ms</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </Carte>
      )}
    </>
  );
}
