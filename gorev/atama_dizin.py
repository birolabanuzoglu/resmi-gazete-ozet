#!/usr/bin/env python3
"""Atamalar dizini (Is 13, Asama 1, 01.12.2026): ozetlerdeki Atamalar tablolarindan kurum raflari.

Mevzuat raflari gibi her yayinda yayinla.index_yaz sonunda calisir; API kullanmaz, ad hafizadan yazilmaz:
tek kaynak ozetlerdir (ozetten silinen ad bir sonraki yayinda dizinden de kalkar).
Cikti: atamalar/raflar.json, atamalar/yeni.json (son 30 gun), atamalar/r/<kimlik>.json.
Raf kimlikleri mevzuat_dizin.RAFLAR ile ayni ve sabittir; eslesmeyen kurum "diger" rafina gider.
Satir alanlari: t tarih, n sayi, k kurum, g gorev, y yeni, e eski ("" = belirtilmemis), q kaynak,
u ust duzey (1), d kaynakla dogrulanamadi (1; arsiv/durum.json'da gunun "kaynak": "kisa" kaydi varsa).
Bakanlik raflarina atamalar/bakanlar.json (kaynakli eski bakanlar listesi) varsa "bakanlar" olarak eklenir.
Kullanim: python3 gorev/atama_dizin.py [--rapor]
"""
import datetime
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mevzuat_dizin as M  # noqa: E402  (raf tablosu ve kurum eslemesi)

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CIKTI = "atamalar"
YENI_GUN = 30
BOS = re.compile(r"^\s*(belirtilmem|—|-|bilinmiyor|yok\b)", re.I)
# "Sadece ust duzey" suzgeci: tekil yonetim gorevleri ve yardimcilari (uygulamadaki isSeniorPosition'a yakin)
UST = re.compile(r"genel müdür|\bvali|kaymakam|rektör|büyükelçi|\bbaşkan(ı)?\b|\b[iİ]l\b.*müdür|müsteşar|"
                 r"genel sekreter|bakan yardımcı|\bbakan(ı)?\b", re.I)
BILGISIZ = re.compile(r"incelenemedi|okunamad|^atama(\s*\(|\s*karar)", re.I)
RAF_AD = {r[0]: (r[1], r[2]) for r in M.RAFLAR}


