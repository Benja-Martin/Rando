# Carte relief & pentes

Carte de randonnée installable sur téléphone : relief 3D, pentes et altitude en couleurs,
tracés GPX avec profil altimétrique, survol 3D animé sur les photos aériennes, suivi pendant la rando et météo, points d'intérêt,
zones téléchargeables pour un usage hors ligne.

- `index.html` : l'application (la bibliothèque MapLibre GL JS y est intégrée).
- `sw.js` : garde l'application disponible hors ligne et signale les nouvelles versions.
- `manifest.webmanifest` et `icons/` : nom, icône et couleurs pour l'installation.

Pour publier une nouvelle version : remplacer `index.html` dans ce dépôt.
Les zones et tracés enregistrés sur les téléphones sont conservés.

Données : © IGN (Plan IGN, photos aériennes, relief RGE ALTI), Terrain Tiles (Mapzen/AWS) hors de France,
© contributeurs OpenStreetMap, OpenTopoMap, Waymarked Trails.
Points d'intérêt : OpenStreetMap, interrogé par Overpass (private.coffee, dresel.systems en secours), ou BD TOPO de l'IGN s'il ne répond pas ;
une version simplifiée du tracé, ou le cadre de la zone affichée, est envoyée à ces services.
Météo : Open-Meteo (CC BY 4.0), modèles de Météo-France ; les coordonnées du départ et du point haut du tracé lui sont envoyées.
MapLibre GL JS : licence BSD-3-Clause.
