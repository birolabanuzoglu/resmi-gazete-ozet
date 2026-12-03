#!/usr/bin/env python3
"""Mevzuat ilişkileri (İş 14, madde 3 ve 6; 02.12.2026): değişiklik zinciri ve düzeltme bağları.

Her yayında yayinla.index_yaz sonunda (mevzuat_yaz'dan sonra) çalışır; API kullanmaz, ad ve sayı uydurmaz: tek kaynak
özetlerdeki madde başlıklarıdır (mevzuat_dizin.maddeler). Geçmiş arşivin tamamı her yayında baştan taranır; ayrı bir
"geçmişi güncelleme" betiği gerekmez.

1) Değişiklik zinciri: başlıktan temel mevzuat adı çıkarılır ("… Yönetmeliğinde Değişiklik Yapılmasına Dair Yönetmelik"
   -> "… Yönetmeliği"). Anahtar: temel ad + kurum rafı (aynı adlı ama ayrı kurumların mevzuatı birleşmesin). İki ya da daha
   çok kaydı olan zincirler alınır. "Bazı Kanunlarda" gibi toplu değişiklikler zincire girmez.
2) Düzeltme bağı: başlığında "Düzeltme" geçen madde, andığı kararın tarih ve numarasıyla ("29/6/2024 Tarihli ve 8688 Sayılı
   … Kararı") asıl maddeye bağlanır: o tarihten sonraki 60 gün içinde, düzeltmeden önce yayımlanmış, başlığında aynı numara
   geçen tek madde. Tek aday yoksa bağlanmaz (rapor sayar).

Çıktı: mevzuat/iliski/YYYYMM.json (o ayın günlerindeki maddeler için; gün sayfası yalnız kendi ayının dosyasını indirir):
  {"surum":1, "c": {zincir: [[t, n, b, adres], ...]}, "z": {madde: zincir}, "d": {madde: [t, n, b, adres]}}
  madde anahtarı: resmî adresin "resmigazete.gov.tr/eskiler/…" kısmı (küçük harf). Zincir en yeni başta, en çok 20 kayıt.
Kullanım: python3 gorev/iliski_dizin.py [--rapor]
"""
import datetime
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mevzuat_dizin as M  # noqa: E402

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZINCIR_EN_COK = 20
# Zincire yalnız mevzuat türleri girer (yargı kararları, atamalar, ilanlar değil): mevzuat_dizin tür anahtarları
MEVZUAT_TURU = {"kan", "khk", "yon", "teb", "kar"}
DUZELTME_GUN = 60

# Değişiklik başlığında temel adın bittiği yer (ilk geçen)
TETIK = re.compile(r"\s+(?:Bazı Maddelerinin|Bir Maddesinin|Değişiklik Yapılmasına|Değişiklik Yapılması|Yürürlükten Kaldırılmasına|"
                   r"Ek ve Değişiklik|Geçici Madde Eklenmesine|Ek Madde Eklenmesine)")
# Temel adın son sözcüğünün çekimli hâli -> yalın hâli
CEKIM = {
    "yönetmeliğinde": "Yönetmeliği", "yönetmeliğinin": "Yönetmeliği", "yönetmeliğine": "Yönetmeliği",
    "yönetmelikte": "Yönetmelik", "yönetmeliğin": "Yönetmelik",
    "tebliğinde": "Tebliği", "tebliğinin": "Tebliği", "tebliğde": "Tebliğ", "tebliğin": "Tebliğ",
    "kararında": "Kararı", "kararının": "Kararı", "kararda": "Karar", "kararın": "Karar",
    "kanununda": "Kanunu", "kanununun": "Kanunu",
    "kararnamesinde": "Kararnamesi", "kararnamesinin": "Kararnamesi", "kararnamede": "Kararname",
    "esaslarında": "Esasları", "esaslarının": "Esasları", "esaslarda": "Esaslar", "esasların": "Esaslar",
    "listesinde": "Listesi", "listede": "Liste", "statüsünde": "Statüsü", "statüsünün": "Statüsü",
    "anlaşmasında": "Anlaşması", "anlaşmada": "Anlaşma", "tarifesinde": "Tarifesi", "tarifesinin": "Tarifesi",
    "yönergesinde": "Yönergesi", "yönergesinin": "Yönergesi", "yönergede": "Yönerge",
    "tüzüğünde": "Tüzüğü", "tüzüğünün": "Tüzüğü", "sözleşmesinde": "Sözleşmesi", "sözleşmesinin": "Sözleşmesi",
    "cetvelinde": "Cetveli", "cetvellerde": "Cetveller", "planında": "Planı", "programında": "Programı",
}
TOPLU = {"kanunlarda", "kararnamelerde", "kararnamelerinde", "yönetmeliklerde", "tebliğlerde", "kararlarda"}
KARAR_SAYISI = re.compile(r"\s*\((?:Karar Sayısı|Karar No)\s*:[^)]*\)\s*$", re.I)
KESME = re.compile(r"^(.*\))\s*['’](?:n?d[ae]|n?t[ae]|n?[iıuü]n)$")


