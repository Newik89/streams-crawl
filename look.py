import gzip, collections
import xml.etree.ElementTree as ET
root = ET.parse(gzip.open("al.xml.gz")).getroot()
chans = {}
for c in root.findall("channel"):
    chans[c.get("id")] = [d.text for d in c.findall("display-name")]
print("КАНАЛОВ:", len(chans))
for k, v in chans.items():
    print("  ", k, "|", v)
progs = collections.defaultdict(list)
for p in root.findall("programme"):
    progs[p.get("channel")].append((p.get("start"), p.get("stop"), (p.findtext("title") or "").strip(), (p.findtext("desc") or "").strip()[:120]))
for k in chans:
    rows = sorted(progs.get(k, []))
    if "rtsh" not in (k + " ".join(x or "" for x in chans[k])).lower():
        print("==", k, "передач:", len(rows))
        continue
    titles = collections.Counter(t for _, _, t, _ in rows)
    print("=====", k, "передач:", len(rows), "разных названий:", len(titles), "с", rows[0][0] if rows else "-", "по", rows[-1][0] if rows else "-")
    for t, n in titles.most_common(60):
        print("   %4d  %s" % (n, t))
    print("  --- первые 60 строк подряд")
    for s, e, t, d in rows[:60]:
        print("   ", s, t, "|", d)
