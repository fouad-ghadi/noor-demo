/* La page : réglages, courbes en direct, import de CSV et résultats complets. */
{
const $ = id => document.getElementById(id), M = ["FT", "EWC", "EEIL", "BiC"], REF = "Référence";
const IDEES = {
  FT: "Aucune protection : elle continue d'apprendre avec la nouvelle attaque seulement.",
  EWC: "Un ressort retient les poids importants, avec une petite mémoire.",
  EEIL: "Elle imite l'ancien modèle, puis rééquilibre avec autant d'exemples par classe.",
  BiC: "Elle imite aussi l'ancien modèle, puis corrige le score de la nouvelle attaque.",
};
const MEMOIRES = [5, 10, 25, 50, 75, 100], FORCES = [0.1, 1, 10, 100, 1000, 10000];
const ARTICLE = { // tableau 6 de l'article 2 : points de F1 perdus, toutes attaques
  "TON-IoT": { FT: 91.1, EWC: 12.8, EEIL: 21.1, BiC: 5.5 }, "Edge-IIoT": { FT: 73.7, EWC: 23.3, EEIL: 34.2, BiC: 12.9 },
  "IoTID20": { FT: 90.2, EWC: 26.0, EEIL: 23.3, BiC: 18.2 } };
const nb = (v, d = 0) => v.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
const el = (nom, props = {}, ...enfants) => { const e = Object.assign(document.createElement(nom), props); e.append(...enfants); return e; };
const svg = (nom, attrs = {}, texte) => { const e = document.createElementNS("http://www.w3.org/2000/svg", nom);
  for (const k in attrs) e.setAttribute(k, attrs[k]); if (texte != null) e.textContent = texte; return e; };
const joli = c => c.replaceAll("_", " ").replace("Hostbruteforceg", "Hostbruteforce");
const couper = (t, n) => t.length > n ? t.slice(0, n - 1) + "…" : t;

/* ---- Bulle d'information commune ---- */
function bulle(ev, titre, lignes) {
  const b = $("bulle"); b.replaceChildren(el("strong", { textContent: titre }), ...lignes.map(([nom, valeur, couleur]) => {
    const l = el("div"); if (couleur) { const c = el("em"); c.style.setProperty("--c", couleur); l.append(c); }
    l.append(nom, el("b", { textContent: valeur })); return l; }));
  b.hidden = false;
  const r = b.getBoundingClientRect(), x = ev.clientX ?? 0, y = ev.clientY ?? 0;
  b.style.left = Math.max(8, Math.min(innerWidth - r.width - 8, x + 14)) + "px";
  b.style.top = (y + r.height + 20 > innerHeight ? y - r.height - 12 : y + 16) + "px";
}
const cacher = () => { $("bulle").hidden = true; };

/* ---- Données ---- */
const jeux = {};   // nom -> { classes, train[c], test[c] }
function ouvrir(nom) {
  if (jeux[nom]) return jeux[nom];
  const j = DONNEES.jeux[nom], brut = atob(j.octets), d = j.bas.length, lignes = [];
  for (let k = 0; k < brut.length; k += d)
    lignes.push(Float32Array.from({ length: d }, (_, i) => j.bas[i] + brut.charCodeAt(k + i) / 255 * (j.haut[i] - j.bas[i])));
  const n = j.train + j.test;
  return jeux[nom] = { classes: j.classes,
    train: j.classes.map((_, c) => lignes.slice(c * n, c * n + j.train)),
    test: j.classes.map((_, c) => lignes.slice(c * n + j.train, (c + 1) * n)) };
}

/* ---- La simulation ---- */
const reglages = { jeu: "TON-IoT", memoire: 25, force: 10, graine: 1, ordre: null };
let sim = null, choisie = null;
const { hasard } = moteur();
const source = URL.createObjectURL(new Blob([`(${moteur})()`], { type: "text/javascript" }));

function ordreAuHasard(n, graine) {
  const a = hasard(graine * 7919), t = Array.from({ length: n - 1 }, (_, i) => i + 1);
  for (let i = t.length - 1; i > 0; i--) { const j = Math.floor(a() * (i + 1)); [t[i], t[j]] = [t[j], t[i]]; }
  return [0, ...t];
}
function demarrer(lecture = true) {
  sim?.workers.forEach(w => w.terminate());
  const jeu = ouvrir(reglages.jeu), n = jeu.classes.length;
  if (!reglages.ordre || reglages.ordre.length !== n) reglages.ordre = ordreAuHasard(n, reglages.graine);
  const depart = Math.min(3, n - 1), s = sim = { jeu, depart, etapes: n - depart, lecture, attente: 0, bilans: {}, workers: [] };
  for (const methode of [...M, REF]) {
    s.bilans[methode] = [];
    const w = new Worker(source); s.workers.push(w); s.attente++;
    w.onmessage = ({ data }) => {
      if (s !== sim) return;
      if (data.erreur) { $("etat").textContent = "Le calcul s'est arrêté : " + data.erreur; return; }
      s.bilans[methode].push(data); s.attente--; dessiner();
      if (!s.attente && s.lecture) setTimeout(() => { if (s === sim && s.lecture && !s.attente) avancer(); }, 500);
    };
    w.postMessage({ demarrer: { methode, train: jeu.train, test: jeu.test, ordre: reglages.ordre, depart,
      memoire: reglages.memoire, force: reglages.force, graine: reglages.graine } });
  }
  dessiner();
}
const faites = () => Math.min(...Object.values(sim.bilans).map(b => b.length)) - 1; // -1 : modèle de départ pas prêt
function avancer() {
  if (sim.attente || faites() >= sim.etapes) return;
  sim.attente = sim.workers.length; sim.workers.forEach(w => w.postMessage({})); dessiner();
}

/* ---- Courbes ---- */
/* Écarte les étiquettes trop proches, en gardant leur ordre. */
function ecarter(etiquettes, pas, bas) {
  etiquettes.sort((a, b) => a.y - b.y);
  for (let i = 1; i < etiquettes.length; i++) etiquettes[i].y = Math.max(etiquettes[i].y, etiquettes[i - 1].y + pas);
  for (let i = etiquettes.length - 1, max = bas; i >= 0; i--, max -= pas) etiquettes[i].y = Math.min(etiquettes[i].y, max);
}
function courbes(zone, { largeur, hauteur, haut, gauche, droite, etapes, series, noms, court, titres }) {
  const s = svg("svg", { viewBox: `0 0 ${largeur} ${haut + hauteur + 26}`, height: haut + hauteur + 26 });
  const X = e => gauche + (largeur - gauche - droite) * e / Math.max(1, etapes), Y = v => haut + hauteur * (1 - v / 100);
  for (const v of [0, 50, 100]) {
    s.append(svg("line", { x1: gauche, x2: largeur - droite, y1: Y(v), y2: Y(v), stroke: "var(--trait)" }),
             svg("text", { x: gauche - 8, y: Y(v) + 4, "text-anchor": "end", class: "leger" }, v));
  }
  const etiquettes = [];
  for (const [nom, valeurs] of Object.entries(series)) {
    if (!valeurs.length) continue;
    const ref = nom === REF, couleur = ref ? "var(--ink)" : `var(--${nom})`;
    s.append(svg("path", { d: "M" + valeurs.map((v, e) => `${X(e).toFixed(1)},${Y(v).toFixed(1)}`).join("L"), fill: "none", stroke: couleur,
      "stroke-width": ref ? 2 : noms ? 4 : 2.5, "stroke-linejoin": "round", "stroke-linecap": "round", ...(ref && { "stroke-dasharray": "2 6" }) }));
    const e = valeurs.length - 1, v = valeurs[e];
    s.append(svg("circle", { cx: X(e), cy: Y(v), r: ref ? 3 : 5, fill: couleur, stroke: "var(--bg)", "stroke-width": 2 }));
    etiquettes.push({ nom, v, x: X(e), y: Y(v), couleur });
  }
  if (noms) {
    ecarter(etiquettes, 19, haut + hauteur);
    for (const t of etiquettes) {
      const g = svg("text", { x: t.x + 12, y: t.y + 5 });
      g.append(svg("tspan", { class: "gras" }, nb(t.v) + " "), svg("tspan", {}, court && t.nom === REF ? "Réf." : t.nom)); s.append(g);
    }
  }
  /* Survol : une ligne verticale et toutes les valeurs de l'étape. */
  const fil = svg("line", { y1: haut, y2: haut + hauteur, stroke: "var(--ink)", visibility: "hidden" });
  const cible = svg("rect", { x: gauche - 10, y: haut, width: largeur - gauche - droite + 20, height: hauteur, fill: "transparent" });
  cible.onpointermove = ev => {
    const b = s.getBoundingClientRect(), x = (ev.clientX - b.left) * largeur / b.width;
    const e = Math.max(0, Math.min(etapes, Math.round((x - gauche) / (largeur - gauche - droite) * etapes)));
    const l = Object.entries(series).filter(([, v]) => v[e] != null).sort((p, q) => q[1][e] - p[1][e]);
    if (!l.length) return cacher();
    fil.setAttribute("x1", X(e)); fil.setAttribute("x2", X(e)); fil.setAttribute("visibility", "visible");
    bulle(ev, titres(e), l.map(([n, v]) => [n, nb(v[e], 1), n === REF ? "var(--bg)" : `var(--${n})`]));
  };
  cible.onpointerleave = () => { fil.setAttribute("visibility", "hidden"); cacher(); };
  s.append(fil, cible); zone.replaceChildren(s);
  return { s, X, Y };
}

/* ---- Affichage principal ---- */
function dessiner() {
  const { jeu, depart, etapes, bilans, attente } = sim, fait = faites(), ordre = reglages.ordre;
  const nomDe = k => joli(jeu.classes[ordre[k]]);
  /* Phrase d'état et boutons */
  const enCours = fait + (attente ? 1 : 0);
  $("etat").textContent = fait < 0 ? `Le modèle de départ apprend ${nomDe(0).toLowerCase()}, ${ordre.slice(1, depart).map((_, i) => nomDe(i + 1)).join(" et ")}…`
    : attente ? `Mise à jour ${enCours} sur ${etapes} : arrivée de ${nomDe(depart + fait)}…`
    : fait >= etapes ? conclusion() : fait ? `${fait} mise${fait > 1 ? "s" : ""} à jour sur ${etapes}.` : `Modèle de départ prêt, ${etapes} mises à jour à venir.`;
  const fini = fait >= etapes;
  $("lecture").textContent = fini ? "Recommencer" : sim.lecture ? "Pause" : "Continuer";
  $("pas").disabled = fini || attente > 0 || sim.lecture;

  /* Ligne de métro + courbes */
  const zone = $("ligne"), L = zone.clientWidth || 700, petit = L < 600, haut = petit ? 150 : 128;
  const series = Object.fromEntries([...M, REF].map(m => [m, bilans[m].map(b => b.moyenne)]));
  const { s, X, Y } = courbes(zone, { largeur: L, hauteur: petit ? 230 : 290, haut, gauche: 34, droite: petit ? 92 : 110, etapes, series, noms: true,
    titres: e => e ? `Après ${nomDe(depart + e - 1)}` : "Modèle de départ" });
  const yL = haut - 26, cible = s.lastChild;
  s.insertBefore(svg("line", { x1: X(0), x2: X(etapes), y1: yL, y2: yL, stroke: "var(--trait)", "stroke-width": 10, "stroke-linecap": "round" }), cible);
  if (fait > 0) s.insertBefore(svg("line", { x1: X(0), x2: X(fait), y1: yL, y2: yL, stroke: "var(--ink)", "stroke-width": 10, "stroke-linecap": "round" }), cible);
  for (let e = 0; e <= etapes; e++) {
    const vue = e <= fait, active = attente && e === fait + 1, g = svg("g", { class: "station", tabindex: e ? 0 : -1 });
    const nom = e ? nomDe(depart + e - 1) : "Départ";
    if (e) { g.setAttribute("role", "button"); g.setAttribute("aria-label", `${nom}, arrivée ${e}. Échanger avec une autre attaque.`); }
    if (e) s.insertBefore(svg("line", { x1: X(e), x2: X(e), y1: yL + 14, y2: Y(0), stroke: "var(--trait)" }), s.firstChild);
    g.append(svg("circle", { cx: X(e), cy: yL, r: 11, "stroke-width": 5, class: active ? "pouls" : "",
      fill: choisie === e ? "var(--EWC)" : "var(--bg)", stroke: vue || active ? "var(--ink)" : "var(--trait)" }));
    g.append(svg("text", { x: X(e) + 2, y: yL - 20, transform: `rotate(-${petit ? 60 : 32} ${X(e) + 2} ${yL - 20})`, class: active ? "gras" : vue ? "" : "leger" }, couper(nom, petit ? 16 : 22)));
    g.append(svg("rect", { x: X(e) - 22, y: yL - 22, width: 44, height: 44, fill: "transparent" }));
    if (e) { g.onclick = () => echanger(e); g.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); echanger(e); } }; }
    s.append(g);
  }
  cartes(fait); tableau();
}
function conclusion() {
  const f = [...M].map(m => [m, sim.bilans[m].at(-1).moyenne]).sort((a, b) => b[1] - a[1]);
  return `Terminé. ${f[0][0]} arrive en tête avec ${nb(f[0][1])} de F1, FT finit à ${nb(sim.bilans.FT.at(-1).moyenne)}. Le ré-entraînement complet atteint ${nb(sim.bilans[REF].at(-1).moyenne)}.`;
}
function echanger(e) {
  if (choisie === null) { choisie = e; return dessiner(); }
  if (choisie !== e) { const o = reglages.ordre, a = sim.depart + choisie - 1, b = sim.depart + e - 1;
    [o[a], o[b]] = [o[b], o[a]]; choisie = null; return demarrer(); }
  choisie = null; dessiner();
}

