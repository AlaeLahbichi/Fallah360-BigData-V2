"use client";

// M2 et M4 : jauge de crue, courbe de débit (fourchette + médiane + observé), réservoir animé, série de réserve.
import { motion } from "motion/react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import type { ReponseBarrage, ReponseDebit } from "@/lib/api/client";
import { useLangue } from "@/lib/i18n";
import { formatDate, formatNombre, pct } from "@/lib/utils";

/** Demi-cercle : probabilité de crue. */
export function JaugeCrue({ p }: { p: number }) {
  const { langue } = useLangue();
  const r = 70;
  const long = Math.PI * r;
  const couleur = p >= 0.5 ? "#b42318" : p >= 0.2 ? "#d97706" : "#1684b8";
  return (
    <div className="relative mx-auto w-52" dir="ltr">
      <svg viewBox="0 0 180 100" className="w-full">
        <path d="M20 90 A70 70 0 0 1 160 90" fill="none" stroke="#f1e9d6" strokeWidth="16" strokeLinecap="round" />
        <motion.path
          d="M20 90 A70 70 0 0 1 160 90"
          fill="none"
          stroke={couleur}
          strokeWidth="16"
          strokeLinecap="round"
          strokeDasharray={long}
          initial={{ strokeDashoffset: long }}
          animate={{ strokeDashoffset: long * (1 - Math.max(p, 0.01)) }}
          transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1] }}
        />
      </svg>
      <div className="absolute inset-x-0 bottom-0 text-center">
        <p className="titre text-3xl font-bold tabular-nums" style={{ color: couleur }}>
          {p < 0.01 ? "< 1 %" : pct(p, langue)}
        </p>
      </div>
    </div>
  );
}

/** Réservoir : l'eau monte jusqu'au taux de remplissage, avec une vague qui ondule en surface. */
export function Reservoir({ taux, className, petit = false }: { taux: number; className?: string; petit?: boolean }) {
  const niveau = Math.min(Math.max(taux, 0), 100);
  const couleur = niveau < 20 ? "#d97706" : "#1684b8";
  return (
    <div className={className} dir="ltr">
      <div className={`relative overflow-hidden rounded-[28px] border-4 border-white bg-eau-50 shadow-inner ring-1 ring-sable-200 ${petit ? "h-28 w-24" : "h-56 w-44"}`}>
        <motion.div
          className="absolute inset-x-0 bottom-0"
          initial={{ height: "0%" }}
          animate={{ height: `${niveau}%` }}
          transition={{ duration: 1.4, ease: [0.22, 1, 0.36, 1] }}
          style={{ background: `linear-gradient(180deg, ${couleur}cc, ${couleur})` }}
        >
          <svg viewBox="0 0 400 20" preserveAspectRatio="none" className="animate-vague-rapide absolute -top-2.5 left-0 h-3 w-[200%]">
            <path d="M0 10 Q 50 0 100 10 T 200 10 T 300 10 T 400 10 V20 H0Z" fill={couleur} fillOpacity={0.8} />
          </svg>
        </motion.div>
        {[25, 50, 75].map((g) => (
          <span key={g} className="absolute end-0 h-px w-3 bg-foret-900/20" style={{ bottom: `${g}%` }} />
        ))}
        <div className="absolute inset-0 grid place-items-center">
          <span className={`titre font-bold tabular-nums drop-shadow ${petit ? "text-lg" : "text-3xl"} ${niveau > 55 ? "text-white" : "text-foret-900"}`}>
            {formatNombre(niveau, 0)}%
          </span>
        </div>
      </div>
    </div>
  );
}

type PointDebit = { date: string; bande: [number, number]; q50: number; observe?: number };

function InfoBulleDebit({ active, payload }: { active?: boolean; payload?: { payload: PointDebit }[] }) {
  const { t, langue } = useLangue();
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-xl border border-sable-200 bg-white px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-semibold text-foret-900">{formatDate(d.date, langue)}</p>
      <p className="text-foret-800">
        {t("eau.debitMedian")} : <b className="tabular-nums">{formatNombre(d.q50, 2, langue)} m³/s</b>
      </p>
      <p className="text-foret-800/70">
        {t("commun.fourchette")} : {formatNombre(d.bande[0], 2, langue)} – {formatNombre(d.bande[1], 2, langue)}
      </p>
      {d.observe !== undefined && (
        <p className="text-foret-800">
          {t("commun.observe")} : <b className="tabular-nums">{formatNombre(d.observe, 2, langue)} m³/s</b>
        </p>
      )}
    </div>
  );
}

