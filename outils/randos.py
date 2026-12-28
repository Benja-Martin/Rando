#!/usr/bin/env python3
"""Fabrique le dossier randos/ : les randonnées publiées par les parcs et les départements, par carrés d'un quart de degré.

    python3 -I outils/randos.py [dossier de téléchargement]

Chaque fichier public est téléchargé, réduit aux randonnées à pied, allégé, puis réparti. La page ne charge que les carrés
de la zone cherchée. Une source qui ne répond pas garde ses randonnées de la fois précédente.
N'utilise que la bibliothèque standard de Python. Les GR et GR de pays sont écartés : la FFRandonnée réserve leur reproduction.
"""
from concurrent.futures import ProcessPoolExecutor
import csv, glob, gzip, html, io, json, math, os, re, sqlite3, struct, sys, tempfile, time, urllib.request, zipfile
from collections import Counter, defaultdict

ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SORTIE = os.path.join(ICI, 'randos')
PAS = 0.25                                  # côté d'un carré, en degrés
TROU_MAX, TROU_PART = 200, 0.05             # comme pour OpenStreetMap, dans index.html
DIST_MIN, DIST_MAX = 500, 45000
STATIC, ODS = 'https://static.data.gouv.fr/resources/', '/api/explore/v2.1/catalog/datasets/'
LO, ODBL = 'Licence Ouverte', 'ODbL'

# ---------- Géométrie ----------
def dist(a, b):
    p, q = math.radians(a[1]), math.radians(b[1])
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2
    return 12742017.6 * math.asin(math.sqrt(h))

def longueur(c):
    return sum(dist(c[i - 1], c[i]) for i in range(1, len(c)))

def conique(phi0, phi1, phi2, x0, y0):
    """Projection conique conforme (RGF93, méridien 3° Est) vers longitude et latitude"""
    e = 0.0818191910428158
    iso = lambda p: math.log(math.tan(math.pi / 4 + p / 2) * ((1 - e * math.sin(p)) / (1 + e * math.sin(p))) ** (e / 2))
    rayon = lambda p: 6378137 * math.cos(p) / math.sqrt(1 - (e * math.sin(p)) ** 2)
    p0, p1, p2 = map(math.radians, (phi0, phi1, phi2))
    n = math.log(rayon(p2) / rayon(p1)) / (iso(p1) - iso(p2))
    c = rayon(p1) / n * math.exp(n * iso(p1))
    ys = y0 + c * math.exp(-n * iso(p0))
    def inverse(x, y):
        r, g = math.hypot(x - x0, y - ys), math.atan((x - x0) / (ys - y))
        lat_iso, lat = -math.log(abs(r / c)) / n, 0.8
        for _ in range(8):
            s = e * math.sin(lat)
            lat = 2 * math.atan(((1 + s) / (1 - s)) ** (e / 2) * math.exp(lat_iso)) - math.pi / 2
        return math.degrees(g / n) + 3, math.degrees(lat)
    return inverse

lambert = conique(46.5, 44, 49, 700000, 6600000)                                      # Lambert 93
zone_cc = lambda k: conique(k, k - .75, k + .75, 1700000, (k - 41) * 1000000 + 200000)      # coniques conformes par zone

def simplifie(c, tol):
    """Douglas-Peucker, en mètres"""
    kx, ky = 111320 * math.cos(math.radians(c[0][1])), 111320
    p = [(x * kx, y * ky) for x, y in c]
    garde, pile = {0, len(c) - 1}, [(0, len(c) - 1)]
    while pile:
        a, b = pile.pop()
        (ax, ay), (bx, by) = p[a], p[b]
        dx, dy = bx - ax, by - ay
        l2, pire, ou = dx * dx + dy * dy, tol, None
        for i in range(a + 1, b):
            t = max(0, min(1, ((p[i][0] - ax) * dx + (p[i][1] - ay) * dy) / l2)) if l2 else 0
            d = math.hypot(p[i][0] - ax - t * dx, p[i][1] - ay - t * dy)
            if d > pire:
                pire, ou = d, i
        if ou:
            garde.add(ou)
            pile += [(a, ou), (ou, b)]
    return [c[i] for i in sorted(garde)]

def encode(c):
    """Différences successives au cent-millième de degré, en texte (format « polyline »)"""
    out, px, py = [], 0, 0
    for x, y in c:
        x, y = round(x * 1e5), round(y * 1e5)
        for v in (y - py, x - px):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 32:
                out.append(chr((32 | v & 31) + 63))
                v >>= 5
            out.append(chr(v + 63))
        px, py = x, y
    return ''.join(out)

def decode(s):
    out, v, i, cur = [], [0, 0], 0, 0
    while i < len(s):
        r = sh = 0
        while True:
            b = ord(s[i]) - 63
            i += 1
            r |= (b & 31) << sh
            sh += 5
            if b < 32:
                break
        v[cur] += ~(r >> 1) if r & 1 else r >> 1
        cur ^= 1
        if not cur:
            out.append((v[1] / 1e5, v[0] / 1e5))
    return out

def bout_a_bout(parts):
    """Morceaux donnés dans l'ordre de marche : (tracé, trous)"""
    parts = [list(p) for p in parts]
    if len(parts) > 1 and min(dist(parts[0][0], parts[1][0]), dist(parts[0][0], parts[1][-1])) < min(dist(parts[0][-1], parts[1][0]), dist(parts[0][-1], parts[1][-1])):
        parts[0].reverse()
    c, trous = parts[0], []
    for p in parts[1:]:
        if dist(c[-1], p[-1]) < dist(c[-1], p[0]):
            p.reverse()
        d = dist(c[-1], p[0])
        if d > 1:
            trous.append(d)
        c += p if d else p[1:]
    return c, trous

