# Carte relief & pentes

Carte de randonnée installable sur téléphone : relief 3D, pentes et altitude en couleurs,
tracés GPX avec profil altimétrique, survol 3D animé sur les photos aériennes, suivi pendant la rando et météo, points d'intérêt,
zones téléchargeables pour un usage hors ligne, création d'itinéraire le long des sentiers, noms des sommets en 3D,
photos et statistiques des randos, vidéo du survol.

- `index.html` : l'application (la bibliothèque MapLibre GL JS y est intégrée).
- `sw.js` : garde l'application disponible hors ligne et signale les nouvelles versions.
- `outils/securite.js` : recalcule les empreintes de la règle de sécurité.
- `manifest.webmanifest` et `icons/` : nom, icône et couleurs pour l'installation.

Pour publier une nouvelle version : remplacer `index.html` dans ce dépôt.
Après toute modification d'un script d'`index.html`, lancer `node outils/securite.js` : sans empreinte à jour, le navigateur refuse le script et l'application ne démarre pas.
Tout nouveau site contacté doit être ajouté à la règle de sécurité (`Content-Security-Policy`, en haut d'`index.html`).
Les zones et tracés enregistrés sur les téléphones sont conservés.

Données : © IGN (Plan IGN, photos aériennes, relief RGE ALTI), Terrain Tiles (Mapzen/AWS) hors de France,
© contributeurs OpenStreetMap, OpenTopoMap, Waymarked Trails.
Photos hors de France : © swisstopo (Suisse), « Estratto dall'Ortofoto 2024 di proprietà della Regione autonoma Valle d'Aosta » (CC BY 4.0),
ou EOxCloudless par EOX IT Services GmbH (données Copernicus Sentinel modifiées 2020) là où aucune photo officielle n'est prévue.
Points d'intérêt : OpenStreetMap, interrogé par Overpass (private.coffee, dresel.systems en secours), ou BD TOPO de l'IGN s'il ne répond pas ;
une version simplifiée du tracé, ou le cadre de la zone affichée, est envoyée à ces services.
Trouver une randonnée : itinéraires balisés d'OpenStreetMap (licence ODbL), cherchés par Overpass dans le cadre affiché, qui lui est envoyé ;
les points d'intérêt de la zone sont cherchés ensuite ; les GR et GR de pays, dont la FFRandonnée réserve la reproduction, sont écartés, comme les itinéraires avec un trou de plus de 200 m.
Itinéraires : calcul à pied de la Géoplateforme de l'IGN ; les points placés sur la carte lui sont envoyés.
Sommets : noms de la BD TOPO de l'IGN complétés par OpenStreetMap, altitudes d'OpenStreetMap ; le cadre de la vue 3D ou du tracé est envoyé à ces services.
Photos : réduites puis gardées sur l'appareil, jamais envoyées, et absentes de la sauvegarde.
Météo : Open-Meteo (CC BY 4.0), modèles de Météo-France ; les coordonnées du départ et du point haut du tracé lui sont envoyées.
MapLibre GL JS : licence BSD-3-Clause.
