/**
 * Surlignage du passage cité par l'assistant NOOR (panneau « Assistant NOOR »).
 * Testé par src/lib/highlight.test.ts (npm test).
 */

/**
 * Découpe la section du document en morceaux « surlignés » (phrases reprises dans la réponse) ou non.
 * L'extrait peut réunir plusieurs phrases non consécutives : on cherche chacune dans la section.
 */
export function highlightPassage(passage: string, excerpt: string): { text: string; mark: boolean }[] {
  const ranges: [number, number][] = [];
  for (const sentence of excerpt.split(/(?<=[.!?])\s+/)) {
    const s = sentence.trim();
    const start = s ? passage.indexOf(s) : -1;
    if (start >= 0) ranges.push([start, start + s.length]);
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const parts: { text: string; mark: boolean }[] = [];
  let pos = 0;
  for (const [start, end] of ranges) {
    if (start < pos) continue; // phrase déjà couverte
    const gap = passage.slice(pos, start);
    const previous = parts[parts.length - 1];
    if (previous?.mark && gap.trim() === "") {
      previous.text += gap + passage.slice(start, end); // phrases qui se suivent : un seul surlignage
    } else {
      if (gap) parts.push({ text: gap, mark: false });
      parts.push({ text: passage.slice(start, end), mark: true });
    }
    pos = end;
  }
  if (pos < passage.length) parts.push({ text: passage.slice(pos), mark: false });
  return parts;
}
