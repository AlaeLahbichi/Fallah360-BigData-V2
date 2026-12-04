"use client";

import { ArrowRight, CloudSun, Droplets, Eye, EyeOff, Languages, Loader2, ShieldCheck, Sprout, Tractor, UserCog, Waves, Wheat } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState, type FormEvent } from "react";
import { Logo, LogoComplet, Paysage, Vagues } from "@/components/decor";
import { classeSaisie } from "@/components/ui";
import { messageErreur } from "@/lib/api/client";
import { useLangue, type Cle } from "@/lib/i18n";
import type { Role } from "@/lib/session";
import { cn } from "@/lib/utils";

const PROFILS: { role: Role; icone: typeof Tractor }[] = [
  { role: "agriculteur", icone: Tractor },
  { role: "conseiller", icone: Sprout },
  { role: "admin", icone: UserCog },
];

// Version de test : mots de passe fournis au lancement (NEXT_PUBLIC_MDP_TEST_<PROFIL>, lus dans .env par
// `make web-demo`). Vides par défaut : rien n'est écrit dans le code, et une version normale ne remplit rien.
// (Accès littéraux obligatoires : Next.js ne remplace que process.env.NEXT_PUBLIC_… écrit en entier.)
const MDP_TEST: Record<Role, string> = {
  agriculteur: process.env.NEXT_PUBLIC_MDP_TEST_AGRICULTEUR ?? "",
  conseiller: process.env.NEXT_PUBLIC_MDP_TEST_CONSEILLER ?? "",
  admin: process.env.NEXT_PUBLIC_MDP_TEST_ADMIN ?? "",
};

const ATOUTS: { cle: Cle; icone: typeof CloudSun }[] = [
  { cle: "connexion.atout1", icone: CloudSun },
  { cle: "connexion.atout2", icone: Waves },
  { cle: "connexion.atout3", icone: Droplets },
  { cle: "connexion.atout4", icone: Wheat },
];

