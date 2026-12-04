"use client";

// M3 : écart de rendement prévu par saison (barres) et observé (points).
import { Bar, CartesianGrid, Cell, ComposedChart, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import type { ReponseRendement } from "@/lib/api/client";
import { useLangue } from "@/lib/i18n";
import { formatNombre } from "@/lib/utils";

type Point = { saison: number; prevu: number; observe?: number; bas: number; haut: number };

function InfoBulle({ active, payload }: { active?: boolean; payload?: { payload: Point }[] }) {
  const { t, langue } = useLangue();
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  const signe = (v: number) => `${v > 0 ? "+" : ""}${formatNombre(v, 1, langue)} %`;
  return (
    <div className="rounded-xl border border-sable-200 bg-white px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-semibold text-foret-900">{t("saison.saisonDe", { a: d.saison, b: d.saison + 1 })}</p>
      <p className="text-foret-800">
        {t("commun.prevu")} : <b className="tabular-nums">{signe(d.prevu)}</b>
      </p>
      <p className="text-foret-800/70">
        {t("commun.fourchette")} : {signe(d.bas)} → {signe(d.haut)}
      </p>
      {d.observe !== undefined && (
        <p className="text-foret-800">
          {t("commun.observe")} : <b className="tabular-nums">{signe(d.observe)}</b>
        </p>
      )}
    </div>
  );
}

export function SerieRendement({ donnees }: { donnees: ReponseRendement[] }) {
  const points: Point[] = [...donnees]
    .sort((a, b) => a.saison - b.saison)
    .map((d) => ({ saison: d.saison, prevu: d.ecart_rendement_pct, observe: d.observe?.ecart_rendement_pct, bas: d.fourchette_pct.bas, haut: d.fourchette_pct.haut }));
  return (
    <div className="h-72 w-full" dir="ltr">
      <ResponsiveContainer>
        <ComposedChart data={points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="#e5d7b5" strokeOpacity={0.5} />
          <XAxis dataKey="saison" tickLine={false} axisLine={false} fontSize={11} />
          <YAxis tickLine={false} axisLine={false} fontSize={11} width={48} tickFormatter={(v) => `${v}%`} />
          <ReferenceLine y={0} stroke="#16412d" strokeOpacity={0.4} />
          <Tooltip content={<InfoBulle />} cursor={{ fill: "rgb(229 215 181 / 0.25)" }} />
          <Bar dataKey="prevu" radius={[4, 4, 4, 4]} maxBarSize={28} animationDuration={900}>
            {points.map((p) => (
              <Cell key={p.saison} fill={p.prevu >= 0 ? "#2f8155" : "#d97706"} />
            ))}
          </Bar>
          <Scatter dataKey="observe" fill="#081a12" stroke="#fff" strokeWidth={1.5} r={4} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
