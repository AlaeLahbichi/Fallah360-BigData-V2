// Éléments graphiques du thème : logo (feuille + goutte), vagues animées, collines et champs.
import Image from "next/image";
import { cn } from "@/lib/utils";

/** L'emblème du logo (le fermier et ses champs) sur une pastille blanche. */
export function Logo({ className, clair = false }: { className?: string; clair?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-white p-1",
        clair ? "shadow-lg shadow-black/15" : "ring-1 ring-sable-200",
        className,
      )}
    >
      <Image src="/embleme.png" alt="" width={480} height={313} className="h-auto w-full" priority />
    </span>
  );
}

/** Le logo complet, avec le nom et la devise : à poser sur un fond clair. */
export function LogoComplet({ className }: { className?: string }) {
  return <Image src="/logo.png" alt="Fallah 360" width={1000} height={746} className={cn("h-32 w-auto", className)} priority />;
}

/** Trois couches de vagues qui défilent à des vitesses différentes. */
export function Vagues({ className, couleurs = ["#a7dbf1", "#34a3d4", "#0f6a97"] }: { className?: string; couleurs?: string[] }) {
  const vague = "M0 40 Q 150 0 300 40 T 600 40 T 900 40 T 1200 40 V 100 H 0 Z";
  return (
    <div className={cn("pointer-events-none absolute inset-x-0 bottom-0 h-28 overflow-hidden", className)} aria-hidden>
      {couleurs.map((c, i) => (
        <svg
          key={c}
          viewBox="0 0 1200 100"
          preserveAspectRatio="none"
          className={cn("absolute bottom-0 h-full w-[200%]", i === 1 ? "animate-vague-rapide" : "animate-vague-lente")}
          style={{ opacity: 0.35 + i * 0.25, bottom: `${-i * 10}px`, animationDelay: `${-i * 3}s` }}
        >
          <path d={vague} fill={c} />
        </svg>
      ))}
    </div>
  );
}

/** Collines, rangs de cultures, soleil : illustration de l'écran de connexion. */
export function Paysage({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 600 360" className={className} aria-hidden>
      <defs>
        <linearGradient id="colline1" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#4d9e70" />
          <stop offset="1" stopColor="#216744" />
        </linearGradient>
        <linearGradient id="colline2" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#7cbd95" />
          <stop offset="1" stopColor="#2f8155" />
        </linearGradient>
      </defs>
      <g className="animate-flotte" style={{ transformOrigin: "470px 80px" }}>
        <circle cx="470" cy="80" r="38" fill="#f0a83a" opacity=".9" />
        <circle cx="470" cy="80" r="56" fill="#f0a83a" opacity=".15" />
      </g>
      <path d="M0 230 C 120 170 240 200 330 215 S 520 170 600 190 V360 H0Z" fill="url(#colline2)" opacity=".85" />
      <path d="M0 270 C 140 230 260 260 360 250 S 520 220 600 245 V360 H0Z" fill="url(#colline1)" />
      {Array.from({ length: 9 }).map((_, i) => (
        <path key={i} d={`M${-40 + i * 80} 360 Q ${60 + i * 60} 300 ${160 + i * 50} 268`} stroke="#aed8bc" strokeOpacity=".35" strokeWidth="2" fill="none" />
      ))}
      {[90, 150, 210, 420, 500].map((x, i) => (
        <g key={x} className="animate-pousse" style={{ transformOrigin: `${x}px 262px`, animationDelay: `${i * 0.3}s` }}>
          <path d={`M${x} 262 v-22`} stroke="#d6c08f" strokeWidth="2" />
          <ellipse cx={x} cy={236} rx="3.5" ry="8" fill="#e5d7b5" />
          <ellipse cx={x - 5} cy={246} rx="3" ry="6" fill="#e5d7b5" transform={`rotate(-25 ${x - 5} 246)`} />
          <ellipse cx={x + 5} cy={246} rx="3" ry="6" fill="#e5d7b5" transform={`rotate(25 ${x + 5} 246)`} />
        </g>
      ))}
    </svg>
  );
}
