#!/usr/bin/env python3
"""Yazilan ozeti yayindan once denetler (2026-11-18, arsiv denemesiyle birlikte).

Kullanim: python3 gorev/denetle.py <yyyyMMdd> [--arsiv]
Ciktinin ilk satiri: DENETIM_TAMAM <tarih> | DENETIM_HATA <tarih>
Ardindan "HATA ..." satirlari (yayini engeller; duzeltilmeli) ve "UYARI ..." satirlari (bilgi).

Denetlenenler:
- dosya var, bos degil; yalnizca talimattaki etiketler (betik, stil, resim, cerceve kesin hata);
- tek <h1> ve icinde gunun tarihi ("10 Kasım 2026") ile "Sayılı";
- "Günün özeti", "Öne çıkanlar", "Maddeler" bolumleri ("Yorum" yoksa uyari);
- fihristteki (ve mukerrer fihristlerdeki) her maddenin ozette baglantisi var
  (eskiler/YYYY/MM/<dosya>); ilan bolumu sayilmaz;
- her mukerrer sayi icin "<n>. Mükerrer" ibaresi;
- "Atamalar" bolumu varsa tablonun baslik satiri talimattaki gibi;
- baglantilar http(s); arsivde (--arsiv) yalnizca resmigazete.gov.tr ve basliktan sonra
  "Kapsam: Arşiv özeti" satiri; arsivde "bugün", "yarın" gibi goreli ifadeler uyari verir.

Fihrist calisma/<tarih>/ klasorunde (indir.py'nin ciktisi) yoksa siteden indirilir.
"""
import html
import os
import re
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import indir as ortak  # noqa: E402  (indirme ve metne cevirme)

KOK = ortak.KOK
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül",
         "Ekim", "Kasım", "Aralık"]
IZINLI = {"h1", "h2", "h3", "p", "ul", "li", "b", "i", "mark", "a", "table", "tr", "th", "td"}
YASAK = {"script", "style", "img", "iframe", "object", "embed", "form", "input", "link", "meta",
         "svg", "video", "audio", "base"}
MADDE_YOLU = re.compile(r"eskiler/\d{4}/\d{2}/(\d{8}(?:M\d+)?-\d+(?:-\d+)?\.(?:htm|html|pdf))", re.I)
# Kapsam denetiminde yalnizca fihristin kendi maddeleri aranir; "-N-M" bicimli ekler istege baglidir
FIHRIST_MADDESI = re.compile(r"eskiler/\d{4}/\d{2}/(\d{8}(?:M\d+)?-\d+\.(?:htm|html|pdf))", re.I)
ATAMA_BASLIGI = ["Kurum ve görev", "Eski", "Yeni", "Eski görevlinin kaynağı"]
KAPSAM = re.compile(r"(?is)<b>\s*Kapsam\s*:?\s*</b>\s*:?\s*Arşiv özeti")
GORELI = re.compile(r"(?i)(?<![0-9a-zçğıöşü])(bugün|yarın|dün|bu hafta|geçen hafta|bu ay)(?![a-zçğıöşü])")


def duz(parca):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", parca))).strip()


def fihristler(tarih):
    """Asil sayinin ve mukerrerlerin fihrist metinleri: [(ad, metin)] ("" asil, "M1", "M2"...)."""
    klasor = os.path.join(KOK, "calisma", tarih)
    sonuc = []
    if os.path.exists(os.path.join(klasor, "fihrist.txt")):
        for ad in sorted(os.listdir(klasor)):
            m = re.fullmatch(r"fihrist(?:-(M\d+))?\.txt", ad)
            if m:
                with open(os.path.join(klasor, ad), encoding="utf-8", errors="replace") as f:
                    sonuc.append((m.group(1) or "", f.read()))
        return sonuc
    # Sitedeki fihristte baglantilar goreli; indir.py'deki gibi tam adrese cevrilir
    taban = ortak.taban_adresi(tarih)
    sonuc.append(("", ortak.metne_cevir(ortak.coz(ortak.indir(taban + tarih + ".htm")), taban)))
    for n in range(1, ortak.MUKERRER_SINIRI + 1):
        try:
            sayfa = ortak.coz(ortak.indir("%s%sM%d.htm" % (taban, tarih, n), deneme=1))
        except (urllib.error.URLError, OSError):
            break
        sonuc.append(("M%d" % n, ortak.metne_cevir(sayfa, taban)))
    return sonuc


