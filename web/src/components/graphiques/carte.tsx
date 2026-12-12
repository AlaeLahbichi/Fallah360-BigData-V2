"use client";

// Carte du Souss-Massa et du Tensift : stations de pluie et de débit (gouttes), barrages (carrés).
// Fond OpenStreetMap. Chargée seulement dans le navigateur (Leaflet utilise window).
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import Link from "next/link";
import { useEffect } from "react";
import { MapContainer, Marker, Popup, TileLayer, useMap } from "react-leaflet";
import { useLangue } from "@/lib/i18n";
import { BARRAGES, STATIONS, STATIONS_DEBIT, type Barrage, type StationDebit, type StationPluie } from "@/lib/lieux";

function icone(html: string) {
  return L.divIcon({ html, className: "", iconSize: [34, 34], iconAnchor: [17, 17], popupAnchor: [0, -14] });
}

const GOUTTE = (couleur: string) =>
  icone(`<div style="position:relative;width:34px;height:34px">
    <span style="position:absolute;inset:0;border-radius:9999px;background:${couleur};opacity:.25;animation:pulse-carte 2.4s ease-out infinite"></span>
    <span style="position:absolute;inset:7px;border-radius:9999px;background:${couleur};border:3px solid #fff;box-shadow:0 4px 10px rgb(0 0 0/.25)"></span></div>`);
const CARRE = icone(`<div style="width:34px;height:34px;display:grid;place-items:center">
    <span style="width:20px;height:20px;border-radius:6px;background:#216744;border:3px solid #fff;box-shadow:0 4px 10px rgb(0 0 0/.25)"></span></div>`);

/** Leaflet ne voit pas les changements de taille de son conteneur : on le prévient. */
function SuivreTaille() {
  const carte = useMap();
  useEffect(() => {
    const obs = new ResizeObserver(() => carte.invalidateSize());
    obs.observe(carte.getContainer());
    return () => obs.disconnect();
  }, [carte]);
  return null;
}

export type InfoLieu = { titre: string; ligne: string; couleur?: string };

export default function CarteRegion({ infos }: { infos: Partial<Record<StationPluie | Barrage, InfoLieu>> }) {
  const { langue } = useLangue();
  return (
    <div className="h-full w-full overflow-hidden rounded-2xl" dir="ltr">
      <style>{`@keyframes pulse-carte{0%{transform:scale(.6);opacity:.5}100%{transform:scale(1.6);opacity:0}}`}</style>
      <MapContainer center={[30.5, -8.9]} zoom={7} scrollWheelZoom={false} className="h-full w-full">
        <SuivreTaille />
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          className="tuiles-douces"
        />
        {(Object.keys(STATIONS) as StationPluie[]).map((s) => {
          const l = STATIONS[s];
          const info = infos[s];
          return (
            <Marker key={s} position={[l.lat, l.lon]} icon={GOUTTE(info?.couleur ?? "#1684b8")}>
              <Popup>
                <p style={{ fontWeight: 700, margin: 0 }}>{langue === "ar" ? l.nomAr : l.nom}</p>
                <p style={{ margin: "2px 0 6px", opacity: 0.7 }}>{langue === "ar" ? l.detailAr : l.detail}</p>
                {info && <p style={{ margin: 0 }}>{info.ligne}</p>}
                {STATIONS_DEBIT.includes(s as StationDebit) && <Link href="/eau">→ M2</Link>}
              </Popup>
            </Marker>
          );
        })}
        {(Object.keys(BARRAGES) as Barrage[]).map((b) => {
          const l = BARRAGES[b];
          const info = infos[b];
          return (
            <Marker key={b} position={[l.lat, l.lon]} icon={CARRE}>
              <Popup>
                <p style={{ fontWeight: 700, margin: 0 }}>{langue === "ar" ? l.nomAr : l.nom}</p>
                <p style={{ margin: "2px 0 6px", opacity: 0.7 }}>{langue === "ar" ? l.detailAr : l.detail}</p>
                {info && <p style={{ margin: 0 }}>{info.ligne}</p>}
                <Link href="/eau?onglet=barrages">→ M4</Link>
              </Popup>
            </Marker>
          );
        })}
      </MapContainer>
    </div>
  );
}