def assemble(ways, bouts_max=40):
    """Morceaux dans le désordre : même méthode que joinWays dans index.html"""
    cle = lambda c: (round(c[0], 5), round(c[1], 5))
    uses, at, edges, vus = Counter(), {}, [], set()
    for w in ways:
        for i, c in enumerate(w):
            at.setdefault(cle(c), c)
            uses[cle(c)] += 1 if 0 < i < len(w) - 1 else 2
    for w in ways:
        de = 0
        for i in range(1, len(w)):
            if i == len(w) - 1 or uses[cle(w[i])] > 1:
                pts, k = w[de:i + 1], tuple(cle(c) for c in w[de:i + 1])
                de = i
                ident, l = min(k, k[::-1]), longueur(pts)
                if ident not in vus and l:
                    vus.add(ident)
                    edges.append((k[0], k[-1], pts, l))
    if not edges or len(edges) > 1500:
        return None
    up = {}
    def root(k):
        while up[k] != k:
            up[k] = up[up[k]]
            k = up[k]
        return k
    for e in edges:
        up.setdefault(e[0], e[0]), up.setdefault(e[1], e[1])
    for e in edges:
        up[root(e[0])] = root(e[1])
    noeuds, trous = list(up), []
    while len({root(k) for k in noeuds}) > 1:
        if len(trous) > 24:
            return None
        ici = root(noeuds[0])
        d, a, b = min((dist(at[a], at[b]), a, b) for a in noeuds if root(a) == ici for b in noeuds if root(b) != ici)
        if d > TROU_MAX:
            return None
        trous.append(d)
        edges.append((a, b, [at[a], at[b]], d))
        up[root(a)] = root(b)
    voisins = defaultdict(list)
    for e in edges:
        voisins[e[0]].append(e), voisins[e[1]].append(e)
    deg, autre = {k: len(voisins[k]) for k in noeuds}, lambda e, k: e[1] if e[0] == k else e[0]
    def chemins(de):
        d, via, reste = {de: 0}, {}, {de}
        while reste:
            k = min(reste, key=d.get)
            reste.discard(k)
            for e in voisins[k]:
                o, v = autre(e, k), d[k] + e[3]
                if v < d.get(o, math.inf) - 1e-6:
                    d[o], via[o] = v, e
                    reste.add(o)
        return d, via
    impairs, extra = [k for k in noeuds if deg[k] % 2], []
    if len(impairs) > bouts_max:
        return None
    depuis = {k: chemins(k) for k in impairs}
    def encore(a, b):
        k = b
        while k != a:
            e = depuis[a][1][k]
            extra.append(e)
            k = autre(e, k)
        impairs.remove(a), impairs.remove(b)
    while len(impairs) > 2:
        _, a, b = min((depuis[a][0][b], a, b) for i, a in enumerate(impairs) for b in impairs[i + 1:])
        encore(a, b)
    if impairs and any(deg[k] > 1 for k in impairs):
        encore(impairs[0], impairs[1])
    libres = defaultdict(list)
    for e in edges + extra:
        u = [e, False]
        libres[e[0]].append(u), libres[e[1]].append(u)
    bouts = impairs or [k for k in noeuds if deg[k] == 1] or noeuds
    pile, trajet = [(min(bouts, key=lambda k: dist(at[k], ways[0][0])), None)], []
    while pile:
        k, _ = pile[-1]
        while libres[k] and libres[k][-1][1]:
            libres[k].pop()
        if libres[k]:
            u = libres[k].pop()
            u[1] = True
            pile.append((autre(u[0], k), u[0]))
        else:
            trajet.append(pile.pop())
    trajet.reverse()
    c = [at[trajet[0][0]]]
    for i in range(1, len(trajet)):
        e = trajet[i][1]
        c += (e[2] if e[0] == trajet[i - 1][0] else e[2][::-1])[1:]
    return c, trous

def meme(a, b):
    """Deux tracés suivent-ils le même chemin ?"""
    (a, ca, na), (b, cb, nb) = a, b
    if na == nb and dist(a[0], b[0]) < 1500 and 0.75 < longueur(a) / longueur(b) < 1.33:       # même nom, même départ : deux versions du même parcours
        return True
    if any(abs(v - w) > .012 for v, w in zip(ca, cb)):       # cadres trop différents
        return False
    la, lb = longueur(a), longueur(b)
    if not 0.85 < la / lb < 1.18:
        return False
    def suit(p, q):
        kx = 111320 * math.cos(math.radians(q[0][1]))
        q = [(x * kx, y * 111320) for x, y in q]
        n = bon = 0
        for x, y in p[::max(1, len(p) // 40)]:
            x, y, n = x * kx, y * 111320, n + 1
            for i in range(1, len(q)):
                (ax, ay), (bx, by) = q[i - 1], q[i]
                dx, dy = bx - ax, by - ay
                l2 = dx * dx + dy * dy
                t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / l2)) if l2 else 0
                if math.hypot(x - ax - t * dx, y - ay - t * dy) < 60:
                    bon += 1
                    break
        return bon >= 0.88 * n
    return suit(a, b) and suit(b, a)

# ---------- Textes ----------
def texte(v, maxi=600):
    """Texte simple : ni balises, ni liens, ni images"""
    if isinstance(v, (list, tuple)):
        v = ', '.join(str(x) for x in v)
    v = str(v or '')
    if re.search(r'<[a-zA-Z/]', v):
        v = re.sub(r'\s+', ' ', v)
    v = re.sub(r'(?is)<(script|style|iframe)\b.*?</\1>', '', v)
    v = re.sub(r'(?i)<li[^>]*>', '\n• ', v)
    v = re.sub(r'(?i)<br[^>]*>|</?(p|div|ul|ol|h\d|tr)\b[^>]*>', '\n', v)
    v = html.unescape(html.unescape(re.sub(r'<[^>]*>', '', v))).replace('\r', '\n')
    v = re.sub(r'[\x00-\x09\x0b-\x1f\x7f\u200b-\u200f\u2028-\u202e\ufeff\xa0 ]+', ' ', v)
    v = re.sub(r' ?\n[\n ]*', '\n', v).strip()
    if v.lower() in ('non précisé', 'none', 'null', '0', 'nc'):
        return ''
    return v if len(v) <= maxi else v[:maxi].rsplit(' ', 1)[0] + '…'

