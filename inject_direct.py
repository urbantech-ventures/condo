"""
inject_direct.py — Injecte les 102 sites immobiliers directement dans
sites.json et discovery_queue.json, sans passer par YaCy/Solr.

Lance : python inject_direct.py
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

SITES_FILE = Path(__file__).parent / 'sites.json'
QUEUE_FILE = Path(__file__).parent / 'discovery_queue.json'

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

def make_title(domain):
    """Génère un titre lisible depuis le domaine."""
    base = domain.split('.')[0]
    base = re.sub(r'^(www|en|eng|english)$', '', base) or domain.split('.')[0]
    return base.replace('-', ' ').replace('_', ' ').title()

def main():
    # Charge sites.json
    if SITES_FILE.exists():
        data = json.loads(SITES_FILE.read_text(encoding='utf-8'))
    else:
        data = {'sites': [], 'categories': {}}

    # Charge la queue
    if QUEUE_FILE.exists():
        queue = json.loads(QUEUE_FILE.read_text(encoding='utf-8'))
    else:
        queue = []

    # Hosts déjà connus
    existing_hosts = {s.get('hostname') or s.get('url', '').split('//')[-1].split('/')[0]
                      for s in data.get('sites', [])}
    queued_hosts = {q['hostname'] for q in queue}

    added_sites = 0
    added_queue = 0
    already = 0

    for domain in REALESTATE_SITES:
        if domain in existing_hosts:
            already += 1
            continue

        # Ajoute dans sites.json
        entry = {
            'hostname': domain,
            'url': f'https://{domain}',
            'title': make_title(domain),
            'keywords': [],
            'categories': [],
            'score': 0,
            'discovered_at': datetime.now(timezone.utc).isoformat(),
        }
        data['sites'].append(entry)
        existing_hosts.add(domain)
        added_sites += 1

        # Ajoute dans la queue si pas déjà dedans
        if domain not in queued_hosts:
            queue.append({
                'hostname': domain,
                'title': make_title(domain),
                'keywords': [],
                'discovered_at': datetime.now(timezone.utc).isoformat(),
            })
            queued_hosts.add(domain)
            added_queue += 1

    # Sauvegarde
    SITES_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=True),
        encoding='utf-8'
    )
    QUEUE_FILE.write_text(
        json.dumps(queue, indent=2, ensure_ascii=True),
        encoding='utf-8'
    )

    print(f"✅ {added_sites} sites ajoutés dans sites.json")
    print(f"✅ {added_queue} sites ajoutés dans la queue")
    print(f"   {already} déjà présents, ignorés")
    print(f"\nTotal sites.json : {len(data['sites'])}")
    print(f"Total queue      : {len(queue)}")
    print(f"\nRelance maintenant :")
    print("  python discovery.py batch")

if __name__ == '__main__':
    main()