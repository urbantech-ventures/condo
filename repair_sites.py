"""
repair_sites.py — Répare sites.json corrompu.
Lance : python repair_sites.py
"""
import json
import shutil
from pathlib import Path
from datetime import datetime

SITES_FILE = Path(__file__).parent / 'sites.json'

def repair():
    if not SITES_FILE.exists():
        print("sites.json introuvable.")
        return

    # Sauvegarde
    backup = SITES_FILE.with_suffix(f'.backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json')
    shutil.copy2(SITES_FILE, backup)
    print(f"Sauvegarde créée : {backup.name}")

    raw = SITES_FILE.read_text(encoding='utf-8', errors='replace')
    print(f"Taille du fichier : {len(raw):,} caractères")

    # Tentative 1 : parsing direct
    try:
        data = json.loads(raw)
        print(f"✅ Le fichier est valide ! {len(data.get('sites', []))} sites.")
        return
    except json.JSONDecodeError as e:
        print(f"❌ Corrompu à char {e.pos} (ligne {e.lineno}, col {e.colno})")
        corrupt_pos = e.pos

    # Tentative 2 : tronquer juste avant la corruption
    print("Tentative de réparation par troncature...")

    # On cherche la dernière entrée complète avant la corruption
    candidate_raw = raw[:corrupt_pos]

    # Cherche le dernier '}' qui ferme un objet site complet
    last_brace = candidate_raw.rfind('\n  }')
    if last_brace == -1:
        last_brace = candidate_raw.rfind('}')

    if last_brace != -1:
        # Reconstruit un JSON valide
        truncated = candidate_raw[:last_brace + 4]  # inclut '  }'
        # Ferme le tableau sites et l'objet racine
        candidate = truncated + '\n  ]\n}'

        # Vérifie si ça parse
        try:
            data = json.loads(candidate)
            sites_count = len(data.get('sites', []))
            print(f"✅ Réparé ! {sites_count} sites récupérés.")
            SITES_FILE.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding='utf-8'
            )
            print(f"sites.json réécrit avec succès.")
            return
        except json.JSONDecodeError as e2:
            print(f"Tentative 2 échouée : {e2}")

    # Tentative 3 : reset propre en gardant les categories
    print("Tentative 3 : extraction des catégories + reset des sites...")
    try:
        # Cherche le bloc "categories" dans le raw
        cat_start = raw.find('"categories"')
        if cat_start != -1:
            # Essaie de parser depuis "categories" jusqu'à la fin
            # On cherche la structure categories en la récupérant
            brace_depth = 0
            cat_obj_start = raw.find('{', cat_start)
            i = cat_obj_start
            while i < len(raw):
                if raw[i] == '{':
                    brace_depth += 1
                elif raw[i] == '}':
                    brace_depth -= 1
                    if brace_depth == 0:
                        cat_json = raw[cat_obj_start:i+1]
                        categories = json.loads(cat_json)
                        print(f"  → {len(categories)} catégories récupérées.")
                        break
                i += 1
        else:
            categories = {}
    except Exception:
        categories = {}
        print("  → Impossible de récupérer les catégories, reset total.")

    data = {'sites': [], 'categories': categories}
    SITES_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding='utf-8'
    )
    print(f"✅ sites.json réinitialisé ({len(categories)} catégories conservées, sites à re-crawler).")
    print(f"\nRelance ensuite :")
    print("  python seed_all.py      ← réinjecte les 102 sites")
    print("  python discovery.py discover")
    print("  python discovery.py batch")

if __name__ == '__main__':
    repair()