def heures(v):
    """« 2h40 », « 2,5 » ou 2.5 : durée en heures"""
    m = re.fullmatch(r'\s*(?:(\d+)\s*h)?\s*(\d*)\s*(?:min|mn)?\s*', str(v or '').lower())
    if m and m.group(1):
        return int(m.group(1)) + int(m.group(2) or 0) / 60
    try:
        return float(str(v).replace(',', '.'))
    except ValueError:
        return 0

GR = re.compile(r'\bGR(P|T)?\b|\bGRP?[®™\s-]*\d|grande randonn|grande travers|\bGTA\b|\bTMB\b|tour du mont.blanc|via alpina|compostelle|\bstevenson\b|\bE\d\b', re.I)
def gr(nom, balisage=''):
    b = [x.strip() for x in re.split('[,;/|]', balisage or '') if x.strip()]
    return bool(GR.search(nom)) or bool(b) and all(re.match(r'GR', x) for x in b)

# ---------- Lecture des fichiers ----------
def lignes(g, proj=None):
    """Tracés d'une géométrie GeoJSON"""
    if not g or g.get('type') not in ('LineString', 'MultiLineString'):
        return []
    parts = [g['coordinates']] if g['type'] == 'LineString' else g['coordinates']
    return [w for w in ([proj(*c[:2]) if proj else (float(c[0]), float(c[1])) for c in p] for p in parts) if len(w) > 1]

def shapefile(brut, nom='', proj=lambert):
    """Lignes d'un shapefile dans un zip, avec leurs champs"""
    z = zipfile.ZipFile(io.BytesIO(brut))
    base = next(n for n in z.namelist() if n.lower().endswith(nom + '.shp'))[:-4]
    d, champs, i = z.read(base + '.dbf'), [], 32
    n, tete, large = struct.unpack('<IHH', d[4:12])
    while d[i] != 13:
        champs.append((d[i:i + 11].split(b'\0')[0].decode(), d[i + 16]))
        i += 32
    g, o = z.read(base + '.shp'), 100
    for k in range(n):
        p, r = tete + k * large + 1, {}
        for nom_champ, l in champs:
            r[nom_champ] = d[p:p + l].decode('utf-8', 'replace').strip('\0 ')
            p += l
        long = struct.unpack('>I', g[o + 4:o + 8])[0] * 2
        c, parts = g[o + 8:o + 8 + long], []
        o += 8 + long
        if struct.unpack('<I', c[:4])[0] % 10 == 3:
            np, nc = struct.unpack('<II', c[36:44])
            debuts = [*struct.unpack(f'<{np}I', c[44:44 + 4 * np]), nc]
            v = struct.unpack(f'<{2 * nc}d', c[44 + 4 * np:44 + 4 * np + 16 * nc])
            parts = [[proj(v[2 * j], v[2 * j + 1]) for j in range(a, b)] for a, b in zip(debuts, debuts[1:]) if b - a > 1]
        yield r, parts

def gpx(brut):
    """Fichiers GPX d'un zip : nom, tracés, lien"""
    z = zipfile.ZipFile(io.BytesIO(brut))
    for f in sorted(z.namelist()):
        if f.lower().endswith('.gpx'):
            t = z.read(f).decode('utf-8', 'replace')
            nom, lien = re.search(r'<name>(.*?)</name>', t, re.S), re.search(r'<link href="([^"]+)"', t)
            parts = [[(float(re.search(r'lon="([^"]+)"', a)[1]), float(re.search(r'lat="([^"]+)"', a)[1])) for a in re.findall(r'<(?:trkpt|rtept)\b([^>]*)>', bloc)] for bloc in re.split(r'</trkseg>|</rte>', t)]
            yield nom[1].strip() if nom else '', [w for w in parts if len(w) > 1], lien[1] if lien else ''

def geojson(brut):
    try:
        t = brut.decode('utf-8')
    except UnicodeDecodeError:
        t = brut.decode('latin-1')
    return [(f.get('properties') or {}, f.get('geometry')) for f in json.loads(t)['features']]

def dans_zip(brut, fin):
    z = zipfile.ZipFile(io.BytesIO(brut))
    return z.read(next(n for n in z.namelist() if n.lower().endswith(fin)))

