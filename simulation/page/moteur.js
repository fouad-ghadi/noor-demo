/* Les quatre méthodes, en JavaScript pur, pour s'entraîner en direct dans le navigateur.
   Même logique que ../methodes.py, avec un réseau plus petit pour aller vite.
   Tout est dans une seule fonction : la page la lance dans plusieurs « workers »,
   un par méthode, pour qu'elles apprennent en même temps. */
function moteur() {
  const H1 = 64, H2 = 32, LOT = 64, EPOQUES = 30, TEMPERATURE = 2;

  /* Hasard reproductible : même graine, mêmes résultats. */
  function hasard(graine) {
    let a = graine >>> 0;
    return () => {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function melanger(n, alea) {
    const t = Array.from({ length: n }, (_, i) => i);
    for (let i = n - 1; i > 0; i--) { const j = Math.floor(alea() * (i + 1)); [t[i], t[j]] = [t[j], t[i]]; }
    return t;
  }
  function softmax(s, n = s.length, T = 1) {
    let m = -Infinity, somme = 0;
    for (let k = 0; k < n; k++) m = Math.max(m, s[k] / T);
    const p = new Float32Array(n);
    for (let k = 0; k < n; k++) somme += p[k] = Math.exp(s[k] / T - m);
    for (let k = 0; k < n; k++) p[k] /= somme;
    return p;
  }

  /* Réseau : entrées -> 64 -> 32 -> une sortie par classe. */
  class Reseau {
    constructor(d, classes, alea) {
      this.d = d; this.C = classes; this.alea = alea;
      this.p = [this.init(H1 * d, d), this.init(H1, d), this.init(H2 * H1, H1), this.init(H2, H1),
                this.init(classes * H2, H2), this.init(classes, H2)];
      this.g = this.p.map(v => new Float32Array(v.length));
      this.a1 = new Float32Array(H1); this.a2 = new Float32Array(H2);
    }
    init(n, entrees) {
      const b = 1 / Math.sqrt(entrees);
      return Float32Array.from({ length: n }, () => (2 * this.alea() - 1) * b);
    }
    copie() {
      const r = Object.create(Reseau.prototype);
      Object.assign(r, this, { p: this.p.map(v => v.slice()), g: this.g.map(v => v.slice()),
                               a1: new Float32Array(H1), a2: new Float32Array(H2) });
      return r;
    }
    ajouterUneClasse() {
      for (const [k, n] of [[4, H2], [5, 1]]) {
        const v = new Float32Array(this.p[k].length + n);
        v.set(this.p[k]); v.set(this.init(n, H2), this.p[k].length);
        this.p[k] = v; this.g[k] = new Float32Array(v.length);
      }
      this.C++;
    }
    /* Résumé de l'échange (32 nombres), avant la décision. */
    corps(x) {
      const [W1, b1, W2, b2] = this.p, { d, a1, a2 } = this;
      this.x = x;
      for (let i = 0, k = 0; i < H1; i++) { let s = b1[i]; for (let j = 0; j < d; j++) s += W1[k++] * x[j]; a1[i] = s > 0 ? s : 0; }
      for (let i = 0, k = 0; i < H2; i++) { let s = b2[i]; for (let j = 0; j < H1; j++) s += W2[k++] * a1[j]; a2[i] = s > 0 ? s : 0; }
      return a2;
    }
    scores(x) {
      const a2 = this.corps(x), W = this.p[4], b = this.p[5], s = new Float32Array(this.C);
      for (let c = 0, k = 0; c < this.C; c++) { let t = b[c]; for (let j = 0; j < H2; j++) t += W[k++] * a2[j]; s[c] = t; }
      return s;
    }
    /* Rétropropagation pour le dernier exemple vu, à partir de la dérivée sur les scores. */
    retro(ds) {
      const [W1, , W2, , W3] = this.p, [G1, h1, G2, h2, G3, h3] = this.g, { d, a1, a2, x } = this;
      const e2 = new Float32Array(H2), e1 = new Float32Array(H1);
      for (let c = 0; c < this.C; c++) { const e = ds[c]; if (!e) continue; h3[c] += e;
        for (let j = 0, k = c * H2; j < H2; j++, k++) { G3[k] += e * a2[j]; e2[j] += e * W3[k]; } }
      for (let i = 0; i < H2; i++) { const e = e2[i]; if (a2[i] <= 0 || !e) continue; h2[i] += e;
        for (let j = 0, k = i * H1; j < H1; j++, k++) { G2[k] += e * a1[j]; e1[j] += e * W2[k]; } }
      for (let i = 0; i < H1; i++) { const e = e1[i]; if (a1[i] <= 0 || !e) continue; h1[i] += e;
        for (let j = 0, k = i * d; j < d; j++, k++) G1[k] += e * x[j]; }
    }
  }

  /* Boucle commune (Adam). `derivee(reseau, x, i)` donne la dérivée de l'erreur sur les scores ;
     `ressort` ajoute, pour EWC, la dérivée de la pénalité sur les poids. */
  function entrainer(r, X, derivee, { epoques = EPOQUES, pas = 1e-3, ressort = null } = {}) {
    const m = r.p.map(v => new Float32Array(v.length)), v = r.p.map(w => new Float32Array(w.length));
    let t = 0;
    for (let e = 0; e < epoques; e++) {
      const ordre = melanger(X.length, r.alea);
      for (let debut = 0; debut < X.length; debut += LOT) {
        const lot = ordre.slice(debut, debut + LOT);
        r.g.forEach(g => g.fill(0));
        for (const i of lot) { const s = r.scores(X[i]); r.retro(derivee(s, i)); }
        const n = lot.length, c1 = 1 - 0.9 ** ++t, c2 = 1 - 0.999 ** t;
        r.p.forEach((w, k) => {
          const g = r.g[k], mk = m[k], vk = v[k];
          for (let j = 0; j < w.length; j++) {
            let d = g[j] / n;
            if (ressort) d += ressort(k, j, w[j]);
            mk[j] = 0.9 * mk[j] + 0.1 * d; vk[j] = 0.999 * vk[j] + 0.001 * d * d;
            w[j] -= pas * (mk[j] / c1) / (Math.sqrt(vk[j] / c2) + 1e-8);
          }
        });
      }
    }
  }
  /* Dérivée de l'entropie croisée : probabilité donnée - probabilité voulue. */
  function croisee(s, y) { const p = softmax(s); p[y] -= 1; return p; }
  /* Dérivée de la distillation : imiter les anciennes réponses (adoucies). */
  function imiter(s, cible) {
    const n = cible.length, q = softmax(s, n, TEMPERATURE), d = new Float32Array(s.length);
    for (let k = 0; k < n; k++) d[k] = (q[k] - cible[k]) / TEMPERATURE;
    return d;
  }

  /* ---- Les méthodes ---- */
  class FT {
    constructor(o) { this.taille = o.memoire; this.force = o.force; this.mX = []; this.mY = []; }
    demarrer(reseau, X, y) { this.r = reseau; this.suite(X, y); }
    apprendre(X, c) {
      this.ancien = this.r.copie(); this.r.ajouterUneClasse();
      const y = X.map(() => c); this.maj(X, y); this.suite(X, y);
    }
    maj(X, y) { entrainer(this.r, X, (s, i) => croisee(s, y[i])); }
    suite() {}
    scores(x) { return this.r.scores(x); }
  }
  class AvecMemoire extends FT {
    maj(X, y) { [X, y] = this.avecAnciens(X, y); super.maj(X, y); }
    suite(X, y) { this.memoriser(X, y); }
    avecAnciens(X, y) { return [X.concat(this.mX), y.concat(this.mY)]; }
    /* Herding : garder les exemples dont la moyenne reste proche de celle de la classe. */
    memoriser(X, y) {
      for (const c of new Set(y)) {
        const Xc = X.filter((_, i) => y[i] === c);
        const V = Xc.map(x => { const a = this.r.corps(x).slice(), n = Math.hypot(...a) || 1; return a.map(v => v / n); });
        const moy = new Float32Array(H2), somme = new Float32Array(H2), pris = new Set();
        V.forEach(v => v.forEach((t, j) => { moy[j] += t / V.length; }));
        for (let k = 1; k <= Math.min(this.taille, Xc.length); k++) {
          let mieux = -1, dmin = Infinity;
          V.forEach((v, i) => {
            if (pris.has(i)) return;
            let d = 0; for (let j = 0; j < H2; j++) d += ((somme[j] + v[j]) / k - moy[j]) ** 2;
            if (d < dmin) { dmin = d; mieux = i; }
          });
          pris.add(mieux); V[mieux].forEach((t, j) => { somme[j] += t; });
          this.mX.push(Xc[mieux]); this.mY.push(c);
        }
      }
    }
  }
  class EWC extends AvecMemoire {
    maj(X, y) {
      [X, y] = this.avecAnciens(X, y);
      const { F, repere, force } = this;
      entrainer(this.r, X, (s, i) => croisee(s, y[i]),
        { ressort: (k, j, w) => j < F[k].length ? force * F[k][j] * (w - repere[k][j]) : 0 });
    }
    suite(X, y) {
      super.suite(X, y);
      const r = this.r, G = r.p.map(v => new Float32Array(v.length));
      const choix = melanger(X.length, r.alea).slice(0, 400);
      for (const i of choix) {
        r.g.forEach(g => g.fill(0)); r.retro(croisee(r.scores(X[i]), y[i]));
        r.g.forEach((g, k) => { for (let j = 0; j < g.length; j++) G[k][j] += g[j] * g[j] / choix.length; });
      }
      if (this.F) this.F.forEach((f, k) => f.forEach((v, j) => { G[k][j] += v; }));
      this.F = G; this.repere = r.p.map(v => v.slice());
    }
  }
  class EEIL extends AvecMemoire {
    maj(X, y) {
      this.enImitant(...this.avecAnciens(X, y), 1e-3);
      const c = melanger(X.length, this.r.alea).slice(0, this.taille);
      this.enImitant(...this.avecAnciens(c.map(i => X[i]), c.map(i => y[i])), 1e-4);
    }
    enImitant(X, y, pas) {
      const cibles = X.map(x => softmax(this.ancien.scores(x), this.ancien.C, TEMPERATURE));
      entrainer(this.r, X, (s, i) => {
        const a = croisee(s, y[i]), b = imiter(s, cibles[i]);
        return a.map((v, k) => v + b[k]);
      }, { pas });
    }
  }
  class BiC extends AvecMemoire {
    demarrer(r, X, y) { super.demarrer(r, X, y); this.alpha = Array(r.C).fill(1); this.beta = Array(r.C).fill(0); }
    corriger(s) { return s.map((v, k) => v * this.alpha[k] + this.beta[k]); }
    scores(x) { return this.corriger(this.r.scores(x)); }
    maj(Xn, yn) {
      const cote = Math.ceil(0.1 * this.taille), alea = this.r.alea, garde = new Set();
      for (const c of new Set(this.mY)) {
        const pos = this.mY.flatMap((v, i) => v === c ? [i] : []);
        melanger(pos.length, alea).slice(0, cote).forEach(k => garde.add(pos[k]));
      }
      const m = melanger(Xn.length, alea), regl = new Set(m.slice(0, cote));
      const trier = (oui) => [
        this.mX.filter((_, i) => garde.has(i) === oui).concat(Xn.filter((_, i) => regl.has(i) === oui)),
        this.mY.filter((_, i) => garde.has(i) === oui).concat(yn.filter((_, i) => regl.has(i) === oui))];
      const [Xr, yr] = trier(true), [X, y] = trier(false);
      const cibles = X.map(x => softmax(this.corriger(this.ancien.scores(x)), this.ancien.C, TEMPERATURE));
      this.alpha.push(1); this.beta.push(0);
      const n = this.alpha.length, poids = 1 / n;
      entrainer(this.r, X, (s, i) => {
        const sc = this.corriger(s), a = croisee(sc, y[i]), b = imiter(sc, cibles[i]);
        return a.map((v, k) => (poids * v + (1 - poids) * b[k]) * this.alpha[k]);
      });
      /* Réseau figé : on ne règle plus que alpha et beta de la nouvelle classe. */
      const S = Xr.map(x => this.corriger(this.r.scores(x))), o = [1, 0], mo = [0, 0], vo = [0, 0];
      for (let t = 1; t <= 200; t++) {
        const g = [0, 0];
        S.forEach((s, i) => {
          const z = s.slice(); z[n - 1] = o[0] * s[n - 1] + o[1];
          const e = croisee(z, yr[i])[n - 1] / S.length; g[0] += e * s[n - 1]; g[1] += e;
        });
        for (const k of [0, 1]) {
          mo[k] = 0.9 * mo[k] + 0.1 * g[k]; vo[k] = 0.999 * vo[k] + 0.001 * g[k] ** 2;
          o[k] -= 0.02 * (mo[k] / (1 - 0.9 ** t)) / (Math.sqrt(vo[k] / (1 - 0.999 ** t)) + 1e-8);
        }
      }
      this.alpha[n - 1] = o[0]; this.beta[n - 1] = o[1];
    }
  }
  const METHODES = { FT, EWC, EEIL, BiC, "FT-Mem": AvecMemoire };

  /* ---- Déroulement : une méthode qui voit arriver les attaques une par une ---- */
  class Parcours {
    /* `train[c]` et `test[c]` : listes d'exemples de la classe c. `ordre` : classes dans l'ordre
       d'arrivée (la première est le trafic normal). `depart` : nombre de classes connues au début. */
    constructor(o) {
      this.o = o; this.alea = hasard(o.graine); this.vues = o.ordre.slice(0, o.depart);
      this.miseALechelle();
      this.train = o.train.map(l => l.map(x => this.echelle(x)));
      this.test = o.test.map(l => l.map(x => this.echelle(x)));
      this.reference = o.methode === "Référence";
      const [X, y] = this.toutes(), base = this.neuf(X, y);
      if (this.reference) this.r = base;
      else { this.m = new METHODES[o.methode](o); this.m.demarrer(base, X, y); }
    }
    miseALechelle() {
      /* Calculée sur les classes de départ seulement : le modèle ne voit pas l'avenir. */
      const X = this.vues.flatMap(c => this.o.train[c]), d = X[0].length;
      this.moy = new Float32Array(d); this.ec = new Float32Array(d);
      X.forEach(x => { for (let j = 0; j < d; j++) this.moy[j] += x[j] / X.length; });
      X.forEach(x => { for (let j = 0; j < d; j++) this.ec[j] += (x[j] - this.moy[j]) ** 2 / X.length; });
      this.ec = this.ec.map(v => Math.sqrt(v) < 1e-3 ? 1 : Math.sqrt(v));
    }
    echelle(x) { return Float32Array.from(x, (v, j) => Math.max(-5, Math.min(5, (v - this.moy[j]) / this.ec[j]))); }
    toutes() { return [this.vues.flatMap(c => this.train[c]), this.vues.flatMap((c, k) => this.train[c].map(() => k))]; }
    neuf(X, y) {
      const r = new Reseau(X[0].length, this.vues.length, this.alea);
      entrainer(r, X, (s, i) => croisee(s, y[i])); return r;
    }
    get fini() { return this.vues.length === this.o.ordre.length; }
    suivante() {
      const c = this.o.ordre[this.vues.length]; this.vues.push(c);
      if (this.reference) this.r = this.neuf(...this.toutes());
      else this.m.apprendre(this.train[c], this.vues.length - 1);
    }
    /* Tableau de confusion : ligne = vraie classe, colonne = réponse du modèle. */
    bilan() {
      const n = this.vues.length, M = this.vues.map(() => Array(n).fill(0)), qui = this.reference ? this.r : this.m;
      this.vues.forEach((c, k) => this.test[c].forEach(x => {
        const s = qui.scores(x); let b = 0; for (let j = 1; j < n; j++) if (s[j] > s[b]) b = j; M[k][b]++;
      }));
      const f1 = M.map((l, k) => { const vus = l.reduce((a, b) => a + b, 0), dits = M.reduce((a, m) => a + m[k], 0);
        return vus + dits ? 200 * l[k] / (vus + dits) : 0; });
      return { etape: n - this.o.depart, confusion: M, f1, moyenne: f1.reduce((a, b) => a + b, 0) / n };
    }
  }

  if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope) {
    let p;
    self.onmessage = ({ data }) => {
      try {
        if (data.demarrer) p = new Parcours(data.demarrer); else p.suivante();
        self.postMessage(p.bilan());
      } catch (e) { self.postMessage({ erreur: String(e) }); }
    };
  }
  return { Reseau, Parcours, hasard, softmax, croisee, imiter, METHODES };
}
if (typeof module !== "undefined") module.exports = moteur();
