"""
reset_and_seed.py — Repart de zéro proprement.
1. Sauvegarde sites.json et la queue
2. Réinitialise sites.json avec les 13 catégories existantes
3. Vide la queue
4. Soumet les 102 vrais sites immobiliers à YaCy

Lance : python reset_and_seed.py
"""
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SITES_FILE  = Path(__file__).parent / 'sites.json'
QUEUE_FILE  = Path(__file__).parent / 'discovery_queue.json'

# Les 102 sites immobiliers du CSV
REALESTATE_SITES = [
    "dfamerica.com", "dfitaly.com", "dgh-hk.com", "dh-realestate.jp",
    "dhbholding.com", "digitalcorereit.com", "dils.com", "dinkelacker-ag.de",
    "dirc.ae", "discoverylandco.com", "divcowest.com", "dkproperties.com.my",
    "dldc.com.cn", "dlinvest.pl", "dlpr.co.jp", "dmginvestments.com",
    "domagroup.com.au", "domicil-group.de", "donatiimmobiliaregroup.com",
    "dongbucorp.com", "dorsett.com", "douglasdevelopment.com", "douji-c.com",
    "dpipartners.co.jp", "draft-japan.net", "dream-dhr.com", "dream.ca",
    "dresden-invest.com", "drevercapitalmanagement.com", "drhc.com",
    "drm-drm.com", "drmamerica.com", "dsrealestate.co.uk", "dtre.com",
    "dtxs.com", "dukemountcapitalplc.com", "dunmoore.co.uk",
    "dunningcapital.com", "duplex-g.co.jp", "dutaanggadarealty.com",
    "dutaland.com.my", "dweckproperties.com", "dyna888.com",
    "dynastyholding.com", "e-grand.co.jp", "e-mifuku.co.jp", "e-rockwell.com",
    "e-sunpia.co.jp", "eastdilsecured.com", "easterlyreit.com",
    "easternandoriental.com", "eastgroup.net", "eastwood.uk.net",
    "ebgca.com.hk", "ebois.co.jp", "ecajapan.com", "echelonproperty.co",
    "eclipsehotelsgroup.com", "ecoprop.co.jp", "ecoworld.my",
    "ecoworldinternational.com", "edens.com", "edgevl.com.au", "eg.com.au",
    "egh.com.hk", "egwam.com", "ehproperty.com.my", "ekovest.com.my",
    "eldev.com.sg", "electra-re.com", "elevee.id", "elionpartners.com",
    "elitz-holdings.co.jp", "elmecommunities.com", "elwoodfunds.com",
    "elysianresidences.com", "emi-nk.com", "eminence-partners.com",
    "emira.co.za", "emlakkonut.com.tr", "en.aoyuan.com.cn",
    "en.aoyuanjksh.com", "en.argylehotels.com", "en.asrrealestate.nl",
    "en.cnhuafag.com", "en.eehjapan.com", "en.gemdalepi.com",
    "en.jinkeservice.com", "en.ming-fa.com", "en.onewo.com",
    "en.uninest-japan.com", "en.weiyeholdings.com", "en.yincheng.hk",
    "en.zensunenterprises.com", "energyshares.jp", "enewill.com",
    "eng.booyoung.co.kr", "eng.daishin.com", "engelhardt.group",
    "english.bucg.com", "english.ktcu.or.kr",
]

def main():
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1. Sauvegarde
    for f in [SITES_FILE, QUEUE_FILE]:
        if f.exists():
            bak = f.with_suffix(f'.backup_{ts}.json')
            shutil.copy2(f, bak)
            print(f"Sauvegarde : {bak.name}")

    # 2. Récupère les catégories existantes
    categories = {}
    if SITES_FILE.exists():
        try:
            data = json.loads(SITES_FILE.read_text(encoding='utf-8'))
            categories = data.get('categories', {})
            print(f"Catégories récupérées : {len(categories)}")
        except Exception:
            pass

    # 3. Reset sites.json (vide, catégories conservées)
    fresh = {'sites': [], 'categories': categories}
    SITES_FILE.write_text(
        json.dumps(fresh, indent=2, ensure_ascii=True),
        encoding='utf-8'
    )
    print("sites.json réinitialisé (0 sites, catégories conservées)")

    # 4. Vide la queue
    QUEUE_FILE.write_text('[]', encoding='utf-8')
    print("discovery_queue.json vidée\n")

    # 5. Soumet les 102 seeds à YaCy
    total = len(REALESTATE_SITES)
    print(f"Injection de {total} sites immobiliers dans YaCy...\n")
    ok = 0
    for i, domain in enumerate(REALESTATE_SITES, 1):
        url = f"https://{domain}"
        print(f"[{i:>3}/{total}] {url}", end=" ... ", flush=True)
        try:
            r = subprocess.run(
                [sys.executable, "discovery.py", "seed", url, "2"],
                capture_output=True, text=True, timeout=15
            )
            if "Seed submitted" in r.stdout:
                print("✓")
                ok += 1
            else:
                print(f"⚠ {r.stderr.strip() or r.stdout.strip()}")
        except Exception as e:
            print(f"✗ {e}")
        time.sleep(0.2)

    print(f"\n✅ {ok}/{total} seeds soumis à YaCy")
    print("\nAttends 5-10 min que YaCy crawle, puis lance dans l'ordre :")
    print("  python discovery.py discover")
    print("  python discovery.py status")
    print("  python discovery.py batch")

if __name__ == '__main__':
    main()