def wkb(b, brute=False):
    """Lignes d'une géométrie GeoPackage, ou d'une géométrie PostGIS (brute)"""
    i, out = 0 if brute else 8 + (0, 32, 48, 48, 64)[b[3] >> 1 & 7], []
    def lire():
        nonlocal i
        o = '<' if b[i] else '>'
        typ, n = struct.unpack(o + 'II', b[i + 1:i + 9])
        i += 9
        if typ & 0x20000000:                  # PostGIS : le système de coordonnées est écrit devant
            n = struct.unpack(o + 'I', b[i:i + 4])[0]
            i += 4
        typ, dim_ext = typ & 0xffff, bool(typ & 0x80000000) + bool(typ & 0x40000000)
        dim = dim_ext + 2 + {0: 0, 1: 1, 2: 1, 3: 2}[typ % 10000 // 1000] if typ < 10000 else 3
        if typ % 1000 in (5, 7):
            for _ in range(n):
                lire()
        elif typ % 1000 == 2:
            v = struct.unpack(f'{o}{n * dim}d', b[i:i + 8 * n * dim])
            i += 8 * n * dim
            out.append([v[k:k + 2] for k in range(0, len(v), dim)])
        elif typ % 1000 == 1:
            i += 8 * dim - 4               # un point n'a pas de nombre d'éléments
        else:
            raise ValueError('géométrie inattendue')
    lire()
    return out

def schema(brut, garde=('pédestre', 'a pied', 'à pied')):
    """Schéma national des itinéraires de randonnée"""
    for p, g in geojson(brut):
        if str(p.get('pratique') or '').lower() not in garde:
            continue
        yield dict(id=p.get('id_local') or p.get('uuid') or p.get('id'), nom=p.get('nom_itineraire'), parts=lignes(g), par=p.get('producteur'), url=p.get('url'), balisage=p.get('balisage'), diff=p.get('difficulte'),
                   duree=heures(p.get('duree')), depart=p.get('depart'), communes=p.get('communes_nom'), intro=p.get('presentation_courte') or p.get('presentation'),
                   etapes=p.get('instructions'), conseils=p.get('recommandations'), acces=p.get('parking_info') or p.get('acces_routier'))

def paca(brut):
    for p, g in geojson(brut):
        if p.get('practice') != 'À pied':
            continue
        yield dict(id=p['id'], nom=p.get('name_fr'), parts=lignes(g), par=re.sub(r'^PNR ', 'Parc naturel régional : ', p.get('name') or ''), url=p.get('url'), balisage=p.get('network'), diff=p.get('difficulty'), duree=heures(p.get('duration')),
                   depart=p.get('departure_fr'), intro=p.get('description_teaser_fr') or p.get('ambiance_fr'), etapes=p.get('description_fr'), conseils=p.get('advice_fr'), acces=p.get('advised_parking_fr') or p.get('access_fr'))

def doubs(brut):
    for p, g in geojson(brut):
        if p.get('practice') in ('Pédestre', 'Sentiers Courbet'):
            yield dict(nom=p.get('name_fr'), parts=lignes(g), par=p.get('structure'), balisage=p.get('network'), diff=p.get('difficulty'), duree=heures(p.get('duration')), depart=p.get('departure'))

def dordogne(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('OBJECTID'), nom=p.get('NOM_BOUCLE'), parts=lignes(g))

def loire_atlantique(brut):
    for p, g in geojson(brut):
        if str(p.get('usag_ped')) != '1' or 'Grande' in str(p.get('type_ffrp')):
            continue
        nom = p.get('nomoffre') or f"Circuit de {p.get('commune_nom')}"
        yield dict(id=p.get('gencomm'), nom=nom, parts=lignes(g), balisage=p.get('itibalisage'), diff=p.get('difficulte'), duree=heures(p.get('duree')) / 60, communes=p.get('commune_nom'),
                   depart=p.get('itidepart'), intro=p.get('descriptifsynthetique'), etapes=p.get('descriptif'), url=p.get('commweb'))

def gard(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('id'), nom=p.get('name'), parts=lignes(g, lambert), communes=p.get('city'), depart=p.get('departure'))

def lyon(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('gid'), nom=p.get('nom'), parts=lignes(g), balisage=p.get('balisage'), diff=p.get('difficulte'), duree=heures(p.get('temps')), depart=', '.join(filter(None, [p.get('depart_libelle'), p.get('commune_depart')])),
                   intro=p.get('descriptif'), etapes=p.get('cheminement'), url=p.get('lien_web'))

def mulhouse(brut):
    for p, g in geojson(brut):
        yield dict(nom=p.get('designatio'), parts=lignes(g), balisage=p.get('signaletiq'), depart=p.get('depart_arr'), communes=p.get('commune_de'), intro=p.get('commentair'))

def cap_atlantique(brut):
    for p, g in geojson(brut):
        yield dict(nom=p.get('nom'), parts=lignes(g), communes=p.get('commune'), duree=heures(p.get('temps')))

def lannion(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('iti_id'), nom=p.get('nom'), parts=lignes(g), communes=p.get('commune'))

def lunel(brut):
    for p, g in geojson(dans_zip(brut, '.geojson')):
        yield dict(id=p.get('numero'), nom=p.get('nom'), parts=lignes(g))

def par_nom(paires):
    """Départements qui publient des bouts de chemin : ceux d'un même itinéraire sont remis ensemble"""
    d, communes = defaultdict(list), defaultdict(Counter)
    for nom, commune, parts in paires:
        d[nom] += parts
        communes[nom][commune] += 1
    for nom, parts in d.items():
        yield dict(nom=nom, morceaux=parts, communes=', '.join(c for c, _ in communes[nom].most_common(3) if c))

def haute_garonne(brut):
    return par_nom((p['nom_itineraire'], p.get('commune'), lignes(g)) for p, g in geojson(brut) if p.get('nom_itineraire') and str(p.get('type_itineraire')).startswith('PR'))

def haute_savoie(brut):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, 'a.gpkg')
        with open(f, 'wb') as s:
            s.write(dans_zip(brut, '.gpkg'))
        c = sqlite3.connect(f)
        table = c.execute('select table_name from gpkg_contents').fetchone()[0].replace('"', '')
        rang = c.execute(f'select geom, commune, itineraire from "{table}"').fetchall()
        c.close()
    # Ce champ est coupé à 150 caractères : son dernier nom est retrouvé quand un seul nom entier commence pareil, sinon oublié
    net = lambda x: re.sub(r'\s*-\s*S(I[A-Z]*|JA)?\s*\d*(\s*-\s*S.*)?\s*$', '', x).strip(' -')
    listes = [(g, commune, [x for x in re.split(r'\s*\|\s*|\s+I(?:\s+|$)', noms or '') if x], len(noms or '') >= 149) for g, commune, noms in rang]
    entiers = {net(x) for _, _, l, coupe in listes for x in (l[:-1] if coupe else l)}
    def complets(l, coupe):
        out = {net(x) for x in (l[:-1] if coupe else l)}
        if coupe and l:
            fin = net(l[-1])
            suites = {fin} if fin in entiers and re.search(r'- S', l[-1]) else {n for n in entiers if n.startswith(fin)}
            out |= suites if len(suites) == 1 else set()
        return out
    def tous():
        for g, commune, l, coupe in listes:
            for n in complets(l, coupe):
                if len(n) > 3 and not re.search(r'à définir|projet|\bVTT\b|liaison', n, re.I):
                    yield n, commune, [[lambert(*c) for c in w] for w in wkb(g) if len(w) > 1]
    return par_nom(tous())

def ign(brut):
    """Itinéraires de la BD TOPO : toute la France, mais un nom et un tracé seulement"""
    for p, g in geojson(brut):
        if p.get('nature') != 'Itinéraire de randonnée pédestre' or p.get('nature_detaillee') == 'Parcours sportif' or re.match(r'liaison|raccourci|variante', p.get('toponyme') or 'liaison', re.I):
            continue
        yield dict(id=p['cleabs'].replace('ITI_AUT_', '').lstrip('0'), nom=p['toponyme'], parts=lignes(g), intro=p.get('nature_detaillee'))

