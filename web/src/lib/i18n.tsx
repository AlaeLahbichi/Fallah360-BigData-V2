"use client";

// Langues de la plateforme : français (par défaut) et arabe (de droite à gauche).
// Chaque texte de l'interface a une clé ; le compilateur vérifie que l'arabe a toutes les clés du français.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

const fr = {
  "app.nom": "Fellah360",
  "app.sousTitre": "HydroTwin · Souss-Massa & Tensift",
  "app.slogan": "Anticiper la pluie, l'eau et les récoltes.",

  "nav.accueil": "Tableau de bord",
  "nav.eau": "Eau & barrages",
  "nav.flux": "Flux en direct",
  "nav.alertes": "Alertes",
  "nav.modeles": "Modèles",
  "nav.deconnexion": "Se déconnecter",
  "nav.langue": "العربية",

  "role.agriculteur": "Agriculteur",
  "role.conseiller": "Conseiller agricole",
  "role.admin": "Administrateur",

  "connexion.titre": "Bienvenue",
  "connexion.intro": "Connectez-vous pour consulter les prévisions de votre région.",
  "connexion.profil": "Je suis",
  "connexion.motDePasse": "Mot de passe",
  "connexion.bouton": "Se connecter",
  "connexion.encours": "Connexion…",
  "connexion.atout1": "Flux temps réel : Kafka et Spark Structured Streaming",
  "connexion.atout2": "Débit des oueds et risque de crue pour demain",
  "connexion.atout3": "Réserve des barrages à 7 jours",
  "connexion.atout4": "Alertes crue et réserve basse, par e-mail et sur le téléphone",

  "commun.chargement": "Chargement…",
  "commun.reessayer": "Réessayer",
  "commun.modele": "Modèle",
  "commun.version": "version",
  "commun.observe": "Observé",
  "commun.prevu": "Prévu",
  "commun.fourchette": "Fourchette",
  "commun.station": "Station",
  "commun.date": "Date",
  "commun.saison": "Saison",
  "commun.voirTout": "Tout voir",
  "commun.aucun": "Rien à afficher",
  "commun.commentLire": "Comment lire ?",
  "commun.porteOk": "Porte de qualité passée",
  "commun.porteEchec": "Porte de qualité non passée",
  "commun.horsLigne": "Pas de connexion à l'API : vérifiez qu'elle est lancée (port 8000).",

  "assistant.onglet": "Assistant IA",
  "assistant.titre": "Assistant Fellah360",
  "assistant.sousTitre": "IA · interroge les modèles M2 et M4",
  "assistant.bonjour": "Bonjour ! Comment puis-je vous aider ?",
  "assistant.intro": "Choisissez une question : je vous demande la station, la culture ou la date, puis j'interroge le modèle et je vous explique sa réponse.",
  "assistant.questions": "Questions possibles",
  "assistant.autre": "Autre question",
  "assistant.autreAide": "Écrivez librement, en français, en arabe ou en darija.",
  "assistant.placeholder": "Écrivez votre question…",
  "assistant.envoyer": "Envoyer",
  "assistant.nouvelle": "Nouvelle conversation",
  "assistant.fermer": "Fermer l'assistant",
  "assistant.reflexion": "J'interroge les modèles…",
  "assistant.redigePar": "Rédigé par l'assistant IA",
  "assistant.resumeAuto": "Résumé automatique · IA indisponible",
  "assistant.voir": "Voir le détail",
  "assistant.chercher": "Rechercher…",
  "assistant.valider": "Valider",
  "assistant.garantie": "Les chiffres viennent des modèles M2 et M4 ; l'IA ne fait que les expliquer.",
  "assistant.erreur": "Message non envoyé : {erreur}",
  "assistant.suite": "Pour aller plus loin",

  "accueil.bonjour": "Bonjour",
  "accueil.intro": "Voici l'état de la région aujourd'hui, d'après les derniers relevés disponibles.",
  "accueil.carte": "Carte des stations et des barrages",
  "accueil.carteIntro": "Cliquez sur un point pour voir sa dernière prévision.",
  "accueil.kpiCrue": "Crue demain · Aït Melloul",
  "accueil.kpiBarrage": "Lalla Takerkoust à J+7",
  "accueil.kpiAlertes": "Alertes actives",
  "accueil.raccourcis": "Accès rapides",
  "accueil.dernieresAlertes": "Dernières alertes",


  "eau.mois": "Mois",
  "eau.reserveFinMois": "Réserve prévue fin {m}",
  "eau.reserveReelleFinMois": "Réserve réelle fin {m}",
  "eau.derniereReserve": "Dernière réserve publiée : {v} Mm³ le {d}",
  "eau.trajectoire": "La réserve jusqu'à fin {m}",
  "eau.trajectoireIntro": "Une courbe par scénario, de 7 en 7 jours depuis la dernière réserve publiée.",
  "eau.pluieApres": "Pluie après le {d} : {v} mm",
  "eau.aideEnCours": "Le modèle prévoit la réserve à 7 jours. Pour un mois plus lointain, ses prévisions sont enchaînées semaine après semaine : l'incertitude grandit à chaque pas. Il a appris sur un réservoir simulé : prenez ces chiffres comme un ordre de grandeur.",

  "eau.titre": "Eau & barrages",
  "eau.intro": "Débit des oueds pour demain (M2) et réserve des barrages dans 7 jours (M4).",
  "eau.ongletDebit": "Débit des oueds",
  "eau.ongletBarrages": "Barrages",
  "eau.risqueCrue": "Risque de crue demain",
  "eau.crueOui": "Crue probable",
  "eau.crueNon": "Pas de crue prévue",
  "eau.debitPrevu": "Débit prévu le {d}",
  "eau.debitMedian": "Débit médian",
  "eau.serie": "Les 14 derniers jours",
  "eau.serieIntro": "Zone bleue : fourchette prévue (10 % – 90 %). Ligne : débit médian prévu. Points : débit observé.",
  "eau.reserveJ7": "Réserve prévue le {d}",
  "eau.remplissage": "Remplissage",
  "eau.capacite": "Capacité",
  "eau.aujourdhui": "Aujourd'hui",
  "eau.serieBarrage": "Réserve sur 3 semaines",
  "eau.choisirBarrage": "Choisissez un barrage",


  "alertes.titre": "Alertes",
  "alertes.intro": "Écrites par le flux Spark : règles de risque appliquées à chaque prévision M2 et M4.",
  "alertes.tous": "Toutes",
  "alertes.crue": "Crue",
  "alertes.reserve_basse": "Réserve basse",
  "alertes.baisse_rapide": "Baisse rapide",
  "alertes.niveau.critique": "Critique",
  "alertes.niveau.vigilance": "Vigilance",
  "alertes.niveau.information": "Information",
  "alertes.source.reel": "mesure réelle",
  "alertes.source.simule": "mesure simulée",
  "alertes.aucune": "Aucune alerte pour ce filtre. Tout va bien.",

  "modeles.titre": "Modèles en service",
  "modeles.intro": "Modèles Spark MLlib @champion du registre MLflow, servis par le backend Spark, avec leur évaluation.",
  "modeles.outil": "Outil",
  "modeles.execution": "Exécution",
  "modeles.service": "Service",
  "modeles.chargeLe": "Chargé le",
  "modeles.latence": "Temps de réponse de l'API",
  "modeles.latenceIntro": "Mesuré sur les requêtes reçues depuis le démarrage de l'API.",
  "modeles.route": "Point d'accès",
  "modeles.requetes": "Requêtes",
  "modeles.reserve": "Cette page est réservée aux conseillers et aux administrateurs.",
  "modeles.m2": "Débit de J+1",
  "modeles.crue": "Crue de J+1",
  "modeles.evaluation": "Évaluation (jeu de test)",
  "modeles.persistance": "persistance",
  "modeles.porte.passee": "Porte de qualité passée : promu @champion",
  "modeles.porte.refusee": "Porte de qualité refusée",

  "flux.titre": "Flux en direct",
  "flux.intro": "Chaque jour rejoué dans Kafka est traité par Spark Structured Streaming : mesure, prévision M2 / M4, alertes.",
  "flux.inactif": "Le flux n'a encore rien produit : lancez « make streaming » puis « make produire ».",
  "flux.previsions": "Prévisions écrites",
  "flux.periode": "Jours traités",
  "flux.maj": "Dernier micro-lot",
  "flux.dernieres": "Dernière prévision par lieu",
  "flux.agregats": "Fenêtres glissantes de 7 jours",
  "flux.lieu": "Lieu",
  "flux.jourJ": "Jour J",
  "flux.mesure": "Mesure",
  "flux.prevu": "Prévu",
  "flux.fourchette": "Fourchette",
  "flux.risque": "Crue / remplissage",
  "flux.source": "Source",
  "flux.serie": "Prévu et observé",
  "flux.alertes": "Dernières alertes du flux",
  "flux.moyen": "Moyenne",
  "flux.max": "Max",
  "flux.variation": "Variation",
  "flux.jours": "Jours",
  "modeles.m4": "Barrages",

  "erreur.titre": "Quelque chose n'a pas marché",
  "erreur.session": "Votre session a expiré. Reconnectez-vous.",
} as const;