def denetle(tarih, arsiv):
    hatalar, uyarilar = [], []
    yol = os.path.join(KOK, "ozetler", tarih + ".html")
    if not os.path.exists(yol):
        return ["ozet dosyasi yok: ozetler/%s.html" % tarih], uyarilar
    with open(yol, encoding="utf-8", errors="replace") as f:
        ozet = f.read()
    if len(ozet.encode("utf-8")) < 500:
        hatalar.append("ozet cok kisa (%d bayt)" % len(ozet.encode("utf-8")))
    if len(ozet.encode("utf-8")) > 800 * 1024:
        uyarilar.append("ozet cok uzun (%d KB)" % (len(ozet.encode("utf-8")) // 1024))

    # Etiketler
    etiketler = {e.lower() for e in re.findall(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)", ozet)}
    if etiketler & YASAK:
        hatalar.append("izin verilmeyen etiket: " + ", ".join(sorted(etiketler & YASAK)))
    diger = etiketler - IZINLI - YASAK
    if diger:
        uyarilar.append("talimatta olmayan etiket: " + ", ".join(sorted(diger)))
    if "```" in ozet or re.search(r"\*\*[^*\n]+\*\*", ozet):
        uyarilar.append("Markdown isareti var (``` ya da **)")

    # Baslik
    h1ler = re.findall(r"(?is)<h1[^>]*>(.*?)</h1>", ozet)
    gun = "%d %s %s" % (int(tarih[6:]), AYLAR[int(tarih[4:6]) - 1], tarih[:4])
    if len(h1ler) != 1:
        hatalar.append("tek bir <h1> olmali (%d var)" % len(h1ler))
    elif gun not in duz(h1ler[0]) or "Sayılı" not in duz(h1ler[0]):
        hatalar.append("<h1> gunun tarihini (%s) ve \"Sayılı\" ibaresini icermiyor: %s" % (gun, duz(h1ler[0])[:80]))

    # Bolumler
    basliklar = [duz(b) for b in re.findall(r"(?is)<h2[^>]*>(.*?)</h2>", ozet)]
    for gerekli in ("Günün özeti", "Öne çıkanlar", "Maddeler"):
        if not any(b.lower().startswith(gerekli.lower()) for b in basliklar):
            hatalar.append("\"%s\" bolumu yok" % gerekli)
    if not any(b.lower().startswith("yorum") for b in basliklar):
        uyarilar.append("\"Yorum\" bolumu yok")

    # Fihristteki maddeler ozette bagliyla yer almali (ilanlar haric)
    try:
        sayilar = fihristler(tarih)
    except (urllib.error.URLError, OSError) as e:
        sayilar = []
        uyarilar.append("fihrist alinamadi, madde kapsami denetlenemedi (%s)" % e)
    ozetteki = {d.lower() for d in MADDE_YOLU.findall(ozet)}
    eksik = []
    for ad, metin in sayilar:
        for dosya in dict.fromkeys(FIHRIST_MADDESI.findall(metin)):
            # 08.12.2026: yayim yapilmayan gunun duyurusu baska tarihli (2011) olu bir sayfaya baglanir; gunun maddesi degildir
            if dosya[:8] == tarih and dosya.lower() not in ozetteki:
                eksik.append(dosya)
        if ad and not re.search(r"(?i)%s\.\s*Mükerrer" % ad[1:], ozet):
            hatalar.append("%s. Mükerrer sayi ozette yok (fihrist-%s)" % (ad[1:], ad))
    if eksik:
        hatalar.append("fihristteki %d madde ozette baglantisiyla yok: %s" % (len(eksik), ", ".join(eksik[:12])))
    # 05.12.2026: fihristte "ATAMA KARARLARI" var ama ozette Atamalar tablosu yok ya da bos: modele bir duzeltme
    # turu actirir (UYARI). Eskiden atama maddeleri "metni incelenemedi" diye gecilip adlar hic yazilmiyordu.
    if any("ATAMA KARAR" in metin.upper() for _, metin in sayilar):
        bolum_a = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", ozet)
        if not bolum_a or not re.search(r"(?i)<td", bolum_a.group(1)):
            uyarilar.append("fihristte ATAMA KARARLARI var ama ozette Atamalar tablosu yok ya da bos; atama "
                            "kararlarindaki gorev ve adlari verilen metinden Atamalar tablosuna yaz")

    # Atamalar tablosu
    if any(b.lower().startswith("atamalar") for b in basliklar):
        bolum = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", ozet)
        ilk_satir = re.search(r"(?is)<tr[^>]*>(.*?)</tr>", bolum.group(1)) if bolum else None
        hucreler = [duz(h) for h in re.findall(r"(?is)<th[^>]*>(.*?)</th>", ilk_satir.group(1))] if ilk_satir else []
        if hucreler != ATAMA_BASLIGI:
            hatalar.append("Atamalar tablosunun baslik satiri talimattaki gibi degil: %s" % hucreler)

    # Baglantilar
    for adres in re.findall(r'(?i)href\s*=\s*"([^"]*)"', ozet):
        a = html.unescape(adres).strip()
        if not re.match(r"(?i)https?://", a):
            hatalar.append("gecersiz baglanti: " + a[:80])
        elif arsiv and not re.match(r"(?i)https?://www\.resmigazete\.gov\.tr/", a):
            hatalar.append("arsivde yalnizca resmigazete.gov.tr baglantisi olur: " + a[:80])

    if arsiv:
        ilk_h2 = re.search(r"(?i)<h2", ozet)
        if not KAPSAM.search(ozet[: ilk_h2.start() if ilk_h2 else len(ozet)]):
            hatalar.append("basliktan sonra \"<p><b>Kapsam:</b> Arşiv özeti — …</p>\" satiri yok")
        goreli = sorted({m.group(1).lower() for m in GORELI.finditer(duz(ozet))})
        if goreli:
            uyarilar.append("goreli zaman ifadesi var (kesin tarih yazilmali): " + ", ".join(goreli))
    h2, u2 = kaynak_dogrula(ozet, tarih)
    hatalar += h2
    uyarilar += u2
    if arsiv:
        uyarilar += bosuna_incelenemedi(ozet, tarih)
    uyarilar += atama_kapsami_uyarisi(ozet, tarih)
    return hatalar, uyarilar


# 08.12.2026: Atamalar tablosu kaynakta gecen adlarin tamamini iceriyor mu (ters yonlu denetim). 20.04.2023'te 35
# atama kararindan yalnizca 4'u tabloya girmisti (Et ve Sut Kurumu Genel Muduru Mustafa KAYHAN dahil eksik).
ATAMA_FIILI = re.compile(r"atanm[ıi][sş]t[ıi]r|atanm[ıi][sş]lard[ıi]r|g[öo]revden al[ıi]nm[ıi][sş]|g[öo]revlerinden al[ıi]nm", re.I)
BUYUK = "A-ZÇĞİÖŞÜÂÎÛ"
KUCUK = "a-zçğıöşüâîû"
AD_SOYAD = re.compile(r"\b((?:[%s][%s]+\.?\s+){1,3})([%s]{3,}(?:[ -][%s]{2,})?)\b" % (BUYUK, KUCUK, BUYUK, BUYUK))
UNVAN_KELIMESI = re.compile(r"(?i)m[üu]d[üu]r|yard[ıi]mc|[üu]yeli|[üu]yesi|kurul|b[öo]lge|genel|ba[sş]kan|m[üu]fetti|e[gğ]itim|"
                            r"bakanl|hizmet|daire|[şs]ube|kurum|m[üu][şs]avir|uzman|sekreter|temsilci|el[çc]i|vali|kaymakam|"
                            r"rekt[öo]r|dekan|[ıi]l$|il[çc]e|teftis|tefti[şs]|hukuk|merkez|i[şs]leri|[ıi]daresi|ba[şs]")
LISTE_ADI = re.compile(r"(?m)^\s*\d{1,4}[\s.)|-]+((?:[%s]{2,}\s+){1,3}[%s]{2,})\s*$" % (BUYUK, BUYUK))
AD_DISI = re.compile(r"^(?:ATAMA|KARARLARI|ERDO[GĞ]AN|CUMHURBA[SŞ]KANI|T\.?C\.?|TBMM|KARAR|SAYILI|TAR[İI]HL[İI]|EK[İI]|L[İI]STE|ADI|SOYADI|"
                     r"UNVANI|KURUMU|G[ÖO]REV|YER[İI]|S[İI]C[İI]L|NO|SIRA|ANKARA|[İI]STANBUL)$")


# 08.12.2026: 2018 oncesi musterek kararlarda kalip baskadir: "... Ad SOYAD'in atanmasi, ... uygun gorulmustur. / 2 - Bu
# Karari ... Bakani yurutur." Bu kararlarda ad yalnizca hukum bolumunde aranir (alttaki bakan imzalari atama degildir).
ESKI_KARAR = re.compile(r"Karar Say[ıi]s[ıi](.*?)(?=Bu Kara[rn]|Karar Say[ıi]s[ıi]|\Z)", re.S | re.I)
ESKI_FIIL = re.compile(r"(?:atanma(?:s[ıi]|lar[ıi])|al[ıi]nma(?:s[ıi]|lar[ıi])|g[öo]revlendirilme)", re.I)


def atama_hukmu(metin):
    """Atama karari metninin adlarin gectigi kismi; metin atama karari degilse bos."""
    if ATAMA_FIILI.search(metin):
        return metin
    # 09.12.2026: taranmis PDF'lerde "ATAMA KARARLARI" basligi yok; her karar kendi hukmuyle taninir
    hukumler = [h for h in ESKI_KARAR.findall(metin)
                if ESKI_FIIL.search(h) and re.search(r"uygun\s+g[öo]r[üu]lm[üu][şs]|kararla[şs]t[ıi]r[ıi]lm[ıi][şs]", h, re.I)]
    if any(re.search(r"ekli\s+liste", h, re.I) for h in hukumler):
        return metin  # adlar imzadan sonraki listede
    return "\n".join(hukumler)


def kaynak_atama_adlari(tarih):
    """calisma/<tarih>/ icindeki atama kararlarinda gecen kisi adlari: [(goruntu, soyad_koku)]."""
    klasor = os.path.join(KOK, "calisma", tarih)
    if not os.path.isdir(klasor):
        return []
    adlar = {}
    for ad in sorted(os.listdir(klasor)):
        if not ad.endswith(".txt") or ad.startswith("fihrist"):
            continue
        try:
            with open(os.path.join(klasor, ad), encoding="utf-8", errors="replace") as f:
                metin = f.read()
        except OSError:
            continue
        if "Recep Tayyip" not in metin and "CUMHURBAŞKANI" not in metin.upper():
            continue
        metin = atama_hukmu(metin)
        if not metin:
            continue
        for m in AD_SOYAD.finditer(metin):
            ilk, soyad = " ".join(m.group(1).split()), m.group(2).strip()
            if ilk.startswith(("Recep Tayyip",)) or AD_DISI.match(soyad.split()[0]):
                continue
            # Gorunen ad: soyaddan onceki ad sozcukleri (unvan sozcukleri atilir); karsilastirma soyadla yapilir
            sozcukler = ilk.split()
            while sozcukler and UNVAN_KELIMESI.search(sozcukler[0]):
                sozcukler.pop(0)
            if not sozcukler:
                continue
            # 09.12.2026: anahtar son ad + soyad (once yalniz soyaddi: listedeki ikinci YILMAZ hic aranmiyordu)
            adlar.setdefault(_kok(sozcukler[-1] + " " + soyad), " ".join(sozcukler) + " " + soyad)
        for m in LISTE_ADI.finditer(metin):
            tam = " ".join(m.group(1).split())
            soyad = tam.split()[-1]
            if not AD_DISI.match(soyad):
                adlar.setdefault(_kok(" ".join(tam.split()[-2:])), tam)
    return list(adlar.items())


OCR_ON_EKI = re.compile(r"^[ijl]{1,2}(?=[^\W\d_]{4,}$)")  # tablo cizgisinden gelen "|" OCR'da adin basina I/J/l olur


def ad_tabloda(kok, govde):
    """kaynak_atama_adlari anahtari ("son ad soyad", _kok'lu) Atamalar bolumunun _kok'lu metninde geciyor mu.

    09.12.2026: OCR adin basina tablo cizgisinden harf ("İJABDULHAKİM POLAT") ya da soyaddan sonra 1-2 harflik
    parca ("Sabri HAFİF ME") ekleyebiliyor; tabloda dogru yazilmis ad bu yuzden hep eksik sayiliyor, gun "tamam"
    olamiyor ve deneme haklari boşa gidiyordu. Tam eslesme yoksa bu iki OCR artigi atilarak bir kez daha bakilir.
    """
    if kok in govde:
        return True
    parca = kok.split()
    if len(parca) < 2:
        return False
    if len(parca) > 2 and len(parca[-1]) <= 2:
        parca = parca[:-1]
    parca[0] = OCR_ON_EKI.sub("", parca[0])
    # kirpilmis anahtar tabloda sozcuk basindan baslayip sozcuk sonunda bitmeli ("lhan kaya" "Gülhan KAYA" sayilmaz)
    return bool(re.search(r"(?<!\w)%s(?!\w)" % re.escape(" ".join(parca)), govde))


def atama_kapsami_uyarisi(ozet, tarih):
    """Kaynaktaki atama adlarinin (soyad olarak) Atamalar bolumunde gecmeyenleri; cogu eksikse UYARI."""
    adlar = kaynak_atama_adlari(tarih)
    if len(adlar) < 2:
        return []
    bolum = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", ozet)
    govde = _kok(duz(bolum.group(1))) if bolum else ""
    eksik = [gorunen for kok, gorunen in adlar if not ad_tabloda(kok, govde)]
    if len(eksik) < 3 or len(eksik) < 0.1 * len(adlar):
        return []
    return ["Atamalar tablosu eksik olabilir: atama kararlarinda gecen %d kisiden %d'i tabloda yok. Kararlari yeniden tara "
            "ve eksikleri ekle (toplu listelerde adlari tek satirda '; ' ile yaz): %s"
            % (len(adlar), len(eksik), "; ".join(eksik[:25]))]


VERILEN_METIN_ALT = 1500  # bu kadar metni indirilmis maddeye "incelenemedi" yazilmamali


def madde_metni_uzunlugu(klasor, dosya):
    """calisma/<tarih>/ icinde maddenin indirilen metninin uzunlugu (htm -> <ad>.txt, pdf/xls/doc -> <ad>.txt)."""
    for aday in (os.path.splitext(dosya)[0] + ".txt", dosya + ".txt"):
        yol = os.path.join(klasor, aday)
        if os.path.exists(yol):
            with open(yol, encoding="utf-8", errors="replace") as f:
                return len(re.sub(r"\s+", " ", f.read()).strip())
    return 0


def bosuna_incelenemedi(ozet, tarih):
    """05.12.2026: Metni indirilip modele verilmis maddede "incelenemedi/okunamadi" yazilmissa UYARI.

    Boyle bir iz gunu bosuna duzeltme kuyruguna sokuyordu (yeni gunlerin ~%35'i). UYARI, Evren/Karinca
    dongusunde modele bir duzeltme turu actirir; ozet yine de yayinlanabilir (yayini engellemez).
    Indirme klasoru yoksa denetlenmez.
    """
    klasor = os.path.join(KOK, "calisma", tarih)
    if not os.path.isdir(klasor):
        return []
    import arsiv  # gec yukleme: arsiv -> yayinla -> denetle zincirinde dongu olmasin
    bolum = re.search(r"(?is)<h2[^>]*>\s*Maddeler.*?</h2>(.*?)(?=<h2[^>]*>\s*Yorum|\Z)", ozet)
    if not bolum:
        return []
    bulunan = []
    for parca in re.split(r'(?i)(?=<p>\s*<a\s+href=)', bolum.group(1)):
        m = re.search(r'(?i)href="[^"]*eskiler/\d{4}/\d{2}/([^"/#?]+)"', parca)
        if not m or not arsiv.okunamaz(re.sub(r"(?is)<table.*?</table>", "", parca)):
            continue
        uzunluk = madde_metni_uzunlugu(klasor, m.group(1))
        if uzunluk >= VERILEN_METIN_ALT:
            bulunan.append("%s (%d karakter)" % (m.group(1), uzunluk))
    if not bulunan:
        return []
    return ["su maddelerin metni sana verildi ama ozette 'incelenemedi/okunamadi' yaziyor; bu ifadeyi kaldir ve "
            "verilen metne dayanarak ozetle (metin kisaltildiysa yalnizca 'Özet metnin ilk bölümüne dayanır.' ekle): "
            + ", ".join(bulunan[:12])]


def _kok(s):
    """Turkce harfleri sadelestirir (ç->c...) ve kucuk harfe cevirir; kaynak karsilastirmasi icin."""
    s = s.replace("İ", "i").replace("I", "ı").lower()
    return s.translate(str.maketrans("çğıöşüâîû", "cgiosuaiu"))


def kaynak_metni(tarih):
    """calisma/<tarih>/ icindeki indirilen belgelerin (txt, htm, html) sadelestirilmis metni ve eksiksiz mi (tam)."""
    klasor = os.path.join(KOK, "calisma", tarih)
    parcalar = []
    tam = True  # her PDF'nin metin karsiligi var mi (yoksa kaynak eksik okunur)
    if os.path.isdir(klasor):
        for ad in os.listdir(klasor):
            if ad.lower().endswith(".pdf"):
                t = os.path.join(klasor, ad + ".txt")
                if not (os.path.exists(t) and os.path.getsize(t) > 200):
                    tam = False
        for ad in sorted(os.listdir(klasor)):
            if ad.lower().endswith((".txt", ".htm", ".html")):
                with open(os.path.join(klasor, ad), encoding="utf-8", errors="replace") as f:
                    icerik = f.read()
                if ad.lower().endswith(".txt"):
                    # 09.12.2026: duz metinde etiket yalniz gercek etiket boyunda silinir ve her dosya ayri temizlenir.
                    # Once butun dosyalar birlestirilip duz() ile temizleniyordu: metindeki tek basina bir '<' (OCR
                    # gurultusu, bozuk yazi tipi, "&lt;") sonraki dosyalar dahil ilk '>'a kadar her seyi siliyordu
                    # (yerelde bozuk yazi tipli 20251231M4 metinlerinin yaklasik yarisi boyle gidiyordu).
                    icerik = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^<>]{0,200}>", " ", icerik))).strip()
                else:
                    icerik = duz(icerik)
                parcalar.append(icerik)
    return _kok(" ".join(parcalar)), tam


KAYNAK_ALT = 1500  # bundan kisa kaynak metniyle adlar denetlenmez (taranmis PDF, eksik indirme)


def ad_kaynakta(ad, kaynak):
    """Tek bir kisi adinin butun sozcukleri (3+ harf) kaynakta geciyor mu; kaynak_dogrula ile ayni olcut."""
    ad = re.sub(r"[’'`´][^\s;,]*", "", ad.split("(")[0]).strip()
    kelimeler = re.findall(r"[^\W\d_]{3,}", _kok(ad))
    return bool(kelimeler) and all(k in kaynak for k in kelimeler)


def kaynak_yeterli(tarih):
    """Ozetteki adlar kaynakla denetlenebilir mi (kaynak_dogrula ile ayni kosul). Is 13: durum.json "kaynak"."""
    kaynak, tam = kaynak_metni(tarih)
    return len(kaynak) >= KAYNAK_ALT and tam


def kaynak_dogrula(ozet, tarih):
    """Modelin uydurma yapip yapmadigini kaynakla karsilastirir (model bagimsiz).

    - Atamalar tablosundaki "Yeni" gorevli adlari: her sozcuk indirilen belgelerde gecmeli (HATA).
    - "Karar Sayisi: N" ve "No: N" gibi numaralar belgelerde gecmeli (UYARI).
    Kaynakta yeterli metin yoksa (taranmis PDF) denetlenmez.
    """
    hatalar, uyarilar = [], []
    kaynak, tam = kaynak_metni(tarih)
    if len(kaynak) < KAYNAK_ALT or not tam:
        return hatalar, uyarilar  # taranmis PDF ya da eksik okuma: kaynakla karsilastirilamaz
    bolum = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", ozet)
    eksik = []
    if bolum:
        for satir in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", bolum.group(1))[1:]:
            hucre = re.findall(r"(?is)<td[^>]*>(.*?)</td>", satir)
            if len(hucre) < 3:
                continue
            ad = duz(hucre[2]).split("(")[0].strip()
            # 05.12.2026: talimat secilemeyen ada "okunamadı" yazdiriyor; bu bir ad degildir (yoksa uydurma sanilip
            # HATA veriyor, gun dongude takiliyordu). Ek ("’ın", "'nin") de ada dahil degildir.
            ad = re.sub(r"[’'`´][^\s;,]*", "", ad).strip()
            if not ad or ad.lower().startswith(("belirtilmem", "—", "-", "okunamad")):
                continue
            kelimeler = [k for k in re.findall(r"[^\W\d_]{3,}", _kok(ad))]
            if kelimeler and not all(k in kaynak for k in kelimeler):
                eksik.append(ad)
    if eksik:
        hatalar.append("atama adi indirilen belgelerde bulunamadi (uydurma olabilir): " + "; ".join(sorted(set(eksik))[:8]))
    sayilar = set(re.findall(r"(?i)(?:Karar Say[ıi]s[ıi]|Say[ıi]s[ıi]|No)\s*:\s*(\d{3,6})", duz(ozet)))
    yok = sorted(n for n in sayilar if n not in kaynak)
    if yok:
        uyarilar.append("ozetteki sayi(lar) belgelerde gecmiyor: " + ", ".join(yok[:10]))
    return hatalar, uyarilar


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    argumanlar = [a for a in sys.argv[1:] if a != "--arsiv"]
    if len(argumanlar) != 1 or not re.fullmatch(r"\d{8}", argumanlar[0]):
        sys.exit("Kullanim: denetle.py yyyyMMdd [--arsiv]")
    tarih = argumanlar[0]
    hatalar, uyarilar = denetle(tarih, "--arsiv" in sys.argv[1:])
    print(("DENETIM_HATA " if hatalar else "DENETIM_TAMAM ") + tarih)
    for h in hatalar:
        print("HATA", h)
    for u in uyarilar:
        print("UYARI", u)
    sys.exit(1 if hatalar else 0)


if __name__ == "__main__":
    main()
