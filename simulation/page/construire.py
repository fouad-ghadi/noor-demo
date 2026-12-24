"""Assemble la page en un seul fichier, `simulateur.html`, qui s'ouvre d'un double-clic,
même sans connexion internet."""
from pathlib import Path

ICI = Path(__file__).parent
page = (ICI / "index.html").read_text(encoding="utf-8")
page = page.replace('<link rel="stylesheet" href="style.css">',
                    f"<style>\n{(ICI / 'style.css').read_text(encoding='utf-8')}</style>")
for nom in ("donnees.js", "moteur.js", "page.js"):
    script = (ICI / nom).read_text(encoding="utf-8")
    assert "</script" not in script
    page = page.replace(f'<script src="{nom}"></script>', f"<script>\n{script}</script>")
assert 'src="' not in page.split("</head>")[1], "un fichier n'a pas été intégré"
(ICI.parent / "simulateur.html").write_text(page, encoding="utf-8")
print("simulateur.html écrit")
