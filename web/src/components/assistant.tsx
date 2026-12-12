"use client";

// Assistant Fellah360 : onglet en bas de page qui ouvre une discussion avec le LLM (POST /assistant).
// Le LLM n'invente aucun chiffre : il appelle les modèles M2 et M4 de l'API (backend Spark). Quand une information manque
// (station, barrage, date…), l'API renvoie une « demande » avec les choix possibles, affichés ici en boutons.
import {
  ArrowUp,
  BellRing,
  Bot,
  CalendarDays,
  ChevronRight,
  CloudRain,
  Droplets,
  ExternalLink,
  History,
  Loader2,
  MessageSquarePlus,
  PencilLine,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
  Waves,
  Wheat,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, deballer, type S } from "@/lib/api/client";
import { useLangue } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type Reponse = S["ReponseAssistant"];
type DemandeInfo = S["DemandeInfo"];
type Fiche = S["Fiche"];
type Message = { id: string; role: "user" | "assistant"; texte: string; reponse?: Reponse; erreur?: boolean };
type Envoi = { texte: string; action?: { outil: string; parametres: Record<string, unknown> } };

const CLE_STOCKAGE = "f360-assistant";
const ICONES: Record<string, typeof CloudRain> = {
  pluie: CloudRain,
  crue: Waves,
  barrage: Droplets,
  culture: Wheat,
  alerte: BellRing,
  historique: History,
};

// code couleur de la plateforme (globals.css) : classes de saison, eau, états
const TONS: Record<string, { barre: string; texte: string }> = {
  seche: { barre: "bg-seche", texte: "text-amber-700" },
  normale: { barre: "bg-normale", texte: "text-teal-700" },
  humide: { barre: "bg-humide", texte: "text-blue-700" },
  eau: { barre: "bg-eau-500", texte: "text-eau-700" },
  ok: { barre: "bg-foret-500", texte: "text-foret-700" },
  attention: { barre: "bg-attention", texte: "text-attention" },
  alerte: { barre: "bg-alerte", texte: "text-alerte" },
  info: { barre: "bg-info", texte: "text-info" },
  neutre: { barre: "bg-sable-300", texte: "text-foret-800" },
};
const ton = (t?: string | null) => TONS[t ?? "neutre"] ?? TONS.neutre;
const nouvelId = () => Math.random().toString(36).slice(2, 10);
const sansAccents = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");

/** **gras** et puces « • » : le seul formatage que le LLM a le droit d'utiliser. */
function TexteRiche({ texte }: { texte: string }) {
  return (
    <div className="space-y-1.5">
      {texte.split("\n").map((l, i) => {
        if (!l.trim()) return <div key={i} className="h-0.5" />;
        const puce = /^\s*[•\-*]\s+/.test(l);
        const contenu = l
          .replace(/^\s*[•\-*]\s+/, "")
          .split(/(\*\*[^*]+\*\*)/g)
          .map((m, j) =>
            m.startsWith("**") && m.endsWith("**") ? (
              <strong key={j} className="font-semibold text-foret-950">
                {m.slice(2, -2)}
              </strong>
            ) : (
              <Fragment key={j}>{m}</Fragment>
            ),
          );
        return puce ? (
          <p key={i} className="flex gap-2 ps-1">
            <span className="mt-[9px] size-1.5 shrink-0 rounded-full bg-foret-400" />
            <span>{contenu}</span>
          </p>
        ) : (
          <p key={i}>{contenu}</p>
        );
      })}
    </div>
  );
}