def duz(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# Bazi ozetler (ozellikle arsiv) gorevi "Kurum · Gorev" yerine yalniz gorevle yaziyor ("Gaziantep - Oguzeli
# Kaymakami", "Istanbul Hakimligi"); bu satirlar onceden atiliyordu (04.12.2026: 548 satir, 365'i kaymakam).
# Kurum, gorevin turunden cikarilir; cikmazsa kurum bos kalir ve satir "Diger kurumlar" rafina gider.
KURUM_TAHMIN = [
    (re.compile(r"kaymakam|\bvali\b|vali yardımcı|mülki idare", re.I), "İçişleri Bakanlığı"),
    (re.compile(r"hâkim|hakim|savcı|mahkeme", re.I), "Hâkimler ve Savcılar Kurulu"),
    (re.compile(r"müftü|vaiz", re.I), "Diyanet İşleri Başkanlığı"),
    (re.compile(r"büyükelçi|başkonsolos|daimi temsilci", re.I), "Dışişleri Bakanlığı"),
    (re.compile(r"rektör", re.I), "Yükseköğretim Kurulu"),
]


def kurum_tahmin(gorev):
    for kalip, kurum in KURUM_TAHMIN:
        if kalip.search(gorev):
            return kurum
    return ""


def raf_bul(kurum, gorev):
    try:
        r = M.raflari_bul(kurum, "ata", "Atama Kararları", gorev)
    except Exception:  # eslemede beklenmeyen bicim
        r = []
    r = [x for x in (r or []) if x in RAF_AD]
    if not r or (r == ["cb"] and "cumhurbaşkan" not in kurum.lower()):
        return "diger"  # eslesmeyen kurum Cumhurbaskanligi'na degil "Diger kurumlar"a
    return r[0]


def uret(kok=None):
    kok = kok or KOK
    try:
        durum = json.load(open(os.path.join(kok, "arsiv", "durum.json"), encoding="utf-8")).get("gunler", {})
    except (OSError, ValueError):
        durum = {}
    raflar, atlanan = {}, 0
    klasor = os.path.join(kok, "ozetler")
    for ad in sorted(os.listdir(klasor), reverse=True):
        if not (ad.endswith(".html") and ad[:8].isdigit()):
            continue
        t = ad[:8]
        s = open(os.path.join(klasor, ad), encoding="utf-8", errors="replace").read()
        b = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", s)
        if not b:
            continue
        sayi = re.search(r"(\d{3,6})\s+Sayılı", s)  # yayinla.arama_kaydi ile ayni kalip
        dogrulanamadi = 1 if (durum.get(t) or {}).get("kaynak") == "kisa" else 0
        satirlar = re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", b.group(1))
        for tr in satirlar[1:]:
            h = [duz(x) for x in re.findall(r"(?is)<td[^>]*>(.*?)</td>", tr)]
            if len(h) < 3:
                continue
            kurum, _, gorev = h[0].partition(" · ")
            if not gorev and kurum:  # kurumsuz satir: gorev yalniz yazilmis
                kurum, gorev = kurum_tahmin(kurum), kurum
            if not gorev or BILGISIZ.search(h[0]) or not h[2] or BOS.match(h[2]):
                atlanan += 1
                continue
            # 08.12.2026: toplu listeler (ayni unvana cok kisi) tek satirda "; " ile yaziliyor; her kisi ayri kayit olur
            # ki Atamalar sayfasinda ve aramada tek tek gorunsun. Eski gorevli hucresi bu satirlarda kullanilmaz.
            adlar = [a.strip() for a in h[2].split(";") if a.strip()] if ";" in h[2] else [h[2]]
            for ad_ in adlar:
                kayit = {"t": t, "n": sayi.group(1) if sayi else "", "k": kurum, "g": gorev, "y": ad_,
                         "e": "" if (len(adlar) > 1 or BOS.match(h[1] or "-")) else h[1],
                         "q": h[3] if len(h) > 3 else ""}
                if UST.search(gorev):
                    kayit["u"] = 1
                if dogrulanamadi:
                    kayit["d"] = 1
                raflar.setdefault(raf_bul(kurum, gorev), []).append(kayit)
    return raflar, atlanan


def _yaz(yol, veri):
    """Yalniz icerik degistiyse yazar (yeniden uretim idempotent olsun)."""
    metin = json.dumps(veri, ensure_ascii=False, separators=(",", ":")) + "\n"
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    try:
        if open(yol, encoding="utf-8").read() == metin:
            return len(metin.encode("utf-8"))
    except OSError:
        pass
    with open(yol, "w", encoding="utf-8", newline="\n") as f:
        f.write(metin)
    return len(metin.encode("utf-8"))


def yaz(kok=None):
    kok = kok or KOK
    raflar, _ = uret(kok)
    try:
        bakanlar = json.load(open(os.path.join(kok, CIKTI, "bakanlar.json"), encoding="utf-8")).get("raflar", {})
    except (OSError, ValueError):
        bakanlar = {}
    guncel = max((a["t"] for liste in raflar.values() for a in liste), default="")
    ozet = []
    for kimlik, liste in raflar.items():
        ad, grup = RAF_AD.get(kimlik, ("Diğer kurumlar", M.G_DIG))
        veri = {"surum": 1, "id": kimlik, "ad": ad, "say": len(liste), "a": liste}
        if kimlik in bakanlar:  # en yeni baslangic en ustte
            b = dict(bakanlar[kimlik])
            b["liste"] = sorted(b.get("liste", []), key=lambda x: x["bas"][6:] + x["bas"][3:5] + x["bas"][:2], reverse=True)
            veri["bakanlar"] = b
        boyut = _yaz(os.path.join(kok, CIKTI, "r", kimlik + ".json"), veri)
        ozet.append({"id": kimlik, "ad": ad, "grup": grup, "say": len(liste), "son": liste[0]["t"], "boyut": boyut})
    sira = {g: i for i, g in enumerate(M.GRUPLAR)}
    ozet.sort(key=lambda r: (sira.get(r["grup"], 99), -r["say"]))
    if guncel:
        esik = (datetime.date(int(guncel[:4]), int(guncel[4:6]), int(guncel[6:])) - datetime.timedelta(days=YENI_GUN)).strftime("%Y%m%d")
    else:
        esik = ""
    yeni = sorted(({**a, "r": k} for k, liste in raflar.items() for a in liste if a["t"] > esik), key=lambda a: a["t"], reverse=True)
    yb = _yaz(os.path.join(kok, CIKTI, "yeni.json"), {"surum": 1, "guncel": guncel, "a": yeni})
    _yaz(os.path.join(kok, CIKTI, "raflar.json"), {"surum": 1, "guncel": guncel, "yeni": {"say": len(yeni), "boyut": yb},
                                                   "raflar": ozet})
    # Artik olmayan raf dosyalarini kaldir (kimlik degismez ama raf bosalabilir)
    rk = os.path.join(kok, CIKTI, "r")
    for ad in os.listdir(rk):
        if ad.endswith(".json") and ad[:-5] not in raflar:
            os.remove(os.path.join(rk, ad))
    return len(ozet)


def rapor():
    raflar, atlanan = uret()
    toplam = sum(len(v) for v in raflar.values())
    diger = len(raflar.get("diger", []))
    print("raf: %d · atama: %d · bilgisiz atlanan: %d · Diger kurumlar: %d (%%%.1f)" % (
        len(raflar), toplam, atlanan, diger, 100 * diger / max(1, toplam)))
    print("ust duzey: %d · eski bos: %d · dogrulanamadi isaretli: %d" % (
        sum(1 for v in raflar.values() for a in v if a.get("u")), sum(1 for v in raflar.values() for a in v if not a["e"]),
        sum(1 for v in raflar.values() for a in v if a.get("d"))))
    sayac = {}
    for a in raflar.get("diger", []):
        sayac[a["k"]] = sayac.get(a["k"], 0) + 1
    print("Diger'e dusen en sik kurumlar:", sorted(sayac.items(), key=lambda x: -x[1])[:10])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--rapor" in sys.argv:
        rapor()
    else:
        print("raf:", yaz())
