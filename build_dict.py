#!/usr/bin/env python3
"""Parse JMdict_e.gz into a compact SQLite EN↔JA dictionary.

Extracts word pairs, prioritizing common/frequent translations.
The JMdict priority tags (news1, ichi1, spec1, gai1) indicate frequency.

Usage: python3 build_dict.py [input.gz] [output.db]
"""

import gzip
import sqlite3
import sys
import xml.etree.ElementTree as ET

INPUT = sys.argv[1] if len(sys.argv) > 1 else '/tmp/JMdict_e.gz'
OUTPUT = sys.argv[2] if len(sys.argv) > 2 else 'dictionary.db'

# Priority tags that indicate common/frequent words
FREQ_TAGS = {'news1', 'news2', 'ichi1', 'ichi2', 'spec1', 'spec2', 'gai1', 'gai2'}

def parse_jmdict(path):
    """Parse JMdict XML and yield (japanese, english, priority) tuples."""
    print(f'Parsing {path}...')
    with gzip.open(path, 'rb') as f:
        # JMdict uses some entities we need to handle
        raw = f.read()

    import re
    xml_str = raw.decode('utf-8')
    # Extract entity definitions (names can contain hyphens)
    entities = dict(re.findall(r'<!ENTITY\s+([\w-]+)\s+"([^"]*)"', xml_str))
    # Strip everything before <JMdict>
    idx = xml_str.find('<JMdict>')
    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml_str[idx:]
    # Replace entity references with text values
    for name, val in entities.items():
        xml_str = xml_str.replace(f'&{name};', val)
    # Remove any remaining entity refs (including hyphenated names)
    xml_str = re.sub(r'&[\w-]+;', '', xml_str)

    root = ET.fromstring(xml_str)
    count = 0

    for entry in root.findall('entry'):
        # Get Japanese readings
        ja_words = []
        for k_ele in entry.findall('k_ele'):
            keb = k_ele.find('keb')
            if keb is not None and keb.text:
                # Check priority
                pri_tags = {p.text for p in k_ele.findall('ke_pri')}
                freq = len(pri_tags & FREQ_TAGS)
                ja_words.append((keb.text, freq))

        for r_ele in entry.findall('r_ele'):
            reb = r_ele.find('reb')
            if reb is not None and reb.text:
                pri_tags = {p.text for p in r_ele.findall('re_pri')}
                freq = len(pri_tags & FREQ_TAGS)
                ja_words.append((reb.text, freq))

        # Get English glosses
        en_words = []
        for sense in entry.findall('sense'):
            for gloss in sense.findall('gloss'):
                if gloss.text:
                    en_words.append(gloss.text.lower().strip())

        # Yield all pairs
        for ja, freq in ja_words:
            for en in en_words:
                yield (ja, en, freq)
                count += 1

    print(f'Extracted {count} word pairs')

def build_db(pairs, db_path):
    """Build SQLite dictionary from word pairs."""
    conn = sqlite3.connect(db_path)
    conn.execute('DROP TABLE IF EXISTS dict')
    conn.execute('''CREATE TABLE dict (
        ja TEXT NOT NULL,
        en TEXT NOT NULL,
        freq INTEGER DEFAULT 0
    )''')
    conn.execute('CREATE INDEX idx_en ON dict(en)')
    conn.execute('CREATE INDEX idx_ja ON dict(ja)')

    batch = []
    seen = set()
    for ja, en, freq in pairs:
        key = (ja, en)
        if key in seen:
            continue
        seen.add(key)
        batch.append((ja, en, freq))
        if len(batch) >= 10000:
            conn.executemany('INSERT INTO dict VALUES (?,?,?)', batch)
            batch = []

    if batch:
        conn.executemany('INSERT INTO dict VALUES (?,?,?)', batch)

    conn.commit()
    rows = conn.execute('SELECT COUNT(*) FROM dict').fetchone()[0]
    print(f'Dictionary: {rows} entries in {db_path}')

    # Stats
    freq_rows = conn.execute('SELECT COUNT(*) FROM dict WHERE freq > 0').fetchone()[0]
    print(f'High-frequency entries: {freq_rows}')
    conn.close()

if __name__ == '__main__':
    pairs = parse_jmdict(INPUT)
    build_db(pairs, OUTPUT)