def cotes_armor(brut):
    csv.field_size_limit(10 ** 8)
    for p in csv.DictReader(io.StringIO(brut.decode('utf-8-sig'))):
        if p['pratique'].lower() == 'pédestre':
            parts = [[lambert(*map(float, c.split()[:2])) for c in w.split(',')] for w in re.findall(r'\(([^()]+)\)', p['geometry'])]
            yield dict(id=p['id_local'], nom=p['nom_itineraire'], parts=[w for w in parts if len(w) > 1], par=p['producteur'].replace('CDRP', ''), url=p['url'], balisage=p['balisage'], diff=p['difficulte'], duree=heures(p['duree']), depart=p['depart'],
                       communes=p['communes_nom'].title(), intro=p['presentationcourte'] or p['presentation'], etapes=p['instructions'], conseils=p['recommandations'], acces=p['parking_info'])

def nievre(brut):
    for p in json.loads(brut.decode('latin-1'))['Randonnee']:
        if str(p.get('pratique')).lower() == 'pédestre' and p.get('geometry'):
            yield dict(id=p['id_local'], nom=re.sub(r"^(L|D)-", r"\1'", p.get('nom_itineraire') or ''), parts=[[lambert(*c) for c in w] for w in wkb(bytes.fromhex(p['geometry']), True) if len(w) > 1], balisage=p.get('balisage'), depart=str(p.get('depart') or '').title(), etapes=p.get('instructions'))

def maine_et_loire(brut):
    for p, g in geojson(brut):
        if str(p.get('cpdipr_pratique_circuit')).lower().startswith(('pédestre', 'pedestre')):
            yield dict(id=p['cpdipr_id_circuit'], nom=p.get('cpdipr_circuit_nom'), parts=lignes(g), depart=str(p.get('cpdipr_nom_commune_depart') or '').title())

def puy_de_dome(brut):
    for p, g in geojson(brut):
        if p.get('type_iti') in ('PR', 'WE', 'Micro-Balade'):
            yield dict(id=p.get('id_iti') or p['objectid'], nom=p.get('nom_itin'), parts=lignes(g), balisage=p.get('coul_balis'), duree=heures(p.get('duree_iti')), communes=p.get('coms_iti'), depart=re.sub(r'^Départ ?: ?', '', p.get('iti_lieu_d') or ''),
                       acces=re.sub(r'^Accès au départ ?: ?', '', p.get('iti_acc_de') or ''))

def herault(brut):
    for p, g in geojson(brut):
        if p.get('discipline') == 'Randonnée pédestre':
            yield dict(id=p.get('id_sigrand'), nom=re.sub(r'^PR (?=.{4})', '', p.get('nom') or ''), parts=lignes(g), par=p.get('gestion'), communes=p.get('commune'))

def pic_saint_loup(brut):
    for p, g in geojson(brut):
        yield dict(nom=p.get('nom'), parts=lignes(g), url=p.get('url'), balisage='PR', duree=heures(p.get('temps')))

def tours(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('id_circuit'), nom=f"{p.get('libelle')} ({p.get('commune')})" if p.get('libelle') else '', parts=lignes(g), diff=p.get('niveau'), duree=heures(p.get('duree')), balisage=p.get('couleur_balisage'), depart=p.get('parking_depart'), communes=p.get('commune'), intro=p.get('description'))

def paris(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('identifiant'), nom=p.get('titre_balade'), parts=lignes(g), intro=p.get('texte_intro'), conseils=p.get('quand'), communes='Paris')

def ile_de_france(brut):
    for p, g in geojson(brut):
        yield dict(nom=p.get('nom_b'), parts=lignes(g))

def rennes(brut):
    for p, g in geojson(brut):
        if p.get('type') == 'Chemin de randonnée':
            yield dict(id=p.get('objectid'), nom=p.get('denomination'), parts=lignes(g), communes='Rennes')

def toulouse(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('id'), nom=p.get('nom'), parts=lignes(g), url=p.get('lien'), depart=p.get('lieu'))

def lyon_nature(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('gid'), nom=p.get('nom'), parts=lignes(g), balisage=p.get('balisage'), diff=p.get('difficulte'), duree=heures(p.get('duree')) / 60, depart=p.get('depart'), communes=p.get('commune'), intro=p.get('descriptif'), url=p.get('lien_web'))

def port_cros(brut):
    for p, g in geojson(brut):
        yield dict(id=p.get('id'), nom=p.get('nom'), parts=lignes(g, lambert), communes=p.get('secteur'), url=p.get('lien_url'), conseils="L'accès aux massifs peut être fermé l'été selon le risque d'incendie." if p.get('incendie') == 'Oui' else '')

def alpes_haute_provence(brut):
    for p, parts in shapefile(brut):
        if p.get('pratique') == 'Randonnée pédestre':
            yield dict(id=p['id'], nom=p['nom'], parts=parts, balisage=p.get('reseaux'), diff=p.get('difficulte'), duree=heures(p.get('duree_form')), depart=p.get('depart'), communes=p.get('communes'), acces=p.get('acces_rout'))

def saint_lo(brut):
    for p, parts in shapefile(brut, proj=zone_cc(49)):
        if 'pédestre' in p.get('type', '').lower():
            yield dict(nom=p['nom'], parts=parts, diff=p.get('difficulte'), duree=heures(p.get('temps')) / 60, depart=p.get('depart'), url=p.get('lien'))

def cahors(brut):
    for p, parts in shapefile(brut):
        yield dict(nom=p.get('nom'), parts=parts)

def orange(brut):
    for p, parts in shapefile(brut):
        yield dict(nom=p.get('nom_circui'), parts=parts, duree=heures(p.get('duree')))

def frontonnais(brut):
    for p, parts in shapefile(brut, 'circuits', zone_cc(43)):
        yield dict(id=p.get('code'), nom=p.get('nom_rando'), parts=parts, communes=p.get('commune1', '').title())

def chatellerault(brut):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, 'a.gpkg')
        with open(f, 'wb') as s:
            s.write(brut)
        c = sqlite3.connect(f)
        rang = c.execute('select id, nom, commune, geom from chemins_rando').fetchall()
        c.close()
    for i, nom, commune, g in rang:
        yield dict(id=i, nom=nom, communes=commune, parts=[[lambert(*c) for c in w] for w in wkb(g) if len(w) > 1])

