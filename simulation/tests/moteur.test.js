/* Vérifie le moteur du navigateur. Lancer : node tests/moteur.test.js */
const assert = require("assert");
const { Reseau, Parcours, hasard, softmax, croisee, imiter } = require("../page/moteur.js");

/* 1. Les dérivées du moteur sont-elles justes ? On les compare à une petite variation de chaque
      poids, avec un second calcul de l'erreur écrit à part et en double précision. */
{
  const r = new Reseau(5, 4, hasard(1)), x = [1, -0.5, 2, 0.3, -1], y = 3;
  r.p = r.p.map(v => Float64Array.from(v));
  const cible = softmax(Float32Array.from([1, 0, 2]), 3, 2);
  const couche = (W, b, v, relu) => Array.from(b, (t, i) => {
    const s = v.reduce((a, e, j) => a + W[i * v.length + j] * e, t); return relu ? Math.max(0, s) : s; });
  const logSomme = v => Math.log(v.reduce((t, e) => t + Math.exp(e), 0));
  const erreur = () => {
    const [W1, b1, W2, b2, W3, b3] = r.p, s = couche(W3, b3, couche(W2, b2, couche(W1, b1, x, 1), 1));
    const doux = s.slice(0, 3).map(v => v / 2);
    return logSomme(s) - s[y] - doux.reduce((t, v, k) => t + cible[k] * (v - logSomme(doux)), 0);
  };
  const s = r.scores(Float32Array.from(x)), b = imiter(s, cible);
  r.retro(croisee(s, y).map((v, k) => v + b[k]));
  let pire = 0;
  r.p.forEach((w, k) => w.forEach((avant, j) => {
    const h = 1e-5;
    w[j] = avant + h; const plus = erreur(); w[j] = avant - h; const moins = erreur(); w[j] = avant;
    pire = Math.max(pire, Math.abs((plus - moins) / (2 * h) - r.g[k][j]));
  }));
  assert(pire < 1e-6, "dérivées fausses : " + pire);
}

/* 2. Sur des nuages bien séparés, FT oublie et les trois autres non. */
const alea = hasard(7), normale = () => Math.sqrt(-2 * Math.log(1 - alea())) * Math.cos(2 * Math.PI * alea());
const centres = Array.from({ length: 5 }, () => Array.from({ length: 8 }, () => 3 * normale()));
const tirer = n => centres.map(c => Array.from({ length: n }, () => c.map(v => v + normale())));
const commun = { train: tirer(150), test: tirer(60), ordre: [0, 3, 1, 4, 2], depart: 3, memoire: 15, force: 1, graine: 5 };
const finir = o => { const p = new Parcours({ ...commun, ...o }); while (!p.fini) p.suivante(); return p; };
const note = m => finir({ methode: m }).bilan().moyenne;
const notes = Object.fromEntries(["Référence", "FT", "FT-Mem", "EWC", "EEIL", "BiC"].map(m => [m, note(m)]));
console.log(notes);
assert(notes.FT < 40 && ["Référence", "FT-Mem", "EWC", "EEIL", "BiC"].every(m => notes[m] > 85));

/* 3. La mémoire garde le bon nombre d'exemples, et BiC ne corrige que les classes arrivées après le départ. */
const bic = finir({ methode: "BiC" }).m;
assert.deepStrictEqual([0, 1, 2, 3, 4].map(c => bic.mY.filter(y => y === c).length), [15, 15, 15, 15, 15]);
assert.deepStrictEqual(bic.alpha.slice(0, 3), [1, 1, 1]);
assert(bic.alpha[4] !== 1);

/* 4. Même graine, même résultat. */
assert.strictEqual(note("EEIL"), notes.EEIL);
console.log("Moteur : tout est bon.");