export type Cle = keyof typeof fr;

const ar: Record<Cle, string> = {
  "app.nom": "فلاح 360",
  "app.sousTitre": "هيدروتوين · سوس ماسة وتانسيفت",
  "app.slogan": "توقّع المطر والماء والمحاصيل.",

  "nav.accueil": "لوحة القيادة",
  "nav.eau": "الماء والسدود",
  "nav.flux": "التدفق المباشر",
  "nav.alertes": "التنبيهات",
  "nav.modeles": "النماذج",
  "nav.deconnexion": "تسجيل الخروج",
  "nav.langue": "Français",

  "role.agriculteur": "فلاح",
  "role.conseiller": "مستشار فلاحي",
  "role.admin": "مسؤول",

  "connexion.titre": "مرحباً",
  "connexion.intro": "سجّل الدخول للاطلاع على توقعات منطقتك.",
  "connexion.profil": "أنا",
  "connexion.motDePasse": "كلمة المرور",
  "connexion.bouton": "دخول",
  "connexion.encours": "جارٍ الدخول…",
  "connexion.atout1": "تدفق لحظي: Kafka و Spark Structured Streaming",
  "connexion.atout2": "صبيب الأودية وخطر الفيضان ليوم غد",
  "connexion.atout3": "مخزون السدود بعد 7 أيام",
  "connexion.atout4": "تنبيهات الفيضان وانخفاض المخزون عبر البريد والهاتف",

  "commun.chargement": "جارٍ التحميل…",
  "commun.reessayer": "أعد المحاولة",
  "commun.modele": "النموذج",
  "commun.version": "الإصدار",
  "commun.observe": "المُلاحَظ",
  "commun.prevu": "المتوقع",
  "commun.fourchette": "المجال",
  "commun.station": "المحطة",
  "commun.date": "التاريخ",
  "commun.saison": "الموسم",
  "commun.voirTout": "عرض الكل",
  "commun.aucun": "لا شيء للعرض",
  "commun.commentLire": "كيف أقرأ هذا؟",
  "commun.porteOk": "اجتاز بوابة الجودة",
  "commun.porteEchec": "لم يجتز بوابة الجودة",
  "commun.horsLigne": "لا اتصال بالواجهة البرمجية: تحقق من تشغيلها (المنفذ 8000).",

  "assistant.onglet": "المساعد الذكي",
  "assistant.titre": "مساعد فلاح360",
  "assistant.sousTitre": "ذكاء اصطناعي · يستشير النموذجين M2 وM4",
  "assistant.bonjour": "مرحبا! كيف يمكنني مساعدتك؟",
  "assistant.intro": "اختر سؤالا: سأطلب منك المحطة أو الزراعة أو التاريخ، ثم أستشير النموذج وأشرح لك جوابه.",
  "assistant.questions": "أسئلة ممكنة",
  "assistant.autre": "سؤال آخر",
  "assistant.autreAide": "اكتب بحرية، بالفرنسية أو العربية أو الدارجة.",
  "assistant.placeholder": "اكتب سؤالك…",
  "assistant.envoyer": "إرسال",
  "assistant.nouvelle": "محادثة جديدة",
  "assistant.fermer": "إغلاق المساعد",
  "assistant.reflexion": "أستشير النماذج…",
  "assistant.redigePar": "كتبه المساعد الذكي",
  "assistant.resumeAuto": "ملخص تلقائي · الذكاء الاصطناعي غير متاح",
  "assistant.voir": "عرض التفاصيل",
  "assistant.chercher": "بحث…",
  "assistant.valider": "تأكيد",
  "assistant.garantie": "الأرقام من النموذجين M2 وM4؛ الذكاء الاصطناعي يشرحها فقط.",
  "assistant.erreur": "لم يُرسل السؤال: {erreur}",
  "assistant.suite": "للمزيد",

  "accueil.bonjour": "مرحباً",
  "accueil.intro": "هذه حالة المنطقة اليوم حسب آخر القياسات المتوفرة.",
  "accueil.carte": "خريطة المحطات والسدود",
  "accueil.carteIntro": "انقر على نقطة لرؤية آخر توقع لها.",
  "accueil.kpiCrue": "فيضان الغد · أيت ملول",
  "accueil.kpiBarrage": "للا تكركوست بعد 7 أيام",
  "accueil.kpiAlertes": "تنبيهات نشطة",
  "accueil.raccourcis": "وصول سريع",
  "accueil.dernieresAlertes": "آخر التنبيهات",


  "eau.mois": "الشهر",
  "eau.reserveFinMois": "المخزون المتوقع نهاية {m}",
  "eau.reserveReelleFinMois": "المخزون الحقيقي نهاية {m}",
  "eau.derniereReserve": "آخر مخزون منشور: {v} مليون م³ يوم {d}",
  "eau.trajectoire": "المخزون حتى نهاية {m}",
  "eau.trajectoireIntro": "منحنى لكل سيناريو، كل 7 أيام منذ آخر مخزون منشور.",
  "eau.pluieApres": "الأمطار بعد {d}: {v} مم",
  "eau.aideEnCours": "يتوقع النموذج المخزون بعد 7 أيام. لشهر أبعد، تُسلسَل توقعاته أسبوعاً بعد أسبوع: يكبر عدم اليقين مع كل خطوة. تعلّم على سد مُحاكى: اعتبر هذه الأرقام رتبة مقدار.",

  "eau.titre": "الماء والسدود",
  "eau.intro": "صبيب الأودية ليوم غد (M2) ومخزون السدود بعد 7 أيام (M4).",
  "eau.ongletDebit": "صبيب الأودية",
  "eau.ongletBarrages": "السدود",
  "eau.risqueCrue": "خطر الفيضان غداً",
  "eau.crueOui": "فيضان محتمل",
  "eau.crueNon": "لا فيضان متوقع",
  "eau.debitPrevu": "الصبيب المتوقع يوم {d}",
  "eau.debitMedian": "الصبيب الوسيط",
  "eau.serie": "آخر 14 يوماً",
  "eau.serieIntro": "المنطقة الزرقاء: المجال المتوقع (10٪ – 90٪). الخط: الصبيب الوسيط المتوقع. النقاط: الصبيب المُلاحَظ.",
  "eau.reserveJ7": "المخزون المتوقع يوم {d}",
  "eau.remplissage": "نسبة الملء",
  "eau.capacite": "السعة",
  "eau.aujourdhui": "اليوم",
  "eau.serieBarrage": "المخزون خلال 3 أسابيع",
  "eau.choisirBarrage": "اختر سداً",


  "alertes.titre": "التنبيهات",
  "alertes.intro": "يكتبها تدفق Spark: قواعد الخطر مطبقة على كل توقع M2 و M4.",
  "alertes.tous": "الكل",
  "alertes.crue": "فيضان",
  "alertes.reserve_basse": "مخزون منخفض",
  "alertes.baisse_rapide": "انخفاض سريع",
  "alertes.niveau.critique": "حرج",
  "alertes.niveau.vigilance": "يقظة",
  "alertes.niveau.information": "معلومة",
  "alertes.source.reel": "قياس حقيقي",
  "alertes.source.simule": "قياس محاكى",
  "alertes.aucune": "لا توجد تنبيهات لهذا الاختيار. كل شيء على ما يرام.",

  "modeles.titre": "النماذج في الخدمة",
  "modeles.intro": "نماذج Spark MLlib البطلة في سجل MLflow، يقدمها خادم Spark، مع تقييمها.",
  "modeles.outil": "الأداة",
  "modeles.execution": "التنفيذ",
  "modeles.service": "الخدمة",
  "modeles.chargeLe": "حُمّل في",
  "modeles.latence": "زمن استجابة الواجهة البرمجية",
  "modeles.latenceIntro": "مقاس على الطلبات المستلمة منذ تشغيل الواجهة.",
  "modeles.route": "نقطة الوصول",
  "modeles.requetes": "الطلبات",
  "modeles.reserve": "هذه الصفحة مخصصة للمستشارين والمسؤولين.",
  "modeles.m2": "صبيب اليوم الموالي",
  "modeles.crue": "فيضان اليوم الموالي",
  "modeles.evaluation": "التقييم (مجموعة الاختبار)",
  "modeles.persistance": "الاستمرارية",
  "modeles.porte.passee": "اجتاز بوابة الجودة: مُرقّى @champion",
  "modeles.porte.refusee": "لم يجتز بوابة الجودة",

  "flux.titre": "التدفق المباشر",
  "flux.intro": "كل يوم يعاد إرساله في Kafka يعالجه Spark Structured Streaming: قياس، توقع M2 / M4، تنبيهات.",
  "flux.inactif": "لم ينتج التدفق شيئاً بعد: شغّل « make streaming » ثم « make produire ».",
  "flux.previsions": "التوقعات المكتوبة",
  "flux.periode": "الأيام المعالجة",
  "flux.maj": "آخر دفعة",
  "flux.dernieres": "آخر توقع لكل موقع",
  "flux.agregats": "نوافذ منزلقة من 7 أيام",
  "flux.lieu": "الموقع",
  "flux.jourJ": "اليوم",
  "flux.mesure": "القياس",
  "flux.prevu": "المتوقع",
  "flux.fourchette": "المجال",
  "flux.risque": "فيضان / امتلاء",
  "flux.source": "المصدر",
  "flux.serie": "المتوقع والملاحظ",
  "flux.alertes": "آخر تنبيهات التدفق",
  "flux.moyen": "المعدل",
  "flux.max": "الأقصى",
  "flux.variation": "التغير",
  "flux.jours": "الأيام",
  "modeles.m4": "السدود",

  "erreur.titre": "حدث خطأ ما",
  "erreur.session": "انتهت الجلسة. سجّل الدخول من جديد.",
};

