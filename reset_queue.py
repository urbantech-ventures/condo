"""
reset_queue.py — Vide la queue et ne garde que les 102 vrais sites immobiliers.
Lance : python reset_queue.py
"""
import json
from datetime import datetime, timezone
from pathlib import Path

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

now = datetime.now(timezone.utc).isoformat()
queue = [
    {'hostname': d, 'title': d, 'keywords': [], 'discovered_at': now}
    for d in REALESTATE_SITES
]

QUEUE_FILE.write_text(json.dumps(queue, indent=2, ensure_ascii=True), encoding='utf-8')
print(f"✅ Queue réinitialisée avec {len(queue)} sites immobiliers.")
print("Relance : python discovery.py batch")