/* Une carte par méthode : son score, sa mémoire case par case, et ce qu'elle répond. */
function cartes(fait) {
  const { jeu, depart, etapes, bilans } = sim, ordre = reglages.ordre;
  $("cartes").replaceChildren(...M.map(m => {
    const c = el("article", { className: "carte" }), b = bilans[m], dernier = b.at(-1);
    c.style.setProperty("--c", `var(--${m})`);
    c.append(el("div", { className: "tete" }, el("h3", { textContent: m }), el("span", { className: "score", textContent: dernier ? nb(dernier.moyenne) : "–" })),
             el("p", { textContent: IDEES[m] }));
    const g = el("div", { className: "grille" }); g.style.gridTemplateColumns = `minmax(0,108px) repeat(${etapes + 1},minmax(0,1fr))`;
    ordre.forEach((cl, k) => {
      const nom = joli(jeu.classes[cl]); g.append(el("span", { textContent: nom, title: nom }));
      for (let e = 0; e <= etapes; e++) {
        const i = el("i"), existe = k < depart + e; if (!existe) i.className = "vide";
        if (existe && b[e]) {
          const l = b[e].confusion[k], v = 100 * l[k] / l.reduce((x, y) => x + y, 0);
          i.style.background = `color-mix(in oklab, var(--ink) ${Math.round(v)}%, var(--vide))`;
          i.onpointermove = ev => bulle(ev, nom, [[e ? `Après la mise à jour ${e}` : "Au départ", nb(v) + " % reconnus"]]);
          i.onpointerleave = cacher;
        }
        g.append(i);
      }
    });
    c.append(g, el("p", { className: "direct", textContent: commentaire(m, dernier, bilans[REF][b.length - 1]) }));
    return c;
  }));
}
/* Dit en une phrase ce que le modèle répond le plus à tort. */
function commentaire(m, b, ref) {
  if (!b || !b.etape) return "Même modèle de départ pour les quatre méthodes.";
  const n = b.confusion.length, total = b.confusion.flat().reduce((x, y) => x + y, 0);
  const dits = b.confusion[0].map((_, k) => 100 * b.confusion.reduce((s, l) => s + l[k], 0) / total);
  const nouvelle = joli(sim.jeu.classes[reglages.ordre[n - 1]]), perte = ref ? ref.moyenne - b.moyenne : null;
  const part = dits[n - 1], juste = 100 / n;
  const avis = part > 1.5 * juste ? `alors que cette attaque n'en représente que ${nb(juste)}\u00a0%`
    : part < 0.6 * juste ? `sur ${nb(juste)}\u00a0% attendus\u00a0: elle l'apprend mal` : `c'est proche des ${nb(juste)}\u00a0% attendus`;
  return `Répond « ${nouvelle} » pour ${nb(part)}\u00a0% des tests, ${avis}.` +
    (perte === null ? "" : perte > 0.5 ? ` ${nb(perte)} point${perte >= 1.5 ? "s" : ""} sous la référence.` : " Au niveau de la référence.");
}
function tableau() {
  const { bilans, etapes, jeu, depart } = sim, t = el("table"), tete = el("tr", {}, el("th", { textContent: "Après" }));
  [...M, REF].forEach(m => tete.append(el("th", { textContent: m }))); t.append(tete);
  for (let e = 0; e <= etapes; e++) {
    const l = el("tr", {}, el("td", { textContent: e ? joli(jeu.classes[reglages.ordre[depart + e - 1]]) : "Départ" }));
    [...M, REF].forEach(m => l.append(el("td", { textContent: bilans[m][e] ? nb(bilans[m][e].moyenne, 1) : "" }))); t.append(l);
  }
  $("tableau").replaceChildren(t);
}