def kucuk(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


def katla(s):
    """Anahtar için: küçük harf, Türkçe harf farkı ve noktalama yok, tek boşluk."""
    s = kucuk(s).translate(str.maketrans("çğıöşüâîû", "cgiosuaiu"))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s/()]", " ", s)).strip()


def temel_ad(baslik):
    """Değişiklik/kaldırma başlığından temel mevzuat adı; asıl yayımda başlığın kendisi. Çözülemezse None."""
    b = re.sub(r"\s+", " ", baslik).strip()
    m = TETIK.search(b)
    if not m:
        return KARAR_SAYISI.sub("", b) or None  # asıl yayım: "X Hakkında Karar (Karar Sayısı: 1234)" -> "X Hakkında Karar"
    on = b[:m.start()].strip()
    if not on:
        return None
    kelimeler = on.split(" ")
    son = kelimeler[-1]
    k = kucuk(son)
    if k in TOPLU or kelimeler[0].lower() == "bazı":
        return None
    kesme = KESME.match(son)
    if kesme:  # "… Tebliği (Seri No: 22)'nde"
        kelimeler[-1] = kesme.group(1)
    elif k in CEKIM:
        kelimeler[-1] = CEKIM[k]
    else:
        return None
    ad = " ".join(kelimeler).strip()
    return ad if len(ad) >= 8 else None


def anahtar(adres, tarih):
    """Maddenin resmî adresinin ortak biçimi (gün sayfasındaki bağlantıyla karşılaştırmak için)."""
    if not re.match(r"https?:", adres or ""):
        adres = "https://www.resmigazete.gov.tr/eskiler/%s/%s/%s%s" % (tarih[:4], tarih[4:6], tarih, adres or "")
    return re.sub(r"^https?://(www\.)?", "", adres).lower()


def tam_adres(adres, tarih):
    return adres if re.match(r"https?:", adres or "") else \
        "https://www.resmigazete.gov.tr/eskiler/%s/%s/%s%s" % (tarih[:4], tarih[4:6], tarih, adres or "")


def kayitlar(klasor):
    """Bütün özetlerdeki maddeler: (tarih, sayı, başlık, adres, raf, tür)."""
    out = []
    for ad in sorted(os.listdir(klasor)):
        if not re.fullmatch(r"\d{8}\.html", ad):
            continue
        tarih = ad[:8]
        with open(os.path.join(klasor, ad), encoding="utf-8") as f:
            ozet = f.read()
        try:
            liste = M.maddeler(ozet, tarih)
        except Exception:
            continue
        for _sira, kayit, kurum, bolum_adi in liste:
            try:
                raf = (M.raflari_bul(kurum, kayit["k"], bolum_adi, kayit["b"]) or ["diger"])[0]
            except Exception:
                raf = "diger"
            out.append((tarih, kayit.get("n", ""), kayit["b"], kayit.get("h", ""), raf, kayit.get("k", "dig")))
    return out


def _tarih(t):
    return datetime.date(int(t[:4]), int(t[4:6]), int(t[6:]))