def traces_gpx(brut):
    for nom, parts, lien in gpx(brut):
        yield dict(nom=nom, parts=parts, url=lien)

# clé, nom affiché, licence, adresse, lecture
SOURCES = [
    ('ecrins', 'Parc national des Écrins', LO, 'https://data.ecrins-parcnational.fr/files/randos_pne_schema.geojson', schema),
    ('cevennes', 'Parc national des Cévennes', LO, 'https://www.data.gouv.fr/api/1/datasets/610bf2a1d6fecd30e6cdfdb9/', schema),
    ('paca', 'Parcs naturels régionaux de Provence-Alpes-Côte d\'Azur', LO, 'https://www.datasud.fr/fr/dataset/datasets/2214/resource/6181/download/', paca),
    ('savoie74', 'Département de la Haute-Savoie', LO, STATIC + 'itineraires-pdipr-sentiers-de-randonnee-de-la-haute-savoie-2023-2/20240318-101657/randonne-pedestre-haute-savoie.zip', haute_savoie),
    ('doubs', 'Département du Doubs', ODBL, 'https://opendata.doubs.fr' + ODS + 'itineraires-randonnee-exploredoubs/exports/geojson', doubs),
    ('dordogne', 'Département de la Dordogne', LO, STATIC + 'boucles-de-randonnee-inscrites-au-plan-departemental-des-itineraires-de-petite-randonnee-du-departement-de-la-dordogne/20220617-160319/boucles-pdipr-cd24.json', dordogne),
    ('loire44', 'Département de Loire-Atlantique', LO, 'https://data.loire-atlantique.fr' + ODS + '224400028_itineraires-de-promenade-et-de-randonnee-en-loire-atlantique-pdipr/exports/geojson', loire_atlantique),
    ('garonne31', 'Département de la Haute-Garonne', LO, 'https://data.haute-garonne.fr' + ODS + 'itineraires-promenades-randonnees-haute-garonne/exports/geojson', haute_garonne),
    ('gard', 'Département du Gard', LO, STATIC + 'pdipr-chemin-de-petite-randonnee-pr/20251231-144128/pdipr-pr-cd30.geojson', gard),
    ('lannion', 'Lannion-Trégor Communauté', LO, 'https://datarmor.cotesdarmor.fr/data-fair/api/v1/datasets/itineraires-de-randonnee-pedestre/convert', lannion),
    ('lyon', 'Métropole de Lyon', LO, 'https://data.grandlyon.com/geoserver/metropole-de-lyon/ows?SERVICE=WFS&VERSION=2.0.0&request=GetFeature&typename=metropole-de-lyon:boucle-de-randonnee&outputFormat=application/json&SRSNAME=EPSG:4326', lyon),
    ('clermont', 'Clermont Auvergne Métropole', LO, 'https://opendata.clermontmetropole.eu' + ODS + '21-circuits-de-randonnee-la-metro-en-balade/exports/geojson', schema),
    ('nazaire', 'Saint-Nazaire Agglo', LO, 'https://data.saintnazaireagglo.fr' + ODS + '244400644_rando_pedestres_saintnazaireagglo/exports/geojson', schema),
    ('capatl', 'Cap Atlantique', LO, 'https://data.capatlantique.fr' + ODS + '244400610_circuits-rando/exports/geojson', cap_atlantique),
    ('mulhouse', 'Mulhouse Alsace Agglomération', LO, 'https://data.mulhouse-alsace.fr' + ODS + 'm2a_les-circuits-de-randonnees-pedestres_m2a/exports/geojson', mulhouse),
    ('lunel', 'Lunel Agglo', LO, 'https://www.data.gouv.fr/api/1/datasets/6110db6af270f0303f2f94c2/', lunel),
    ('armor22', "Département des Côtes-d'Armor", LO, 'https://datarmor.cotesdarmor.fr/data-fair/api/v1/datasets/itineraires-de-randonnee-inscrits-au-pdipr-du-departement-des-cotes-darmor/raw', cotes_armor),
    ('nievre', 'Département de la Nièvre', LO, 'https://www.data.gouv.fr/api/1/datasets/departement-de-la-nievre-randonnees/', nievre),
    ('maine49', 'Département de Maine-et-Loire', LO, 'https://data.maine-et-loire.fr' + ODS + '224900019_circuits-ditinerance-touristique-en-maine-et-loire/exports/geojson', maine_et_loire),
    ('puy63', 'Département du Puy-de-Dôme', LO, 'https://opendata.clermontmetropole.eu' + ODS + 'les_circuits_des_itineraires_de_promenade_conseil-dep-63-kml-vcf/exports/geojson', puy_de_dome),
    ('herault', "Département de l'Hérault", LO, 'https://www.herault-data.fr' + ODS + 'pdipr_circuits/exports/geojson', herault),
    ('georando', "Géoparc Terres d'Hérault", LO, 'https://www.herault-data.fr' + ODS + 'georandos/exports/geojson', herault),
    ('picloup', 'Grand Pic Saint-Loup', LO, 'https://www.herault-data.fr' + ODS + 'parcours-de-randonnees-communaute-de-communes-du-grand-pic-saint-loup/exports/geojson', pic_saint_loup),
    ('alpes04', 'Département des Alpes de Haute-Provence', LO, 'https://www.datasud.fr/fr/dataset/datasets/1394/resource/1722/download/', alpes_haute_provence),
    ('portcros', 'Parc national de Port-Cros', LO, 'https://www.data.gouv.fr/api/1/datasets/itineraires-pedestres-du-parc-national-de-port-cros/', port_cros),
    ('ceyrat', 'Ceyrando, Ville de Ceyrat', LO, 'https://opendata.clermontmetropole.eu' + ODS + 'randonnees-ceyrando/exports/geojson', schema),
    ('escapad', "L'Escapad', Clermont Auvergne Métropole", LO, 'https://opendata.clermontmetropole.eu' + ODS + 'liste-des-randonnees-de-lescapad/exports/geojson', lambda b: schema(b, ('pédestre', 'pédestre / vélo'))),
    ('lyonens', 'Espaces naturels de la Métropole de Lyon', LO, 'https://data.grandlyon.com/geoserver/metropole-de-lyon/ows?SERVICE=WFS&VERSION=2.0.0&request=GetFeature&typename=metropole-de-lyon:eco_ecologie.sentier_nature&outputFormat=application/json&SRSNAME=EPSG:4326', lyon_nature),
    ('tours', 'Tours Métropole Val de Loire', LO, 'https://data.tours-metropole.fr' + ODS + 'circuit-de-randonnee-pedestre/exports/geojson', tours),
    ('paris', 'Ville de Paris', ODBL, 'https://opendata.paris.fr' + ODS + 'paris-autrement-balades-dans-les-arrondissements-peripheriques-parcours/exports/geojson', paris),
    ('idf', 'Île-de-France Nature', ODBL, 'https://data.iledefrance.fr' + ODS + 'itineraire_balade/exports/geojson', ile_de_france),
    ('rennes', 'Rennes Métropole', ODBL, 'https://data.rennesmetropole.fr' + ODS + 'parcours-pedestres-sur-la-ville-de-rennes/exports/geojson', rennes),
    ('toulouse', 'Toulouse Métropole', LO, 'https://data.toulouse-metropole.fr' + ODS + 'balade/exports/geojson', toulouse),
    ('stlo', 'Saint-Lô Agglo', LO, 'https://dcat-server.azurewebsites.net/7b195c828aa74577afec7d6c223cddaa/ZwfwKQP3yKYIY2i9paULtVkWRypC0/download/cc9869d3b1a544ddbadad5b3beb6f532/601a3709e18549ea9868df9cde123e7d', saint_lo),
    ('cahors', 'Grand Cahors', LO, STATIC + 'les-chemins-de-petites-randonnees-du-territoire-du-grand-cahors-format-shp/20170213-110409/petite_randonnee.zip', cahors),
    ('orange', "Pays d'Orange en Provence", LO, 'https://www.datasud.fr/fr/dataset/datasets/3305/resource/4439/download/', orange),
    ('fronton', 'Communauté de communes du Frontonnais', LO, STATIC + 'sentiers-de-randonnees-dans-le-frontonnais/20250516-110719/ccf-sentiersrandonnee.zip', frontonnais),
    ('chatel', 'Grand Châtellerault', LO, STATIC + 'chemins-de-randonnees-ca-grand-chatellerault/20260309-092948/chemins-rando.gpkg', chatellerault),
    ('besancon', 'Grand Besançon Métropole', LO, 'https://datasets.grandbesancon.fr/fichiers/randogbm/Fichiers_GPX_randonnees_Besancon_2024.zip', traces_gpx),
    ('douai', 'Douaisis Agglo', LO, STATIC + 'chemin-de-randonnee-du-douaisis/20180329-103501/CAD_Boucles_GPX.zip', traces_gpx),
]
# La BD TOPO se télécharge page par page
IGN = ('ign', 'IGN, BD TOPO', LO, 'https://data.geopf.fr/wfs/ows?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES=BDTOPO_V3:itineraire_autre&SORTBY=cleabs&OUTPUTFORMAT=application/json&SRSNAME=CRS:84')
IGN_PAGE = 1000
# Métropole et Corse, Guadeloupe et Martinique, Guyane, La Réunion, Mayotte, Saint-Pierre-et-Miquelon
FRANCE = [(-5.5, 41, 9.8, 51.5), (-61.9, 14.3, -60.7, 16.6), (-54.7, 2, -51.5, 5.9), (55.1, -21.5, 55.9, -20.8), (44.9, -13.1, 45.4, -12.5), (-56.5, 46.7, -56.1, 47.2)]