/* ---- Réglages ---- */
function afficherReglages() {
  $("jeu").replaceChildren(...[...Object.keys(DONNEES.jeux), ...Object.keys(jeux).filter(n => !DONNEES.jeux[n])].map(n => el("option", { value: n, textContent: n })));
  $("jeu").value = reglages.jeu;
  $("memoire").value = MEMOIRES.indexOf(reglages.memoire); $("memoire-o").textContent = `${reglages.memoire} exemples par classe`;
  $("force").value = FORCES.indexOf(reglages.force); $("force-o").textContent = nb(reglages.force, reglages.force < 1 ? 1 : 0);
}
$("jeu").onchange = e => { reglages.jeu = e.target.value; reglages.ordre = null; choisie = null; demarrer(); };
$("memoire").oninput = e => { reglages.memoire = MEMOIRES[e.target.value]; afficherReglages(); };
$("force").oninput = e => { reglages.force = FORCES[e.target.value]; afficherReglages(); };
$("memoire").onchange = $("force").onchange = () => demarrer();
$("melanger").onclick = () => { reglages.graine++; reglages.ordre = null; choisie = null; demarrer(sim.lecture || faites() >= sim.etapes); };
$("lecture").onclick = () => { if (faites() >= sim.etapes) return demarrer(); sim.lecture = !sim.lecture; dessiner(); if (sim.lecture) avancer(); };
$("pas").onclick = avancer;