def uret(kok=None):
    kok = kok or KOK
    hepsi = kayitlar(os.path.join(kok, "ozetler"))
    # 1) Zincirler
    zincir, degisiklikli = {}, set()
    for tarih, sayi, baslik, adres, raf, tur in hepsi:
        if tur not in MEVZUAT_TURU:
            continue
        ad = temel_ad(baslik)
        if not ad:
            continue
        k = katla(ad) + "|" + raf
        zincir.setdefault(k, []).append((tarih, sayi, baslik, adres))
        if TETIK.search(baslik):
            degisiklikli.add(k)
    # En az iki kayıt ve en az bir değişiklik/kaldırma kaydı (aynı başlıkla her gün çıkan yayınlar zincir değildir)
    # Sıralama anahtarı tam kayıttır: aynı gün ve aynı başlıklı kayıtlar kümenin (set) karma sırasına kalmasın; yoksa
    # aynı girdiden her çalıştırmada farklı dosya çıkar ve her yayında gereksiz değişiklik oluşur.
    zincir = {k: sorted(set(v), key=lambda x: (x[0], x[2], x[1] or "", x[3] or ""), reverse=True)
              for k, v in zincir.items()
              if k in degisiklikli and len({(x[0], x[2]) for x in v}) >= 2}
    # 2) Düzeltmeler
    atif = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+Tarihli\s+ve\s+(.+?)\s+Sayılı", re.I)
    bag, bagsiz = {}, 0
    for tarih, sayi, baslik, adres, raf, _tur in hepsi:
        if "düzeltme" not in kucuk(baslik) or not ("ile ilgili" in kucuk(baslik) or kucuk(baslik).startswith("düzeltme")):
            continue
        m = atif.search(baslik)
        if not m:
            bagsiz += 1
            continue
        try:
            bas = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            bagsiz += 1
            continue
        numara = m.group(4).strip()
        parcalar = [p.strip() for p in re.split(r",", numara) if re.search(r"\d", p)]
        adaylar = []
        for t2, s2, b2, a2, _r2, _k2 in hepsi:
            if t2 >= tarih or "düzeltme" in kucuk(b2):
                continue
            gun = (_tarih(t2) - bas).days
            if gun < 0 or gun > DUZELTME_GUN:
                continue
            if all(re.search(r"(?<![\d/])" + re.escape(re.sub(r"^[EK]\s*:\s*", "", p)) + r"(?![\d/])", b2) for p in parcalar):
                adaylar.append((t2, s2, b2, a2))
        adaylar = list(dict.fromkeys(adaylar))
        if len(adaylar) == 1:
            t2, s2, b2, a2 = adaylar[0]
            bag[(t2, anahtar(a2, t2))] = [tarih, sayi, baslik, tam_adres(adres, tarih)]
        else:
            bagsiz += 1
    # 3) Aylık dosyalar
    aylar = {}
    for k, liste in zincir.items():
        kimlik = hashlib.sha1(k.encode("utf-8")).hexdigest()[:10]
        kisa = [[t, s, b, tam_adres(a, t)] for t, s, b, a in liste[:ZINCIR_EN_COK]]
        for t, _s, _b, a in liste:
            ay = aylar.setdefault(t[:6], {"c": {}, "z": {}, "d": {}})
            ay["c"][kimlik] = kisa
            ay["z"][anahtar(a, t)] = kimlik
    for (t, ana), duz in bag.items():
        aylar.setdefault(t[:6], {"c": {}, "z": {}, "d": {}})["d"][ana] = duz
    return aylar, len(zincir), len(bag), bagsiz


def yaz(kok=None):
    kok = kok or KOK
    aylar, z, d, _ = uret(kok)
    klasor = os.path.join(kok, "mevzuat", "iliski")
    os.makedirs(klasor, exist_ok=True)
    toplam = 0
    for ay, veri in aylar.items():
        metin = json.dumps({"surum": 1, **veri}, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
        yol = os.path.join(klasor, ay + ".json")
        toplam += len(metin.encode("utf-8"))
        try:
            if open(yol, encoding="utf-8").read() == metin:
                continue
        except OSError:
            pass
        with open(yol, "w", encoding="utf-8", newline="\n") as f:
            f.write(metin)
    for ad in os.listdir(klasor):  # artık ilişkisi kalmayan ayların dosyaları
        if ad.endswith(".json") and ad[:-5] not in aylar:
            os.remove(os.path.join(klasor, ad))
    return len(aylar), z, d, toplam


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--rapor" in sys.argv:
        aylar, z, d, bagsiz = uret()
        boy = sum(len(json.dumps(v, ensure_ascii=False, separators=(",", ":"))) for v in aylar.values())
        en = max((len(json.dumps(v, ensure_ascii=False, separators=(",", ":"))), a) for a, v in aylar.items())
        print("zincir:", z, "· düzeltme bağı:", d, "· bağlanamayan düzeltme:", bagsiz, "· ay dosyası:", len(aylar),
              "· toplam ≈ %d KB · en büyük ay: %s ≈ %d KB" % (boy // 1024, en[1], en[0] // 1024))
    else:
        print("ay: %d · zincir: %d · düzeltme: %d · %d KB" % (lambda r: (r[0], r[1], r[2], r[3] // 1024))(yaz()))