def telecharge(url):
    for essai in range(3):
        try:
            q = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; mise-a-jour-mensuelle)', 'Accept-Encoding': 'gzip'})
            with urllib.request.urlopen(q, timeout=90) as r:
                brut = r.read()
                return gzip.decompress(brut) if r.headers.get('Content-Encoding') == 'gzip' else brut
        except Exception as e:
            err = e
            time.sleep(5 * (essai + 1))
    raise err

def lit(cle, url, cache):
    f = cache and os.path.join(cache, cle)
    if f and os.path.exists(f):
        with open(f, 'rb') as s:
            return s.read()
    if '/api/1/datasets/' in url:              # adresse qui change à chaque publication : on la demande au catalogue
        fichiers = json.loads(telecharge(url))['resources']
        url = next(r['url'] for r in fichiers if re.search(r'geojson|itineraires-rando-export\.json|cd58-randonnee[^/]*\.json', r['url']))
    brut = telecharge(url)
    if f:
        with open(f, 'wb') as s:
            s.write(brut)
    return brut

def randos(cle, brut, lecture, bilan):
    vus = Counter()
    for r in lecture(brut):
        bilan['lues'] += 1
        nom = texte(r.get('nom'), 120)
        nom = nom.capitalize() if nom.isupper() else nom[:1].upper() + nom[1:]
        if not nom or re.fullmatch(r'[\d\s.,–-]+', nom):
            bilan['sans nom'] += 1
            continue
        if gr(nom, r.get('balisage')):
            bilan['GR'] += 1
            continue
        res, parts = None, r.get('parts')
        if parts:
            res = bout_a_bout(parts)
            if len(parts) > 1 and max(res[1], default=0) > 20:
                res = assemble(parts) or res
        elif r.get('morceaux'):
            res = assemble(r['morceaux'], 8)          # au-delà, c'est un réseau de chemins et non une randonnée
        if not res:
            bilan['incomplètes'] += 1
            continue
        c, trous = res
        l = longueur(c)
        saut = max(dist(c[i - 1], c[i]) for i in range(1, len(c)))
        if max(trous, default=0) > TROU_MAX or sum(trous) > l * TROU_PART or saut > 1000:
            bilan['incomplètes'] += 1
            continue
        if not DIST_MIN <= l <= DIST_MAX:
            bilan['trop courtes ou trop longues'] += 1
            continue
        if not any(all(o < x < e and s < y < n for x, y in c) for o, s, e, n in FRANCE):
            bilan['hors de France'] += 1
            continue
        # Identifiant stable d'un mois sur l'autre : celui de la source, sinon le nom
        ident = str(r.get('id') or re.sub(r'\W+', '-', nom.lower()).strip('-'))[:60]
        vus[ident] += 1
        h = dict(i=f'{cle}:{ident}' + (f'~{vus[ident]}' if vus[ident] > 1 else ''), n=nom, g=encode(simplifie(c, 4)))
        url = str(r.get('url') or '')
        duree, diff = r.get('duree') or 0, texte(r.get('diff'), 40).capitalize()
        suite = dict(x=round(sum(trous)), b=texte(r.get('par'), 90), l=texte(r.get('balisage'), 60), k=diff if len(diff) < 20 and diff != 'Non déterminé' else '', h=round(duree, 2) if 0.2 <= duree <= 72 else 0, d=texte(r.get('depart'), 160).replace('\n', ' '),
                     c=texte(r.get('communes'), 160), p=texte(r.get('intro'), 900), t=texte(r.get('etapes'), 5000), a=texte(r.get('conseils'), 900), r=texte(r.get('acces'), 500),
                     u=url if re.fullmatch(r'https?://[^\s"<>]{4,200}', url) else '')
        h.update({k: v for k, v in suite.items() if v})
        yield h

