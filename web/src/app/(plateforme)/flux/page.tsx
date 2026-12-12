"use client";

// Flux en direct : ce que Spark Structured Streaming écrit dans gold (prévisions M2 / M4, alertes) et les
// agrégats sur 7 jours de silver. Rafraîchi toutes les 5 s pendant que le producteur rejoue les jours dans Kafka.
import { Activity, CalendarRange, Clock, Database, LineChart as IconeCourbe } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { LigneAlerte } from "@/components/alerte";
import { Badge, Carte, EnTetePage, EtatErreur, EtatVide, Segments, Squelette, TitreCarte } from "@/components/ui";
import type { Prevision } from "@/lib/api/client";
import { useAlertes, useFlux, usePrevisions } from "@/lib/api/requetes";
import { useLangue, type Cle } from "@/lib/i18n";
import { nomLieu } from "@/lib/lieux";
import { formatDate, formatNombre, pct } from "@/lib/utils";

function Indicateur({ icone, libelle, valeur }: { icone: ReactNode; libelle: string; valeur: string }) {
  return (
    <Carte className="flex items-center gap-4">
      <span className="grid size-11 place-items-center rounded-2xl bg-foret-50 text-foret-700">{icone}</span>
      <div>
        <p className="text-xs text-foret-800/60">{libelle}</p>
        <p className="titre text-xl font-bold tabular-nums text-foret-900" dir="ltr">
          {valeur}
        </p>
      </div>
    </Carte>
  );
}

