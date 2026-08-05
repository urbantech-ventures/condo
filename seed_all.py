"""
seed_all.py — Injecte tous les sites du CSV dans YaCy en une seule commande.
Usage : python seed_all.py
"""

import subprocess
import sys
import time

SITES = [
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
    total = len(SITES)
    print(f"Injection de {total} sites dans YaCy...\n")

    ok = 0
    fail = 0

    for i, domain in enumerate(SITES, 1):
        url = f"https://{domain}"
        print(f"[{i:>3}/{total}] {url}", end=" ... ", flush=True)
        try:
            result = subprocess.run(
                [sys.executable, "discovery.py", "seed", url, "2"],
                capture_output=True, text=True, timeout=15
            )
            if "Seed submitted" in result.stdout:
                print("✓")
                ok += 1
            else:
                print(f"⚠ {result.stderr.strip() or result.stdout.strip()}")
                fail += 1
        except subprocess.TimeoutExpired:
            print("✗ timeout")
            fail += 1
        except Exception as e:
            print(f"✗ {e}")
            fail += 1

        # Petite pause pour ne pas surcharger YaCy
        time.sleep(0.3)

    print(f"\n✅ {ok} soumis  ❌ {fail} échoués")
    print("\nAttends 5-10 minutes que YaCy crawle, puis lance :")
    print("  python discovery.py discover")
    print("  python discovery.py batch")

if __name__ == "__main__":
    main()