function CarteFiche({ fiche }: { fiche: Fiche }) {
  const { t } = useLangue();
  const repartition = fiche.lignes.find((l) => l.segments)?.segments;
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="overflow-hidden rounded-2xl border border-sable-200/80 bg-white shadow-[0_8px_24px_-16px_rgb(15_46_32/0.35)]"
    >
      <div className="flex items-start justify-between gap-3 border-b border-sable-100 bg-gradient-to-r from-foret-50 to-eau-50 px-4 py-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-foret-900">{fiche.titre}</p>
          {fiche.sous_titre && <p className="mt-0.5 text-xs text-foret-800/65">{fiche.sous_titre}</p>}
        </div>
        <span className="shrink-0 rounded-lg bg-white px-2 py-1 text-[11px] font-bold text-foret-700 ring-1 ring-foret-200" title={fiche.version ?? undefined}>
          {fiche.modele}
        </span>
      </div>
      <div className="space-y-3 px-4 py-3">
        {fiche.lignes.map((l, i) => (
          <div key={i}>
            <div className="flex items-baseline justify-between gap-3">
              <span className="shrink-0 text-xs font-medium text-foret-800/70">{l.libelle}</span>
              <span className={cn("text-end text-sm font-bold", ton(l.ton).texte)}>{l.valeur}</span>
            </div>
            {l.segments && (
              <div className="mt-1.5 flex h-2.5 gap-0.5 overflow-hidden rounded-full">
                {l.segments.map((s) => (
                  <motion.span
                    key={s.ton}
                    initial={{ width: 0 }}
                    animate={{ width: `${Math.max(s.part * 100, 2)}%` }}
                    transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
                    className={cn("h-full", ton(s.ton).barre)}
                    title={`${s.libelle} ${(s.part * 100).toFixed(0)} %`}
                  />
                ))}
              </div>
            )}
            {l.part != null && !l.segments && (
              <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-sable-100">
                <motion.span
                  initial={{ width: 0 }}
                  animate={{ width: `${Math.min(l.part, 1) * 100}%` }}
                  transition={{ duration: 0.8, ease: [0.22, 1, 0.36, 1] }}
                  className={cn("block h-full rounded-full", ton(l.ton).barre)}
                />
              </div>
            )}
            {l.detail && <p className="mt-1 text-[11px] text-foret-800/55">{l.detail}</p>}
          </div>
        ))}
        {repartition && (
          <div className="flex gap-3 pt-0.5 text-[10px] text-foret-800/60">
            {repartition.map((s) => (
              <span key={s.ton} className="inline-flex items-center gap-1">
                <span className={cn("size-2 rounded-full", ton(s.ton).barre)} /> {s.libelle}
              </span>
            ))}
          </div>
        )}
      </div>
      {(fiche.note || fiche.lien) && (
        <div className="flex items-center justify-between gap-3 border-t border-sable-100 bg-sable-50/50 px-4 py-2.5">
          {fiche.note ? <p className="text-[11px] leading-snug text-foret-800/60">{fiche.note}</p> : <span />}
          {fiche.lien && (
            <Link href={fiche.lien} className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-eau-700 hover:text-eau-600">
              {t("assistant.voir")} <ExternalLink className="size-3" />
            </Link>
          )}
        </div>
      )}
    </motion.div>
  );
}

/** Choix d'une information manquante : boutons, recherche (longues listes), date ou année. */
function Choix({ demande, choisir }: { demande: DemandeInfo; choisir: (valeur: string | number, libelle: string) => void }) {
  const { t } = useLangue();
  const [filtre, setFiltre] = useState("");
  const [saisie, setSaisie] = useState("");
  const opts = useMemo(() => demande.options ?? [], [demande.options]);
  const longue = opts.length > 10;
  const visibles = useMemo(() => {
    const f = sansAccents(filtre.trim());
    const l = f ? opts.filter((o) => sansAccents(o.libelle).includes(f)) : opts;
    return longue ? l.slice(0, 18) : l;
  }, [filtre, opts, longue]);
  const libre = demande.genre === "date" || demande.genre === "annee";

  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="mt-3 space-y-2.5">
      {longue && (
        <label className="flex items-center gap-2 rounded-xl border border-sable-200 bg-white px-3 py-2 focus-within:border-eau-400">
          <Search className="size-4 text-foret-800/40" />
          <input value={filtre} onChange={(e) => setFiltre(e.target.value)} placeholder={t("assistant.chercher")} className="w-full bg-transparent text-sm outline-none" />
        </label>
      )}
      <div className="flex flex-wrap gap-2">
        {visibles.map((o) => (
          <button
            key={String(o.valeur)}
            onClick={() => choisir(o.valeur, o.libelle)}
            className="rounded-xl border border-foret-200 bg-white px-3 py-1.5 text-sm font-medium text-foret-800 shadow-sm transition hover:-translate-y-px hover:border-foret-400 hover:bg-foret-50"
          >
            {o.libelle}
          </button>
        ))}
      </div>
      {libre && (
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!saisie) return;
            if (demande.genre === "annee") choisir(Number(saisie), `${saisie}-${Number(saisie) + 1}`);
            else choisir(saisie, saisie);
          }}
        >
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-eau-50 text-eau-700">
            <CalendarDays className="size-4" />
          </span>
          <input
            type={demande.genre === "date" ? "date" : "number"}
            min={demande.minimum?.slice(0, 10) ?? undefined}
            max={demande.maximum?.slice(0, 10) ?? undefined}
            value={saisie}
            onChange={(e) => setSaisie(e.target.value)}
            className="h-9 min-w-0 flex-1 rounded-xl border border-sable-200 bg-white px-3 text-sm outline-none focus:border-eau-400"
          />
          <button type="submit" disabled={!saisie} className="h-9 rounded-xl bg-foret-700 px-3 text-sm font-semibold text-white disabled:opacity-40">
            {t("assistant.valider")}
          </button>
        </form>
      )}
    </motion.div>
  );
}

