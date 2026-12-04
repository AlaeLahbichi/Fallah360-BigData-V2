"use client";

import { BadgeAlert, BadgeCheck, BrainCircuit, CloudSun, Droplets, Gauge, Lock, RefreshCw, Timer, Waves, Wheat } from "lucide-react";
import { motion } from "motion/react";
import { Bouton, Carte, EnTetePage, EtatErreur, Squelette, TitreCarte } from "@/components/ui";
import { useMetriques, useModeles, useRecharger, useSession } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const INFOS: Record<string, { cle: Cle; icone: typeof CloudSun; couleur: string }> = {
  m1_saison: { cle: "modeles.m1", icone: CloudSun, couleur: "#d97706" },
  m2_debit: { cle: "modeles.m2", icone: Waves, couleur: "#1684b8" },
  m3_rendement: { cle: "modeles.m3", icone: Wheat, couleur: "#2f8155" },
  m4_barrages: { cle: "modeles.m4", icone: Droplets, couleur: "#10557a" },
};

export default function PageModeles() {
  const { t } = useLangue();
  const session = useSession();
  const role = session.data?.role;
  const autorise = role === "conseiller" || role === "admin";
  const modeles = useModeles(autorise);
  const metriques = useMetriques(role === "admin");
  const recharger = useRecharger();

  if (session.data && !autorise)
    return (
      <Carte className="mx-auto mt-10 max-w-lg text-center">
        <Lock className="mx-auto mb-3 size-10 text-sable-300" />
        <p className="text-foret-900">{t("modeles.reserve")}</p>
      </Carte>
    );

  return (
    <>
      <EnTetePage titre={t("modeles.titre")} intro={t("modeles.intro")} icone={<BrainCircuit className="size-6" />} />

      {role === "admin" && (
        <div className="mb-6 flex flex-wrap items-center gap-3">
          <Bouton onClick={() => recharger.mutate()} disabled={recharger.isPending}>
            <RefreshCw className={cn("size-4", recharger.isPending && "animate-spin")} />
            {t("modeles.recharger")}
          </Bouton>
          {recharger.isSuccess && <span className="text-sm font-medium text-foret-600">✓ {t("modeles.recharge")}</span>}
          {recharger.error && <EtatErreur erreur={recharger.error} />}
        </div>
      )}

      {modeles.isPending ? (
        <div className="grid gap-4 md:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <Squelette key={i} className="h-52" />
          ))}
        </div>
      ) : modeles.error ? (
        <EtatErreur erreur={modeles.error} reessayer={() => modeles.refetch()} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {modeles.data.map((m, i) => {
            const info = INFOS[m.nom] ?? { cle: "nav.modeles" as Cle, icone: Gauge, couleur: "#216744" };
            const ok = m.porte_qualite && !m.porte_qualite.startsWith("échec");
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
                {m.porte_qualite && (
                  <p className={cn("mt-4 flex items-start gap-2 rounded-xl p-3 text-xs leading-relaxed", ok ? "bg-foret-50 text-foret-800" : "bg-amber-50 text-attention")}>
                    {ok ? <BadgeCheck className="mt-0.5 size-4 shrink-0" /> : <BadgeAlert className="mt-0.5 size-4 shrink-0" />}
                    <span dir="ltr">{m.porte_qualite}</span>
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