/* ---- Votre CSV ---- */
let csv = null;
const guesser = /^(attack_?(cat|type)|label|class|type|sub_?cat|category|etiquette|attaque)$/i;
const suspecte = /(^|[_. ])(ip|ips|addr|port|time|timestamp|date|id|uid|index)([_. ]|$)|(src|dst|sport|dport|s|d)_?port$|unnamed|host|checksum|payload|uri|file_data|stream$/i;
const mesure = /byte|len|size|pkt|count|delta|duration/i;   // « src_ip_bytes » est une mesure, pas une adresse
const tricheur = { test: c => suspecte.test(c) && !mesure.test(c) };
function champs(ligne, sep) {
  if (!ligne.includes('"')) return ligne.split(sep);
  const r = []; let c = "", q = false;
  for (let i = 0; i < ligne.length; i++) { const x = ligne[i];
    if (q) { if (x === '"') { if (ligne[i + 1] === '"') { c += '"'; i++; } else q = false; } else c += x; }
    else if (x === '"') q = true; else if (x === sep) { r.push(c); c = ""; } else c += x; }
  r.push(c); return r;
}
/* Lit le fichier morceau par morceau : même un gros fichier passe. */
async function lire(fichier, chaque) {
  const lecteur = fichier.stream().pipeThrough(new TextDecoderStream()).getReader(); let reste = "", lu = 0;
  for (;;) {
    const { value, done } = await lecteur.read();
    if (done) break;
    lu += value.length; const l = (reste + value).split("\n"); reste = l.pop();
    for (const x of l) if (x.trim() && chaque(x.replace(/\r$/, "")) === false) { await lecteur.cancel(); return; }
    $("etat-csv").textContent = `Lecture : ${nb(100 * Math.min(1, lu / fichier.size))} %`;
  }
  if (reste.trim()) chaque(reste.replace(/\r$/, ""));
}
const dire = t => { $("etat-csv").textContent = t; };
$("fichier").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try {
    csv = { f, entete: null };
    await lire(f, l => { csv.sep = [",", ";", "\t"].sort((a, b) => l.split(b).length - l.split(a).length)[0]; csv.entete = champs(l.replace(/^\ufeff/, ""), csv.sep).map(x => x.trim()); return false; });
    if (!csv.entete || csv.entete.length < 3) throw Error("il faut au moins trois colonnes et une ligne de titres");
    $("etiquette").replaceChildren(...csv.entete.map((c, i) => el("option", { value: i, textContent: c || `Colonne ${i + 1}` })));
    const essai = csv.entete.map((c, i) => [guesser.test(c), i]).filter(x => x[0]).map(x => x[1]);
    const texte = essai.find(i => !/^label$/i.test(csv.entete[i])) ?? essai[0] ?? csv.entete.length - 1;
    $("etiquette").value = texte;
    document.querySelectorAll(".csv").forEach(x => { x.hidden = false; });
    await compter();
  } catch (x) { dire("Fichier illisible : " + x.message + "."); }
};
$("etiquette").onchange = () => compter();
async function compter() {
  const i = +$("etiquette").value, comptes = new Map(); let trop = false;
  await lire(csv.f, (() => { let titre = true; return l => { if (titre) { titre = false; return; }
    const c = (champs(l, csv.sep)[i] ?? "").trim(); if (c) comptes.set(c, (comptes.get(c) || 0) + 1);
    if (comptes.size > 200) { trop = true; return false; } }; })());
  if (trop) { $("utiliser").disabled = true; return dire("Cette colonne a trop de valeurs différentes pour être un type d'attaque. Choisissez-en une autre."); }
  const noms = [...comptes].sort((a, b) => b[1] - a[1]);
  $("normal").replaceChildren(...noms.map(([n, k]) => el("option", { value: n, textContent: `${n} (${nb(k)})` })));
  $("normal").value = noms.find(([n]) => /^(normal|benign|legit.*|0|0\.0)$/i.test(n))?.[0] ?? noms[0]?.[0] ?? "";
  $("colonnes").replaceChildren(...csv.entete.flatMap((c, k) => k === i ? [] :
    [el("label", {}, el("input", { type: "checkbox", value: k, checked: tricheur.test(c) || guesser.test(c) }), c || `Colonne ${k + 1}`)]));
  const ok = noms.filter(x => x[1] >= 60).length;
  $("utiliser").disabled = ok < 4;
  dire(ok < 4 ? `Seulement ${ok} types de trafic avec au moins 60 exemples. Il en faut 4, trafic normal compris.` : `${noms.length} types de trafic trouvés. Vérifiez les colonnes ignorées, puis lancez.`);
}
$("utiliser").onclick = async () => {
  $("utiliser").disabled = true;
  try {
    const nom = csv.f.name.replace(/\.csv$/i, ""); jeux[nom] = await preparer();
    Object.assign(reglages, { jeu: nom, ordre: null }); choisie = null; afficherReglages(); demarrer();
    dire(`C'est lancé, avec ${jeux[nom].classes.length - 1} attaques. Les courbes sont en haut de la page.`);
    $("ligne").scrollIntoView({ block: "center", behavior: "smooth" });
  } catch (x) { dire("Impossible d'utiliser ce fichier : " + x.message + "."); }
  $("utiliser").disabled = false;
};
/* Même préparation que donnees.py : log, colonnes 0/1 pour le texte, doublons retirés. */
async function preparer() {
  const i = +$("etiquette").value, normal = $("normal").value, alea = hasard(1), parClasse = new Map(); let titre = true;
  const ignorees = new Set([i, ...[...$("colonnes").querySelectorAll(":checked")].map(x => +x.value)]);
  const cols = csv.entete.map((_, k) => k).filter(k => !ignorees.has(k));
  if (!cols.length) throw Error("toutes les colonnes sont ignorées");
  await lire(csv.f, l => {   // au plus 3 000 lignes par classe, tirées au hasard
    if (titre) { titre = false; return; }
    const v = champs(l, csv.sep), c = (v[i] ?? "").trim(); if (!c) return;
    const r = parClasse.get(c) ?? parClasse.set(c, { n: 0, lignes: [] }).get(c), ligne = () => cols.map(k => (v[k] ?? "").trim());
    r.n++; if (r.lignes.length < 3000) r.lignes.push(ligne()); else { const j = Math.floor(alea() * r.n); if (j < 3000) r.lignes[j] = ligne(); }
  });
  const toutes = [...parClasse.values()].flatMap(r => r.lignes), vide = t => t === "" || /^-?(nan|inf(inity)?)$/i.test(t);
  const codes = cols.map((_, k) => {
    const nombres = toutes.filter(l => vide(l[k]) || Number.isFinite(+l[k])).length;
    if (nombres >= 0.95 * toutes.length) return [l => { const x = +l[k]; return vide(l[k]) || !Number.isFinite(x) ? 0 : Math.sign(x) * Math.log1p(Math.abs(x)); }];
    const n = new Map(); toutes.forEach(l => n.set(l[k], (n.get(l[k]) || 0) + 1));
    return [...n].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([val]) => l => l[k] === val ? 1 : 0);
  }).flat();
  const jeu = { classes: [], train: [], test: [] };
  const noms = [...parClasse.keys()].sort((a, b) => (b === normal) - (a === normal) || a.localeCompare(b));
  for (const c of noms) {
    const uniques = new Map(); parClasse.get(c).lignes.forEach(l => { const x = codes.map(f => f(l)); uniques.set(x.map(v => v.toFixed(4)).join(), x); });
    const X = [...uniques.values()]; for (let k = X.length - 1; k > 0; k--) { const j = Math.floor(alea() * (k + 1)); [X[k], X[j]] = [X[j], X[k]]; }
    if (X.length < 60) { if (c === normal) throw Error("moins de 60 exemples normaux distincts"); continue; }
    if (jeu.classes.length === 15) break;
    const t = Math.min(100, Math.floor(X.length / 3)); jeu.classes.push(c === normal ? "Normal" : c); jeu.test.push(X.slice(0, t)); jeu.train.push(X.slice(t, t + 200));
  }
  if (jeu.classes.length < 4) throw Error("il faut au moins trois attaques avec 60 exemples distincts");
  return jeu;
}

