#!/usr/bin/env node
// Recalcule les empreintes des scripts d'index.html dans la règle de sécurité (Content-Security-Policy).
// À lancer après TOUTE modification d'un <script> d'index.html, sinon le navigateur refuse de l'exécuter :
//   node outils/securite.js            met index.html à jour
//   node outils/securite.js --verifie  contrôle seulement (code de sortie 1 si une empreinte est périmée)
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const file = path.join(__dirname, '..', 'index.html'), html = fs.readFileSync(file, 'utf8');
if (html.includes('\r')) { console.error('index.html contient des fins de ligne Windows (CRLF) : les empreintes seraient fausses.'); process.exit(1); }
const hashes = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => `'sha256-${crypto.createHash('sha256').update(m[1]).digest('base64')}'`);
const rule = /(<meta http-equiv="Content-Security-Policy" content="[^"]*?script-src )[^;"]*/;
if (!rule.test(html) || !hashes.length) { console.error('Règle de sécurité ou scripts introuvables.'); process.exit(1); }
const out = html.replace(rule, (_, start) => start + hashes.join(' '));
if (out === html) console.log(`Empreintes à jour (${hashes.length} scripts).`);
else if (process.argv.includes('--verifie')) { console.error('Empreintes périmées : lance « node outils/securite.js ».'); process.exit(1); }
else { fs.writeFileSync(file, out); console.log(`Empreintes mises à jour (${hashes.length} scripts).`); }