function Serie({ modele, lieu }: { modele: "M2" | "M4"; lieu: string }) {
  const { t, langue } = useLangue();
  const serie = usePrevisions(modele, lieu);
  if (serie.isPending) return <Squelette className="h-64" />;
  if (serie.error) return <EtatErreur erreur={serie.error} />;
  if (!serie.data.length) return <EtatVide message={t("flux.inactif")} />;
  const donnees = serie.data.map((p) => ({
    date: p.date_prevue,
    prevu: p.valeur_prevue,
    bande: [p.bas ?? p.valeur_prevue, p.haut ?? p.valeur_prevue],
    observe: p.observe ?? undefined,
  }));
  const unite = modele === "M2" ? "m³/s" : "Mm³";
  return (
    <div className="h-64" dir="ltr">
      <ResponsiveContainer>
        <ComposedChart data={donnees} margin={{ top: 8, right: 8, bottom: 0, left: -8 }}>
          <CartesianGrid stroke="#f1e9d6" vertical={false} />
          <XAxis dataKey="date" tickFormatter={(d) => formatDate(d, langue, true)} tick={{ fontSize: 11 }} minTickGap={24} />
          <YAxis tick={{ fontSize: 11 }} width={48} />
          <Tooltip
            formatter={(v, nom) => [
              Array.isArray(v) ? v.map((x) => formatNombre(Number(x), 2)).join(" – ") : `${formatNombre(Number(v), 2)} ${unite}`,
              nom,
            ]}
            labelFormatter={(d) => formatDate(String(d), langue)}
          />
          <Area dataKey="bande" name={t("flux.fourchette")} fill="#1684b8" fillOpacity={0.15} stroke="none" isAnimationActive={false} />
          <Line dataKey="prevu" name={t("flux.prevu")} stroke="#1684b8" strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line dataKey="observe" name={t("flux.serie")} stroke="#0f2e20" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

function LignePrevision({ p }: { p: Prevision }) {
  const { t, langue } = useLangue();
  const unite = p.modele === "M2" ? "m³/s" : "Mm³";
  const risque =
    p.modele === "M2" ? `${pct(p.probabilite_crue ?? 0, langue)}${p.crue_prevue ? " ⚠" : ""}` : `${formatNombre(p.taux_prevu_pct ?? 0, 0, langue)} %`;
  return (
    <tr className="border-t border-sable-100">
      <td className="py-2.5 font-semibold text-foret-900">
        {nomLieu(p.lieu, langue)} <span className="text-xs font-normal text-foret-800/50">{p.modele}</span>
      </td>
      <td className="py-2.5 tabular-nums" dir="ltr">
        {p.date}
      </td>
      <td className="py-2.5 text-end tabular-nums" dir="ltr">
        {formatNombre(p.valeur_j ?? 0, 2, langue)}
      </td>
      <td className="py-2.5 text-end font-semibold tabular-nums" dir="ltr">
        {formatNombre(p.valeur_prevue, 2, langue)} {unite}
      </td>
      <td className="py-2.5 text-end text-xs tabular-nums text-foret-800/60" dir="ltr">
        {formatNombre(p.bas ?? 0, 2, langue)} – {formatNombre(p.haut ?? 0, 2, langue)}
      </td>
      <td className="py-2.5 text-end tabular-nums">{risque}</td>
      <td className="py-2.5 text-end">
        <Badge ton={p.source === "reel" ? "vert" : "neutre"}>{t(`alertes.source.${p.source}` as Cle)}</Badge>
      </td>
    </tr>
  );
}

export default function PageFlux() {
  const { t, langue } = useLangue();
  const flux = useFlux();
  const alertes = useAlertes();
  const [choix, setChoix] = useState<string>("M2|ait_melloul");
  const [modele, lieu] = choix.split("|") as ["M2" | "M4", string];

  return (
    <>
      <EnTetePage titre={t("flux.titre")} intro={t("flux.intro")} icone={<Activity className="size-6" />} />
      {flux.isPending ? (
        <Squelette className="h-40" />
      ) : flux.error ? (
        <EtatErreur erreur={flux.error} reessayer={() => flux.refetch()} />
      ) : !flux.data.actif ? (
        <Carte>
          <EtatVide message={t("flux.inactif")} />
        </Carte>
      ) : (
        <>
          <div className="mb-6 grid gap-4 md:grid-cols-3">
            <Indicateur icone={<Database className="size-5" />} libelle={t("flux.previsions")} valeur={formatNombre(flux.data.previsions, 0, langue)} />
            <Indicateur icone={<CalendarRange className="size-5" />} libelle={t("flux.periode")} valeur={`${flux.data.debut} → ${flux.data.fin}`} />
            <Indicateur icone={<Clock className="size-5" />} libelle={t("flux.maj")} valeur={(flux.data.mis_a_jour_le ?? "").slice(11, 19)} />
          </div>

          <Carte className="mb-6">
            <TitreCarte titre={t("flux.dernieres")} icone={<Activity className="size-4.5" />} />
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-xs uppercase tracking-wide text-foret-800/55">
                    <th className="py-2 text-start font-semibold">{t("flux.lieu")}</th>
                    <th className="py-2 text-start font-semibold">{t("flux.jourJ")}</th>
                    <th className="py-2 text-end font-semibold">{t("flux.mesure")}</th>
                    <th className="py-2 text-end font-semibold">{t("flux.prevu")}</th>
                    <th className="py-2 text-end font-semibold">{t("flux.fourchette")}</th>
                    <th className="py-2 text-end font-semibold">{t("flux.risque")}</th>
                    <th className="py-2 text-end font-semibold">{t("flux.source")}</th>
                  </tr>
                </thead>
                <tbody>
                  {flux.data.dernieres.map((p) => (
                    <LignePrevision key={`${p.modele}-${p.lieu}`} p={p} />
                  ))}
                </tbody>
              </table>
            </div>
          </Carte>

          <Carte className="mb-6">
            <TitreCarte titre={t("flux.serie")} icone={<IconeCourbe className="size-4.5" />} />
            <Segments
              id="serie-flux"
              className="mb-4"
              valeur={choix}
              onChange={setChoix}
              options={flux.data.dernieres.map((p) => ({ valeur: `${p.modele}|${p.lieu}`, libelle: `${p.modele} · ${nomLieu(p.lieu, langue)}` }))}
            />
            <Serie modele={modele} lieu={lieu} />
          </Carte>

          {flux.data.agregats_7j.length > 0 && (
            <Carte className="mb-6">
              <TitreCarte titre={t("flux.agregats")} icone={<CalendarRange className="size-4.5" />} />
              <div className="overflow-x-auto">
                <table className="w-full text-sm" dir="ltr">
                  <tbody>
                    {flux.data.agregats_7j.map((a) => (
                      <tr key={`${a.table}-${a.lieu}`} className="border-t border-sable-100">
                        <td className="py-2 font-semibold text-foret-900">{nomLieu(String(a.lieu), langue)}</td>
                        <td className="py-2 tabular-nums text-foret-800/70">
                          {String(a.debut)} → {String(a.fin)}
                        </td>
                        {a.table === "agregats_debits_7j" ? (
                          <>
                            <td className="py-2 text-end tabular-nums">
                              {t("flux.moyen")} {formatNombre(Number(a.debit_moyen_m3s), 2, langue)} m³/s
                            </td>
                            <td className="py-2 text-end tabular-nums">
                              {t("flux.max")} {formatNombre(Number(a.debit_max_m3s), 2, langue)} m³/s
                            </td>
                          </>
                        ) : (
                          <>
                            <td className="py-2 text-end tabular-nums">{formatNombre(Number(a.reserve_fin_mm3), 2, langue)} Mm³</td>
                            <td className="py-2 text-end tabular-nums">
                              {t("flux.variation")} {formatNombre(Number(a.variation_mm3), 2, langue)} Mm³
                            </td>
                          </>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Carte>
          )}

          <Carte>
            <TitreCarte titre={t("flux.alertes")} />
            {alertes.data && alertes.data.length > 0 ? (
              <ul className="space-y-3">
                {alertes.data.slice(0, 5).map((a, i) => (
                  <LigneAlerte key={a.id ?? i} alerte={a} index={i} />
                ))}
              </ul>
            ) : (
              <EtatVide message={t("alertes.aucune")} />
            )}
          </Carte>
        </>
      )}
    </>
  );
}