def traite(lot):
    cle, url, k, cache = lot
    bilan = Counter()
    try:
        return cle, list(randos('ign' if k < 0 else cle, lit(cle, url, cache), ign if k < 0 else SOURCES[k][4], bilan)), bilan, ''
    except Exception as e:
        return cle, [], bilan, f'{type(e).__name__} {str(e)[:120]}'

def main():
    cache = sys.argv[1] if len(sys.argv) > 1 else None
    if cache:
        os.makedirs(cache, exist_ok=True)
    avant = defaultdict(list)
    for f in glob.glob(os.path.join(SORTIE, '*_*.json')):
        with open(f, encoding='utf-8') as s:
            for h in json.load(s):
                avant[h['i'].split(':')[0]].append(h)
    lots, pannes, sources, tout = [(s[0], s[3], k) for k, s in enumerate(SOURCES)], [], {}, []
    try:
        total = int(re.search(rb'numberMatched="(\d+)"', telecharge(IGN[3].replace('OUTPUTFORMAT=application/json&', '') + '&RESULTTYPE=hits'))[1])
        lots += [(f'ign{k:03}', f'{IGN[3]}&COUNT={IGN_PAGE}&STARTINDEX={k * IGN_PAGE}', -1) for k in range(math.ceil(total / IGN_PAGE))]
    except Exception as e:
        print('!! ign', type(e).__name__, str(e)[:120])
    recus = defaultdict(list)
    with ProcessPoolExecutor() as ex:
        for cle, liste, bilan, erreur in ex.map(traite, [(*l, cache) for l in lots]):
            recus['ign' if cle.startswith('ign') else cle].append((liste, bilan, erreur))
    for cle, nom, licence, *_ in [*SOURCES, IGN]:
        lus, erreurs = recus[cle], [e for *_, e in recus[cle] if e]
        liste, bilan = [h for l, *_ in lus for h in l], sum((b for _, b, _ in lus), Counter())
        # Un fichier absent, incomplet ou soudain presque vide : on garde les randonnées de la fois précédente
        if erreurs or not liste or len(liste) < 0.5 * len(avant[cle]):
            pannes.append(cle)
            print(f"!! {cle} : {erreurs[0] if erreurs else len(liste)} ; {len(avant[cle])} randonnées gardées")
            liste = avant[cle]
        print(f'{cle} : {len(liste)} gardées', dict(bilan))
        if liste:
            sources[cle] = [nom, licence]
            tout += liste
    # Même chemin publié deux fois : la fiche la plus complète reste
    tout.sort(key=lambda h: (-sum(len(str(h.get(k, ''))) for k in 'ptar'), h['i']))
    gardees, cases, doubles = [], defaultdict(list), 0
    for h in tout:
        c = decode(h['g'])
        cadre = [min(x for x, _ in c), min(y for _, y in c), max(x for x, _ in c), max(y for _, y in c)]
        kx, ky, ici = int((cadre[0] + cadre[2]) * 25), int((cadre[1] + cadre[3]) * 25), (c, cadre, re.sub(r'^(les?|la|l)\b|\W+', '', h['n'].lower()))
        if any(meme(ici, a) for i in (-1, 0, 1) for j in (-1, 0, 1) for a in cases[kx + i, ky + j]):
            doubles += 1
            continue
        cases[kx, ky].append(ici)
        gardees.append((h, c))
    carres = defaultdict(list)
    for h, c in gardees:
        carres[f'{math.floor(c[0][0] / PAS)}_{math.floor(c[0][1] / PAS)}'].append((h, c))
    index = {}
    os.makedirs(SORTIE, exist_ok=True)
    for nom, l in sorted(carres.items()):
        l.sort(key=lambda v: v[0]['i'])
        xs, ys = [x for _, c in l for x, _ in c], [y for _, c in l for _, y in c]
        index[nom] = [round(v, 3) for v in (min(xs) - .001, min(ys) - .001, max(xs) + .001, max(ys) + .001)]
        with open(os.path.join(SORTIE, nom + '.json'), 'w', encoding='utf-8') as s:
            s.write('[\n' + ',\n'.join(json.dumps(h, ensure_ascii=False, separators=(',', ':')) for h, _ in l) + '\n]\n')
    for f in glob.glob(os.path.join(SORTIE, '*_*.json')):
        if os.path.basename(f)[:-5] not in index:
            os.remove(f)
    with open(os.path.join(SORTIE, 'index.json'), 'w', encoding='utf-8') as s:
        json.dump({'sources': sources, 'carres': index}, s, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(gardees)} randonnées, {doubles} doublons retirés, {len(index)} carrés')
    if pannes:
        print('::warning::Sources sans réponse : ' + ', '.join(pannes))

if __name__ == '__main__':
    main()