export type Langue = "fr" | "ar";
const DICTIONNAIRES: Record<Langue, Record<Cle, string>> = { fr, ar };

type Contexte = { langue: Langue; changer: (l: Langue) => void; t: (cle: Cle, vars?: Record<string, string | number>) => string };
const LangueContexte = createContext<Contexte | null>(null);

export function FournisseurLangue({ children }: { children: ReactNode }) {
  const [langue, setLangue] = useState<Langue>("fr");

  useEffect(() => {
    const enregistree = window.localStorage.getItem("f360-langue");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- lecture unique du choix enregistré
    if (enregistree === "ar" || enregistree === "fr") setLangue(enregistree);
  }, []);

  useEffect(() => {
    document.documentElement.lang = langue;
    document.documentElement.dir = langue === "ar" ? "rtl" : "ltr";
  }, [langue]);

  // enregistré seulement sur un choix de l'utilisateur (un effet l'écraserait au premier rendu)
  const changer = useCallback((l: Langue) => {
    window.localStorage.setItem("f360-langue", l);
    setLangue(l);
  }, []);

  const t = useCallback(
    (cle: Cle, vars?: Record<string, string | number>) => {
      let texte = DICTIONNAIRES[langue][cle] ?? fr[cle];
      if (vars) for (const [k, v] of Object.entries(vars)) texte = texte.replaceAll(`{${k}}`, String(v));
      return texte;
    },
    [langue],
  );

  const valeur = useMemo(() => ({ langue, changer, t }), [langue, changer, t]);
  return <LangueContexte.Provider value={valeur}>{children}</LangueContexte.Provider>;
}

export function useLangue() {
  const c = useContext(LangueContexte);
  if (!c) throw new Error("useLangue doit être utilisé dans FournisseurLangue");
  return c;
}

export { fr as TEXTES_FR, ar as TEXTES_AR };
