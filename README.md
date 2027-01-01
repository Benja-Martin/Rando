# GéoRando

Carte de randonnée installable sur téléphone : relief 3D, pentes et altitude en couleurs,
tracés GPX avec profil altimétrique, survol 3D animé sur les photos aériennes, suivi pendant la rando et météo, points d'intérêt,
zones téléchargeables pour un usage hors ligne, création d'itinéraire le long des sentiers, noms des sommets en 3D,
photos, statistiques, sommets atteints et 180 badges à débloquer, vidéo du survol, enregistrement du parcours tant que l'application reste à l'écran,
ou par l'application yul, lancée par des raccourcis de l'iPhone à créer soi-même. Un tracé peut être suivi pendant l'enregistrement.

- `index.html` : l'application (la bibliothèque MapLibre GL JS y est intégrée).
- `icons/installer.html` : page légère pour ajouter l'appli à l'écran d'accueil de l'iPhone.
- `sw.js` : garde l'application disponible hors ligne et signale les nouvelles versions.
- `outils/securite.js` : recalcule les empreintes de la règle de sécurité.
- `randos/` : randonnées publiées en France, par carrés d'un quart de degré. Fabriqué par `python3 -I outils/randos.py`, relancé le 1er de chaque mois par `.github/workflows/randos.yml` (ou à la main, onglet Actions).
- `manifest.webmanifest` et `icons/` : nom, icône et couleurs pour l'installation. Les anciens noms de fichier (`icon-*`, `apple-touch-icon.png`) sont des copies gardées pour les téléphones qui ont encore l'ancienne page.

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
Trouver une randonnée, fichiers publics : itinéraires de la BD TOPO de l'IGN pour toute la France, complétés par les fichiers plus détaillés d'une quarantaine de parcs, départements et villes.
La liste des sources et leur licence sont au début de `randos/index.json` ; leur adresse est dans `outils/randos.py`. Toutes sont en Licence Ouverte,
sauf le Doubs, Paris, l'Île-de-France et Rennes (ODbL : `randos/` contient leurs données modifiées, réutilisables sous la même licence).
Tracés simplifiés et textes raccourcis ; la date des données est celle du dernier enregistrement du dossier `randos/`. Ces organismes ne cautionnent pas cette application.
Trouver une randonnée, en direct : itinéraires balisés d'OpenStreetMap (licence ODbL), cherchés par Overpass dans le cadre affiché, qui lui est envoyé ;
les points d'intérêt de la zone sont cherchés ensuite ; les GR et GR de pays, dont la FFRandonnée réserve la reproduction, sont écartés, comme les itinéraires avec un trou de plus de 200 m.
Itinéraires : calcul à pied de la Géoplateforme de l'IGN ; les points placés sur la carte lui sont envoyés.
Découpe en étapes : refuges, gîtes et campings à moins de 1,5 km du tracé, tirés de la BD TOPO de l'IGN et d'OpenStreetMap ;
le cadre du tracé et une version simplifiée de celui-ci sont envoyés à ces services. L'application ne sait pas si le bivouac est autorisé.
Sommets : noms de la BD TOPO de l'IGN complétés par OpenStreetMap, altitudes d'OpenStreetMap ; le cadre de la vue 3D ou du tracé est envoyé à ces services.
Parcs et réserves : limites officielles de l'INPN (PatriNat), diffusées par la Géoplateforme de l'IGN ; le cadre du tracé lui est envoyé. L'application ne connaît pas les règles de ces zones.
Aller au départ : ouvre Plans (Apple) ou Google Maps avec les coordonnées du départ du tracé, sans ta position.
Photos : réduites puis gardées sur l'appareil, jamais envoyées.
Sauvegarde : tracés, étapes, notes, photos, réglages et liste des zones, dans un fichier `.georando` chiffré sur l'appareil (AES-GCM 256, clé tirée du mot de passe par PBKDF2-SHA-256, 600 000 tours).
Le mot de passe n'est gardé nulle part : oublié, le fichier est perdu. Les cartes des zones sont à retélécharger. Les anciennes sauvegardes `.json` restent lisibles.
Météo : Open-Meteo (CC BY 4.0), modèles de Météo-France ; les coordonnées du départ et du point haut du tracé lui sont envoyées.
MapLibre GL JS : licence BSD-3-Clause.
