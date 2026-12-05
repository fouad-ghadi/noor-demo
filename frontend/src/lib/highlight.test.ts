import { describe, expect, it } from "vitest";

import { highlightPassage } from "./highlight";

const PASSAGE =
  "Adulte : 1 g deux fois par jour. Enfant : 25 à 50 mg/kg/jour. Chez l'enfant de moins de 6 ans, utiliser la suspension.";

describe("highlightPassage", () => {
  it("surligne les phrases de l'extrait, même non consécutives", () => {
    const parts = highlightPassage(PASSAGE, "Adulte : 1 g deux fois par jour. Chez l'enfant de moins de 6 ans, utiliser la suspension.");
    expect(parts.filter((p) => p.mark).map((p) => p.text)).toEqual([
      "Adulte : 1 g deux fois par jour.",
      "Chez l'enfant de moins de 6 ans, utiliser la suspension.",
    ]);
    // Rien n'est perdu : les morceaux mis bout à bout redonnent la section entière
    expect(parts.map((p) => p.text).join("")).toBe(PASSAGE);
  });

  it("ne surligne rien si l'extrait n'est pas dans la section", () => {
    const parts = highlightPassage(PASSAGE, "Phrase absente.");
    expect(parts).toEqual([{ text: PASSAGE, mark: false }]);
  });

  it("surligne toute la section quand elle est citée en entier", () => {
    expect(highlightPassage(PASSAGE, PASSAGE)).toEqual([{ text: PASSAGE, mark: true }]);
  });
});