export function CourbeDebit({ donnees }: { donnees: ReponseDebit[] }) {
  const { langue } = useLangue();
  const points: PointDebit[] = [...donnees]
    .sort((a, b) => a.date_prevue.localeCompare(b.date_prevue))
    .map((d) => ({ date: d.date_prevue, bande: [d.debit_m3s.q10, d.debit_m3s.q90], q50: d.debit_m3s.q50, observe: d.observe?.debit_m3s }));
  return (
    <div className="h-64 w-full" dir="ltr">
      <ResponsiveContainer>
        <ComposedChart data={points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <defs>
            <linearGradient id="bande-debit" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#34a3d4" stopOpacity={0.35} />
              <stop offset="1" stopColor="#34a3d4" stopOpacity={0.1} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="#e5d7b5" strokeOpacity={0.5} />
          <XAxis dataKey="date" tickLine={false} axisLine={false} fontSize={11} tickFormatter={(d) => formatDate(d, langue, true)} minTickGap={16} />
          <YAxis tickLine={false} axisLine={false} fontSize={11} width={48} />
          <Tooltip content={<InfoBulleDebit />} />
          <Area dataKey="bande" stroke="none" fill="url(#bande-debit)" animationDuration={900} />
          <Line dataKey="q50" stroke="#0f6a97" strokeWidth={2} dot={false} animationDuration={1100} />
          <Scatter dataKey="observe" fill="#081a12" stroke="#fff" strokeWidth={1.5} r={4} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

type PointReserve = { date: string; bande: [number, number]; prevue: number; observee?: number | null; capacite: number };

function InfoBulleReserve({ active, payload }: { active?: boolean; payload?: { payload: PointReserve }[] }) {
  const { t, langue } = useLangue();
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-xl border border-sable-200 bg-white px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-semibold text-foret-900">{formatDate(d.date, langue)}</p>
      <p className="text-foret-800">
        {t("commun.prevu")} : <b className="tabular-nums">{formatNombre(d.prevue, 2, langue)} Mm³</b>
      </p>
      <p className="text-foret-800/70">
        {t("commun.fourchette")} : {formatNombre(d.bande[0], 2, langue)} – {formatNombre(d.bande[1], 2, langue)}
      </p>
      {d.observee != null && (
        <p className="text-foret-800">
          {t("commun.observe")} : <b className="tabular-nums">{formatNombre(d.observee, 2, langue)} Mm³</b>
        </p>
      )}
    </div>
  );
}

export function CourbeReserve({ donnees }: { donnees: ReponseBarrage[] }) {
  const { langue } = useLangue();
  const points: PointReserve[] = [...donnees]
    .sort((a, b) => a.date_prevue.localeCompare(b.date_prevue))
    .map((d) => ({ date: d.date_prevue, bande: [d.fourchette_mm3.bas, d.fourchette_mm3.haut], prevue: d.reserve_j7_mm3, observee: d.reserve_j7_observee_mm3, capacite: d.capacite_mm3 }));
  return (
    <div className="h-64 w-full" dir="ltr">
      <ResponsiveContainer>
        <ComposedChart data={points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
          <defs>
            <linearGradient id="bande-reserve" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#2f8155" stopOpacity={0.3} />
              <stop offset="1" stopColor="#2f8155" stopOpacity={0.08} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="#e5d7b5" strokeOpacity={0.5} />
          <XAxis dataKey="date" tickLine={false} axisLine={false} fontSize={11} tickFormatter={(d) => formatDate(d, langue, true)} minTickGap={16} />
          <YAxis tickLine={false} axisLine={false} fontSize={11} width={48} domain={["auto", "auto"]} />
          <Tooltip content={<InfoBulleReserve />} />
          <Area dataKey="bande" stroke="none" fill="url(#bande-reserve)" animationDuration={900} />
          <Line dataKey="prevue" stroke="#216744" strokeWidth={2} dot={false} animationDuration={1100} />
          <Scatter dataKey="observee" fill="#081a12" stroke="#fff" strokeWidth={1.5} r={4} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function LegendeSerie({ couleur, bande }: { couleur: string; bande: string }) {
  const { t } = useLangue();
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-foret-800/70">
      <span className="inline-flex items-center gap-1.5">
        <span className="h-0.5 w-4 rounded-full" style={{ backgroundColor: couleur }} />
        {t("commun.prevu")}
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-4 rounded-sm" style={{ backgroundColor: bande }} />
        {t("commun.fourchette")}
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="size-2.5 rounded-full bg-foret-950" />
        {t("commun.observe")}
      </span>
    </div>
  );
}