export default function PageConnexion() {
  const { t, langue, changer } = useLangue();
  const [profil, setProfil] = useState<Role>("agriculteur");
  const [motDePasse, setMotDePasse] = useState(MDP_TEST.agriculteur);
  const [voir, setVoir] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- message unique après expiration de session
    if (new URLSearchParams(window.location.search).has("expiree")) setErreur(t("erreur.session"));
  }, [t]);

  /** Choisir un profil remplit son mot de passe (version de test seulement). */
  function choisirProfil(role: Role) {
    setProfil(role);
    setErreur(null);
    if (MDP_TEST[role]) setMotDePasse(MDP_TEST[role]);
  }

  async function connecter(e: FormEvent) {
    e.preventDefault();
    setEnvoi(true);
    setErreur(null);
    try {
      const r = await fetch("/api/session", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ utilisateur: profil, mot_de_passe: motDePasse }),
      });
      if (!r.ok) {
        setErreur(messageErreur(r.status, await r.json().catch(() => ({}))));
        return;
      }
      window.location.assign("/");
    } catch {
      setErreur(t("commun.horsLigne"));
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.1fr_1fr]">
      {/* --- côté illustration --------------------------------------------------------------- */}
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-foret-900 via-foret-800 to-eau-800 p-12 text-white lg:flex lg:flex-col">
        <div className="pointer-events-none absolute -top-32 -start-32 size-96 rounded-full bg-foret-500/30 blur-3xl" />
        <div className="pointer-events-none absolute top-1/3 -end-24 size-80 rounded-full bg-eau-400/25 blur-3xl" />

        <div className="relative flex items-center gap-3">
          <Logo clair className="h-16 w-24" />
          <div>
            <p className="titre text-2xl font-bold">{t("app.nom")}</p>
            <p className="text-sm text-foret-200/80">{t("app.sousTitre")}</p>
          </div>
        </div>

        <motion.h1
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
          className="relative mt-16 max-w-lg text-5xl font-bold leading-[1.05]"
        >
          {t("app.slogan")}
        </motion.h1>

        <ul className="relative mt-10 space-y-3">
          {ATOUTS.map((a, i) => (
            <motion.li
              key={a.cle}
              initial={{ opacity: 0, x: -16 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: 0.25 + i * 0.1, duration: 0.5 }}
              className="flex items-center gap-3 text-white/85"
            >
              <span className="grid size-9 place-items-center rounded-xl bg-white/10 ring-1 ring-white/15">
                <a.icone className="size-4.5" />
              </span>
              {t(a.cle)}
            </motion.li>
          ))}
        </ul>

        <Paysage className="pointer-events-none absolute inset-x-0 bottom-0 w-full opacity-90" />
        <Vagues className="h-20" couleurs={["#34a3d4", "#1684b8", "#10557a"]} />
      </section>

      {/* --- formulaire --------------------------------------------------------------------- */}
      <section className="relative flex flex-col justify-center px-6 py-12 sm:px-12">
        <button
          onClick={() => changer(langue === "fr" ? "ar" : "fr")}
          className="absolute top-6 end-6 inline-flex items-center gap-2 rounded-xl border border-sable-200 bg-white px-3 py-2 text-sm text-foret-800 hover:border-foret-300"
        >
          <Languages className="size-4" /> {t("nav.langue")}
        </button>

        <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }} className="mx-auto w-full max-w-md">
          <LogoComplet className="mx-auto mb-8 h-36 sm:h-44" />

          <h2 className="text-3xl font-bold text-foret-900">{t("connexion.titre")} 👋</h2>
          <p className="mt-2 text-foret-800/70">{t("connexion.intro")}</p>

          <form onSubmit={connecter} className="mt-8 space-y-6">
            <fieldset>
              <legend className="mb-2 text-xs font-semibold uppercase tracking-wide text-foret-800/60">{t("connexion.profil")}</legend>
              <div className="grid grid-cols-3 gap-2">
                {PROFILS.map(({ role, icone: Icone }) => {
                  const actif = profil === role;
                  return (
                    <button
                      type="button"
                      key={role}
                      onClick={() => choisirProfil(role)}
                      aria-pressed={actif}
                      className={cn(
                        "relative flex flex-col items-center gap-2 rounded-2xl border px-2 py-4 text-xs font-semibold transition",
                        actif ? "border-foret-500 bg-foret-50 text-foret-800 shadow-sm" : "border-sable-200 bg-white text-foret-800/70 hover:border-foret-300",
                      )}
                    >
                      <Icone className={cn("size-6 transition", actif ? "text-foret-600" : "text-foret-800/40")} />
                      {t(`role.${role}` as Cle)}
                      {actif && <motion.span layoutId="profil" className="absolute inset-0 rounded-2xl ring-2 ring-foret-500/60" />}
                    </button>
                  );
                })}
              </div>
            </fieldset>

            <label className="block">
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wide text-foret-800/60">{t("connexion.motDePasse")}</span>
              <div className="relative">
                <input
                  type={voir ? "text" : "password"}
                  value={motDePasse}
                  onChange={(e) => setMotDePasse(e.target.value)}
                  required
                  autoComplete="current-password"
                  className={cn(classeSaisie, "h-12 pe-12")}
                  name="mot_de_passe"
                />
                <button type="button" onClick={() => setVoir((v) => !v)} className="absolute inset-y-0 end-0 grid w-12 place-items-center text-foret-800/50 hover:text-foret-800" aria-label="Afficher">
                  {voir ? <EyeOff className="size-4.5" /> : <Eye className="size-4.5" />}
                </button>
              </div>
            </label>

            {erreur && (
              <motion.p initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm text-alerte">
                {erreur}
              </motion.p>
            )}

            <button
              type="submit"
              disabled={envoi || !motDePasse}
              className="group flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-foret-700 to-eau-600 font-semibold text-white shadow-lg shadow-foret-700/20 transition hover:brightness-110 disabled:opacity-60"
            >
              {envoi ? <Loader2 className="size-5 animate-spin" /> : null}
              {envoi ? t("connexion.encours") : t("connexion.bouton")}
              {!envoi && <ArrowRight className="size-4 transition group-hover:translate-x-1 rtl:rotate-180 rtl:group-hover:-translate-x-1" />}
            </button>
          </form>

          <p className="mt-8 flex items-center gap-2 text-xs text-foret-800/50">
            <ShieldCheck className="size-4" /> JWT · API Fellah360 · localhost
          </p>
        </motion.div>
      </section>
    </div>
  );
}