/* ---- Résultats complets ---- */
function resultats() {
  const R = DONNEES.resultats, z = $("multiples"), c = $("compare"); c.replaceChildren();
  const zones = Object.keys(R).map(() => el("div"));   // toutes en place avant de mesurer leur largeur
  z.replaceChildren(...Object.keys(R).map((nom, i) => el("div", {}, el("h3", { textContent: nom }), zones[i])));
  for (const [i, [nom, r]] of Object.entries(R).entries()) {
    const zone = zones[i];
    courbes(zone, { largeur: zone.clientWidth || 280, hauteur: 170, haut: 14, gauche: 30, droite: 74, etapes: r.suite.FT.moyenne.length - 1, noms: true, court: true,
      series: Object.fromEntries([...M, REF].map(m => [m, r.suite[m].moyenne])), titres: e => `Mise à jour ${e + 1}` });
    const a = ARTICLE[nom], b = el("div", { className: "barres" });
    for (const m of M) {
      const barre = (v, cl, qui) => { const d = el("div", { className: "b " + cl, textContent: `${nb(v, 1)} ${qui}` }); d.style.setProperty("--v", v); d.style.setProperty("--c", `var(--${m})`); return d; };
      const t = el("span", { className: "nom", textContent: m }); b.append(t);
      if (!a) t.style.gridRow = "span 1";
      b.append(barre(r.une[m].f1, "", "nous")); if (a) b.append(barre(a[m], "art", "article"));
    }
    c.append(el("div", {}, el("h3", { textContent: nom === "IoTID20" ? "IoTID20 (article : IoT-NID)" : nom }), b,
      ...(a ? [] : [el("p", { className: "aide", textContent: "Jeu de l'article 1, absent de l'article 2." })])));
  }
}

/* ---- Démarrage ---- */
let largeur = 0;
const veille = new ResizeObserver(() => { if (innerWidth !== largeur) { largeur = innerWidth; if (sim) dessiner(); resultats(); } });
const h = self.claude?.hot;
h?.snapshot?.(() => DONNEES.jeux[reglages.jeu] ? { ...reglages } : {});
const partir = d => { if (d?.jeu && DONNEES.jeux[d.jeu]) Object.assign(reglages, d); afficherReglages(); demarrer(); veille.observe(document.body); };
if (h?.ready) h.ready(partir); else partir(h?.data);
}
