#!/usr/bin/env python3
"""
ดึงสถานที่ท่องเที่ยวและที่พักรายจังหวัดจาก OpenStreetMap (Overpass API)
แล้วบันทึกเป็น places.js ให้เว็บ "เที่ยวตามฤดู" อ่าน

วิธีใช้ (ไม่ต้องติดตั้งอะไรเพิ่ม ใช้ Python 3.8 ขึ้นไป):
    python fetch_osm.py index.html
    python fetch_osm.py index.html --places 20 --stays 15

- อ่านรายชื่อจังหวัดจากข้อมูลแผนที่ใน index.html โดยตรง
- ผลที่ดึงแล้วเก็บไว้ในโฟลเดอร์ osm_cache/ ถ้าสคริปต์หยุดกลางทาง รันซ้ำจะทำต่อจากเดิม
- ใช้เวลาประมาณ 20-40 นาที เพราะต้องเว้นช่วงระหว่างคำขอ เพื่อไม่ให้เซิร์ฟเวอร์ฟรีบล็อก
- ข้อมูลเป็นของ OpenStreetMap contributors (ODbL) ต้องใส่เครดิตท้ายเว็บ
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request, urllib.error

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
CACHE_DIR = "osm_cache"

# ---------- หมวดหมู่ ----------
# (ชื่อไทย, ฤดู, ระดับงบ)
PLACE_TYPES = {
    "waterfall":        ("น้ำตก", "rainy", 1),
    "beach":            ("หาด", "summer", 1),
    "island":           ("เกาะ", "summer", 2),
    "peak":             ("ยอดเขา", "winter", 1),
    "viewpoint":        ("จุดชมวิว", "winter", 1),
    "cave":             ("ถ้ำ", "rainy", 1),
    "hot_spring":       ("บ่อน้ำพุร้อน", "winter", 1),
    "national_park":    ("อุทยานแห่งชาติ", "rainy", 1),
    "nature_reserve":   ("เขตอนุรักษ์ธรรมชาติ", "rainy", 1),
    "museum":           ("พิพิธภัณฑ์", "winter", 1),
    "zoo":              ("สวนสัตว์", "winter", 2),
    "theme_park":       ("สวนสนุก", "winter", 2),
    "aquarium":         ("พิพิธภัณฑ์สัตว์น้ำ", "summer", 2),
    "archaeological":   ("โบราณสถาน", "winter", 1),
    "castle":           ("ปราสาท/ป้อมปราการ", "winter", 1),
    "ruins":            ("ซากโบราณสถาน", "winter", 1),
    "worship":          ("วัด/ศาสนสถาน", "winter", 1),
    "attraction":       ("สถานที่ท่องเที่ยว", "winter", 1),
}
STAY_TYPES = {
    "hotel": ("โรงแรม", 2), "resort": ("รีสอร์ต", 2), "guest_house": ("เกสต์เฮาส์", 1),
    "hostel": ("โฮสเทล", 1), "motel": ("โมเทล", 1), "chalet": ("บ้านพัก", 2),
}
# ที่พักไม่มีข้อมูลฤดูในแผนที่ จึงเดาจากภูมิภาค: ฝั่งทะเล = ร้อน, ที่เหลือ = หนาว
STAY_SEASON_BY_REGION = {"north": "winter", "northeast": "winter", "central": "winter",
                         "east": "summer", "west": "summer", "south": "summer"}

THAI = re.compile(r"[\u0E00-\u0E7F]")


def build_query(prov):
    p = re.escape(prov)
    return f"""[out:json][timeout:120];