function Bulle({ m, dernier, envoyer }: { m: Message; dernier: boolean; envoyer: (e: Envoi) => void }) {
  const { t } = useLangue();
  if (m.role === "user")
    return (
      <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="flex justify-end">
        <p className="max-w-[85%] rounded-2xl rounded-ee-md bg-gradient-to-br from-foret-700 to-eau-700 px-4 py-2.5 text-sm text-white shadow-md shadow-foret-900/10">{m.texte}</p>
      </motion.div>
    );

  const r = m.reponse;
  const d = r?.demande;
  const suggestions = r?.suggestions ?? [];
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="flex gap-2.5">
      <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-foret-600 to-eau-600 text-white shadow">
        <Sparkles className="size-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-3">
        <div className={cn("rounded-2xl rounded-ss-md border px-4 py-3 text-sm leading-relaxed", m.erreur ? "border-red-200 bg-red-50 text-alerte" : "border-sable-200/80 bg-white text-foret-900")}>
          <TexteRiche texte={m.texte} />
          {d && dernier && (
            <Choix demande={d} choisir={(valeur, libelle) => envoyer({ texte: libelle, action: { outil: d.outil, parametres: { ...d.parametres, [d.champ]: valeur } } })} />
          )}
        </div>
        {r?.fiches?.map((f, i) => <CarteFiche key={i} fiche={f} />)}
        {r && !d && (r.fiches?.length ?? 0) > 0 && (
          <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-foret-800/50">
            {r.source === "llm" ? <Bot className="size-3.5" /> : <ShieldCheck className="size-3.5" />}
            {r.source === "llm" ? t("assistant.redigePar") : t("assistant.resumeAuto")}
            <span className="text-foret-800/30">·</span> {(r.duree_ms / 1000).toFixed(1)} s
          </p>
        )}
        {dernier && suggestions.length > 0 && (
          <div className="space-y-1.5">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-foret-800/45">{t("assistant.suite")}</p>
            <div className="flex flex-wrap gap-1.5">
              {suggestions.map((s) => (
                <button
                  key={s.outil}
                  onClick={() => envoyer({ texte: s.libelle, action: { outil: s.outil, parametres: s.parametres ?? {} } })}
                  className="inline-flex items-center gap-1 rounded-full bg-eau-50 px-3 py-1.5 text-start text-xs font-medium text-eau-800 ring-1 ring-eau-200 transition hover:bg-eau-100"
                >
                  {s.libelle} <ChevronRight className="size-3 shrink-0 rtl:rotate-180" />
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </motion.div>
  );
}

function Accueil({ envoyer, ecrire }: { envoyer: (e: Envoi) => void; ecrire: () => void }) {
  const { t, langue } = useLangue();
  const etat = useQuery({
    queryKey: ["assistant", langue],
    queryFn: () => deballer(api.GET("/assistant", { params: { query: { langue } } })),
    staleTime: Infinity,
  });
  return (
    <div className="space-y-5">
      <div className="rounded-3xl bg-gradient-to-br from-foret-50 via-white to-eau-50 p-5 ring-1 ring-sable-200/70">
        <p className="titre text-xl font-bold text-foret-900">{t("assistant.bonjour")} 👋</p>
        <p className="mt-1.5 text-sm leading-relaxed text-foret-800/70">{t("assistant.intro")}</p>
      </div>
      <div>
        <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-foret-800/45">{t("assistant.questions")}</p>
        <div className="grid gap-2">
          {etat.isPending && [0, 1, 2, 3].map((i) => <div key={i} className="h-14 animate-pulse rounded-2xl bg-sable-100" />)}
          {etat.data?.questions.map((q, i) => {
            const Icone = ICONES[q.icone] ?? Sparkles;
            return (
              <motion.button
                key={q.outil}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.04 * i }}
                onClick={() => envoyer({ texte: q.titre, action: { outil: q.outil, parametres: {} } })}
                className="group flex items-center gap-3 rounded-2xl border border-sable-200/80 bg-white px-3.5 py-3 text-start shadow-sm transition hover:border-foret-300 hover:shadow-md"
              >
                <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-foret-50 text-foret-600 transition group-hover:bg-foret-600 group-hover:text-white">
                  <Icone className="size-[18px]" />
                </span>
                <span className="flex-1 text-sm font-medium text-foret-900">{q.titre}</span>
                <span className="shrink-0 rounded-md bg-sable-50 px-1.5 py-0.5 text-[10px] font-bold text-foret-700 ring-1 ring-sable-200">{q.modele}</span>
              </motion.button>
            );
          })}
          <button onClick={ecrire} className="flex items-center gap-3 rounded-2xl border border-dashed border-eau-300 bg-eau-50/50 px-3.5 py-3 text-start transition hover:bg-eau-50">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-eau-600 text-white">
              <PencilLine className="size-[18px]" />
            </span>
            <span className="flex-1">
              <span className="block text-sm font-semibold text-eau-800">{t("assistant.autre")}</span>
              <span className="block text-xs text-eau-800/65">{t("assistant.autreAide")}</span>
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}

export function Assistant() {
  const { t, langue } = useLangue();
  const [ouvert, setOuvert] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [saisie, setSaisie] = useState("");
  const [envoi, setEnvoi] = useState(false);
  const fil = useRef<HTMLDivElement>(null);
  const zone = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    try {
      const garde = sessionStorage.getItem(CLE_STOCKAGE);
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reprise unique de la conversation de l'onglet
      if (garde) setMessages(JSON.parse(garde) as Message[]);
    } catch {
      /* conversation illisible : on repart de zéro */
    }
  }, []);
  useEffect(() => {
    sessionStorage.setItem(CLE_STOCKAGE, JSON.stringify(messages.slice(-40)));
    fil.current?.scrollTo({ top: fil.current.scrollHeight, behavior: "smooth" });
  }, [messages, envoi]);
  useEffect(() => {
    const echap = (e: KeyboardEvent) => e.key === "Escape" && setOuvert(false);
    window.addEventListener("keydown", echap);
    return () => window.removeEventListener("keydown", echap);
  }, []);

  async function envoyer({ texte, action }: Envoi) {
    if (envoi || !texte.trim()) return;
    const question: Message = { id: nouvelId(), role: "user", texte: texte.trim() };
    const historique = [...messages, question];
    setMessages(historique);
    setSaisie("");
    setEnvoi(true);
    try {
      const r = await deballer(
        api.POST("/assistant", {
          body: {
            langue,
            action: action ?? null,
            messages: historique
              .filter((m) => !m.erreur)
              .slice(-12)
              .map((m) => ({ role: m.role, contenu: m.texte.slice(0, 3900) })),
          },
        }),
      );
      setMessages((ms) => [...ms, { id: nouvelId(), role: "assistant", texte: r.texte, reponse: r }]);
    } catch (e) {
      const erreur = e instanceof Error ? e.message : String(e);
      setMessages((ms) => [...ms, { id: nouvelId(), role: "assistant", texte: t("assistant.erreur", { erreur }), erreur: true }]);
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <>
      {/* onglet en bas de page */}
      <AnimatePresence>
        {!ouvert && (
          <motion.button
            key="onglet"
            initial={{ y: 80, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: 80, opacity: 0 }}
            transition={{ type: "spring", bounce: 0.3, duration: 0.6 }}
            onClick={() => setOuvert(true)}
            className="fixed bottom-5 end-5 z-40 flex items-center gap-3 rounded-full bg-gradient-to-r from-foret-800 via-foret-700 to-eau-700 py-2.5 ps-2.5 pe-5 text-white shadow-[0_18px_40px_-12px_rgb(15_46_32/0.6)] ring-1 ring-white/15 transition hover:-translate-y-0.5"
            aria-label={t("assistant.onglet")}
          >
            <span className="relative grid size-10 place-items-center rounded-full bg-white/15 ring-1 ring-white/25">
              <span className="absolute inset-0 animate-ping rounded-full bg-eau-300/30 [animation-duration:2.6s]" />
              <Sparkles className="relative size-5" />
            </span>
            <span className="text-sm font-semibold">{t("assistant.onglet")}</span>
          </motion.button>
        )}
      </AnimatePresence>

      {/* panneau de discussion : plein écran sur téléphone, fenêtre ancrée en bas sur ordinateur */}
      <AnimatePresence>
        {ouvert && (
          <motion.section
            key="panneau"
            role="dialog"
            aria-label={t("assistant.titre")}
            initial={{ opacity: 0, y: 40, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 40, scale: 0.97 }}
            transition={{ type: "spring", bounce: 0.15, duration: 0.45 }}
            className="fixed inset-0 z-50 flex flex-col overflow-hidden bg-creme sm:inset-auto sm:bottom-5 sm:end-5 sm:h-[min(720px,calc(100dvh-2.5rem))] sm:w-[440px] sm:rounded-[28px] sm:shadow-[0_30px_80px_-20px_rgb(15_46_32/0.45)] sm:ring-1 sm:ring-sable-200"
          >
            <header className="relative overflow-hidden bg-gradient-to-br from-foret-900 via-foret-800 to-eau-800 p-4 text-white">
              <div className="pointer-events-none absolute -top-16 -end-10 size-44 rounded-full bg-eau-400/25 blur-2xl" />
              <div className="relative flex items-center gap-3">
                <span className="grid size-11 place-items-center rounded-2xl bg-white/12 ring-1 ring-white/20">
                  <Sparkles className="size-5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="titre font-bold leading-tight">{t("assistant.titre")}</p>
                  <p className="flex items-center gap-1.5 text-xs text-white/70">
                    <span className="size-1.5 rounded-full bg-emerald-400 shadow-[0_0_0_3px_rgb(52_211_153/0.25)]" /> {t("assistant.sousTitre")}
                  </p>
                </div>
                {messages.length > 0 && (
                  <button onClick={() => setMessages([])} className="rounded-xl p-2 text-white/70 transition hover:bg-white/10 hover:text-white" title={t("assistant.nouvelle")} aria-label={t("assistant.nouvelle")}>
                    <MessageSquarePlus className="size-5" />
                  </button>
                )}
                <button onClick={() => setOuvert(false)} className="rounded-xl p-2 text-white/70 transition hover:bg-white/10 hover:text-white" aria-label={t("assistant.fermer")}>
                  <X className="size-5" />
                </button>
              </div>
            </header>

            <div ref={fil} className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
              {messages.length === 0 ? (
                <Accueil envoyer={envoyer} ecrire={() => zone.current?.focus()} />
              ) : (
                messages.map((m, i) => <Bulle key={m.id} m={m} dernier={i === messages.length - 1 && !envoi} envoyer={envoyer} />)
              )}
              {envoi && (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-center gap-2.5">
                  <span className="grid size-8 place-items-center rounded-xl bg-gradient-to-br from-foret-600 to-eau-600 text-white">
                    <Loader2 className="size-4 animate-spin" />
                  </span>
                  <span className="flex items-center gap-2 rounded-2xl border border-sable-200/80 bg-white px-4 py-2.5 text-sm text-foret-800/70">
                    {t("assistant.reflexion")}
                    <span className="flex gap-1">
                      {[0, 1, 2].map((i) => (
                        <motion.span key={i} className="size-1.5 rounded-full bg-eau-500" animate={{ opacity: [0.25, 1, 0.25] }} transition={{ duration: 1, repeat: Infinity, delay: i * 0.2 }} />
                      ))}
                    </span>
                  </span>
                </motion.div>
              )}
              {messages.at(-1)?.erreur && !envoi && (
                <button onClick={() => setMessages((ms) => ms.slice(0, -2))} className="mx-auto flex items-center gap-1.5 text-xs font-semibold text-eau-700">
                  <RotateCcw className="size-3.5" /> {t("commun.reessayer")}
                </button>
              )}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                envoyer({ texte: saisie });
              }}
              className="border-t border-sable-200/70 bg-white/80 px-3 pb-3 pt-2.5 backdrop-blur"
            >
              <div className="flex items-end gap-2 rounded-2xl border border-sable-200 bg-white p-1.5 ps-3.5 transition focus-within:border-eau-400 focus-within:ring-4 focus-within:ring-eau-100">
                <textarea
                  ref={zone}
                  value={saisie}
                  onChange={(e) => setSaisie(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      envoyer({ texte: saisie });
                    }
                  }}
                  rows={1}
                  maxLength={1500}
                  placeholder={t("assistant.placeholder")}
                  className="max-h-28 min-h-9 flex-1 resize-none bg-transparent py-2 text-sm outline-none placeholder:text-foret-800/40"
                />
                <button
                  type="submit"
                  disabled={envoi || !saisie.trim()}
                  className="grid size-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-foret-700 to-eau-600 text-white shadow transition hover:brightness-110 disabled:opacity-40"
                  aria-label={t("assistant.envoyer")}
                >
                  <ArrowUp className="size-4" />
                </button>
              </div>
              <p className="mt-1.5 flex items-center justify-center gap-1 text-center text-[10.5px] text-foret-800/45">
                <ShieldCheck className="size-3 shrink-0" /> {t("assistant.garantie")}
              </p>
            </form>
          </motion.section>
        )}
      </AnimatePresence>
    </>
  );
}
