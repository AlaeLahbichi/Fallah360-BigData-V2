import type { Metadata } from "next";
import { Bricolage_Grotesque, IBM_Plex_Sans_Arabic, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";

const corps = Plus_Jakarta_Sans({ variable: "--font-corps", subsets: ["latin"] });
const titre = Bricolage_Grotesque({ variable: "--font-titre-latin", subsets: ["latin"] });
const arabe = IBM_Plex_Sans_Arabic({ variable: "--font-arabe", subsets: ["arabic"], weight: ["400", "500", "600", "700"] });

export const metadata: Metadata = {
  title: { default: "Fellah360 · HydroTwin", template: "%s · Fellah360" },
  description: "Prévisions de débit, de crue et de réserve des barrages (Spark) pour le Souss-Massa et le Tensift.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr" dir="ltr" className={`${corps.variable} ${titre.variable} ${arabe.variable} h-full`} suppressHydrationWarning>
      <body className="fond-grain min-h-full">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