area["boundary"="administrative"]["admin_level"="4"][~"^name(:th)?$"~"^(จังหวัด)?{p}$"]->.a;
(
  nwr(area.a)["tourism"~"^(attraction|viewpoint|museum|zoo|theme_park|aquarium)$"]["name"];
  nwr(area.a)["waterway"="waterfall"]["name"];
  nwr(area.a)["natural"~"^(beach|peak|cave_entrance|hot_spring)$"]["name"];
  nwr(area.a)["historic"~"^(archaeological_site|castle|ruins)$"]["name"];
  nwr(area.a)["boundary"="national_park"]["name"];
  nwr(area.a)["leisure"="nature_reserve"]["name"];
  nwr(area.a)["place"="island"]["name"];
  nwr(area.a)["amenity"="place_of_worship"]["wikidata"]["name"];
  nwr(area.a)["tourism"~"^(hotel|resort|guest_house|hostel|motel|chalet)$"]["name"];
);
out tags center 5000;"""


def fetch(prov):
    """ดึงข้อมูลหนึ่งจังหวัด พร้อม cache และ retry"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, prov + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f), True
    body = urllib.parse.urlencode({"data": build_query(prov)}).encode("utf-8")
    last = None
    for attempt in range(6):
        url = ENDPOINTS[attempt % len(ENDPOINTS)]
        try:
            req = urllib.request.Request(url, data=body, headers={
                "User-Agent": "tiew-tam-ruedu-student-project/1.0",
                "Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read().decode("utf-8"))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            return data, False
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            wait = 15 * (attempt + 1)
            print(f"   ลองใหม่ ({attempt + 1}/6) เพราะ {e} รอ {wait} วินาที")
            time.sleep(wait)
    raise RuntimeError(f"ดึง {prov} ไม่สำเร็จ: {last}")


# ---------- จัดประเภท ----------
def classify_place(t):
    if t.get("waterway") == "waterfall": return "waterfall"
    n = t.get("natural")
    if n == "beach": return "beach"
    if n == "peak": return "peak"
    if n == "cave_entrance": return "cave"
    if n == "hot_spring": return "hot_spring"
    if t.get("boundary") == "national_park": return "national_park"
    if t.get("leisure") == "nature_reserve": return "nature_reserve"
    if t.get("place") == "island": return "island"
    h = t.get("historic")
    if h == "archaeological_site": return "archaeological"
    if h in ("castle", "ruins"): return h
    if t.get("amenity") == "place_of_worship": return "worship"
    tour = t.get("tourism")
    if tour in ("viewpoint", "museum", "zoo", "theme_park", "aquarium", "attraction"): return tour
    return None


def score(t, bonus=0):
    s = bonus
    for k, w in (("wikidata", 3), ("wikipedia", 3), ("website", 1), ("contact:website", 1), ("name:th", 1),
                 ("name:en", 1), ("image", 1), ("description", 1), ("stars", 1), ("phone", 1), ("contact:phone", 1)):
        if t.get(k): s += w
    return s


def stars_of(t):
    m = re.match(r"\d", str(t.get("stars", "")))
    return int(m.group()) if m else 0


def pick_name(t):
    return (t.get("name:th") or t.get("name") or "").strip()


def build_items(prov, region, data, n_places, n_stays):
    places, stays, seen = [], [], set()
    for el in data.get("elements", []):
        t = el.get("tags", {})
        name = pick_name(t)
        if not name or len(name) < 2:
            continue
        c = el.get("center") or {"lat": el.get("lat"), "lon": el.get("lon")}
        if c.get("lat") is None:
            continue
        if t.get("tourism") in STAY_TYPES:
            kind_key = t["tourism"]
            key = ("stay", name)
            if key in seen: continue
            seen.add(key)
            label, budget = STAY_TYPES[kind_key]
            st = stars_of(t)
            if st >= 4: budget = 3
            elif st == 3 and kind_key in ("hotel", "resort"): budget = 2
            blurb = label + (f" {st} ดาว" if st else "")
            stays.append((score(t), label, {
                "name": name, "kind": "stay", "season": STAY_SEASON_BY_REGION.get(region, "winter"),
                "provinces": [prov], "budget": budget, "blurb": blurb + " " + loc_text(prov),
                "lat": round(c["lat"], 5), "lon": round(c["lon"], 5), "osm": 1}))
            continue
        ck = classify_place(t)
        if not ck:
            continue
        key = ("place", name)
        if key in seen: continue
        seen.add(key)
        label, season, budget = PLACE_TYPES[ck]
        bonus = 3 if ck == "national_park" else 0
        desc = t.get("description:th") or (t.get("description") if THAI.search(t.get("description", "")) else "")
        blurb = f"{label} {loc_text(prov)}" + (f" {desc.strip()}" if desc else "")
        places.append((score(t, bonus), label, {
            "name": name, "kind": "place", "season": season, "provinces": [prov], "budget": budget,
            "blurb": blurb[:160], "lat": round(c["lat"], 5), "lon": round(c["lon"], 5), "osm": 1}))
    return diversify(places, n_places, 6) + diversify(stays, n_stays, 8)


def loc_text(prov):
    return "ใน" + (prov if prov == "กรุงเทพมหานคร" else "จังหวัด" + prov)


def diversify(rows, limit, per_type):
    """เรียงตามคะแนน แต่จำกัดจำนวนต่อประเภท ไม่ให้ประเภทเดียวกินที่ทั้งหมด"""
    rows.sort(key=lambda r: -r[0])
    out, count = [], {}
    for _, label, item in rows:
        if count.get(label, 0) >= per_type: continue
        count[label] = count.get(label, 0) + 1
        out.append(item)
        if len(out) >= limit: break
    return out


def read_provinces(html_path):
    with open(html_path, encoding="utf-8") as f:
        html = f.read()
    m = re.search(r'<script id="map-data" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        sys.exit("หา map-data ใน HTML ไม่เจอ ตรวจว่าใส่ชื่อไฟล์ index.html ถูกไหม")
    return [(p["n"], p["r"]) for p in json.loads(m.group(1))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("html", help="ไฟล์ HTML ของเว็บ เช่น index.html")
    ap.add_argument("--places", type=int, default=20, help="จำนวนสถานที่ต่อจังหวัด (ค่าเริ่มต้น 20)")
    ap.add_argument("--stays", type=int, default=15, help="จำนวนที่พักต่อจังหวัด (ค่าเริ่มต้น 15)")
    ap.add_argument("--out", default="places.js")
    a = ap.parse_args()

    provs = read_provinces(a.html)
    print(f"พบ {len(provs)} จังหวัด")
    items, empty = [], []
    for i, (prov, region) in enumerate(provs, 1):
        print(f"[{i}/{len(provs)}] {prov}")
        try:
            data, cached = fetch(prov)
        except RuntimeError as e:
            print("  ข้าม:", e); empty.append(prov); continue
        got = build_items(prov, region, data, a.places, a.stays)
        if not got: empty.append(prov)
        print(f"   ได้ {sum(1 for x in got if x['kind']=='place')} สถานที่, {sum(1 for x in got if x['kind']=='stay')} ที่พัก"
              + (" (จาก cache)" if cached else ""))
        items.extend(got)
        if not cached:
            time.sleep(6)

    with open(a.out, "w", encoding="utf-8") as f:
        f.write("/* ข้อมูลจาก OpenStreetMap contributors (ODbL) ดึงด้วย fetch_osm.py */\n")
        f.write("window.PLACES = " + json.dumps(items, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"\nบันทึก {len(items)} รายการลง {a.out}")
    if empty:
        print("จังหวัดที่ไม่ได้ข้อมูล (รันซ้ำเพื่อลองใหม่ได้):", ", ".join(empty))


if __name__ == "__main__":
    main()
