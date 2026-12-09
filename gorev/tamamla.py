#!/usr/bin/env python3
"""Yayimlanmis arsiv ozetinin yalnizca eksik parcasini tamamlar (08.12.2026, patronun istegi).

Kural: var olan ozet bastan yazilmaz. Sorun neredeyse yalniz orasi yazilir, sayfanin geri kalani harfi harfine
kalir:
  1. Atamalar eksikse: yalniz eksik tablo satirlari eklenir (atama_tamamla).
  2. "Metni incelenemedi" izli maddeler: yalniz o maddelerin bloklari, kendi belgelerinden yeniden yazilir
     (madde_tamamla).
  3. Maddeler tamamlaninca ust bolumlerde (Gunun ozeti, One cikanlar, Yorum) kalan "incelenemedi" cumleleri:
     yalniz o paragraf ya da liste satiri (ust_tamamla).
Her adimdan sonra denetim yapilir; adim yeni bir HATA getirirse geri alinir. Hicbir sey duzelmezse ozet oldugu
gibi kalir ve yayin yapilmaz.

Evren, Gemini ve Karinca betikleri kullanir. cagir(sistem, istem) -> metin: modele tek istek gonderen islev;
API/kota hatalari cagirana aynen gecer (ozet dosyasini o geri alir). 09.12.2026: hatadan once denetimden gecip eklenen
parcalar istisnada kalir (kismi_metin); cagiran once onlari yayimlar.
"""
import html
import os
import re
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arsiv  # noqa: E402
import denetle as dt  # noqa: E402

KOK = dt.KOK
ATAMA_TURU = 4         # atama satirlari icin en cok cagri
MADDE_CAGRISI = 4      # izli maddeler icin en cok cagri
CAGRI_KARAKTERI = 110000
BELGE_KARAKTERI = 60000
BELGE_ALT = 300        # bundan kisa metinle madde yazilmaz (taranmis PDF, bos sayfa)
MADDE_BASI = re.compile(r'(?i)(?=<p>\s*(?:<b>\s*)?<a\s+href=)')
ATAMALAR = re.compile(r"(?is)(<h2[^>]*>\s*Atamalar.*?</h2>)(.*?)(?=<h2|\Z)")
MADDELER = re.compile(r"(?is)(<h2[^>]*>\s*Maddeler.*?</h2>)(.*?)(?=<h2|\Z)")


# --- yayin durumu ------------------------------------------------------------------------------------------

def uzaktaki(tarih):
    """origin/main'deki ozetin baytlari; yoksa None. Paralel turlar ayni gunu iki kez yayimlamasin diye."""
    subprocess.run(["git", "-C", KOK, "fetch", "-q", "origin", "main"], capture_output=True)
    r = subprocess.run(["git", "-C", KOK, "show", "origin/main:ozetler/%s.html" % tarih], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def baskasi_yazdi(tarih, eski_ozet):
    """Bu calisma surerken baska bir tur gunu yayimladi mi (yeni gun: main'de var; duzeltme: main'deki degisti)."""
    uzak = uzaktaki(tarih)
    if eski_ozet is None:
        return uzak is not None
    return uzak is not None and uzak.replace(b"\r\n", b"\n") != eski_ozet.replace(b"\r\n", b"\n")


# --- yardimcilar -------------------------------------------------------------------------------------------

def _yol(tarih):
    return os.path.join(KOK, "ozetler", tarih + ".html")


def _yaz(tarih, metin):
    with open(_yol(tarih), "w", encoding="utf-8", newline="\n") as f:
        f.write(metin)


def _hatalar(tarih, metin):
    _yaz(tarih, metin)
    return set(dt.denetle(tarih, True)[0])


# 09.12.2026: gune gore denetimden gecip kabul edilen son metin. Sonraki bir cagri hata verirse (yogunluk, kota) o ana
# kadar eklenenler kaybolmasin diye eksikleri_tamamla bunu istisnaya ekler (kismi_metin).
_SON_KABUL = {}


def _kabul(tarih, onceki, aday, ad):
    """aday metin yeni bir denetim hatasi getirmiyorsa aday, getiriyorsa onceki."""
    eski = _hatalar(tarih, onceki)
    yeni = _hatalar(tarih, aday) - eski
    if yeni:
        print("[%s] %s denetimden geçmedi, geri alındı: %s" % (tarih, ad, "; ".join(sorted(yeni))[:300]))
        _yaz(tarih, onceki)
        return onceki
    _SON_KABUL[tarih] = aday
    return aday


def izli(parca):
    """Parcada "incelenemedi" izi var mi (karsilastirma tablolari sayilmaz)."""
    return arsiv.okunamaz(parca)


def izli_maddeler(metin):
    """[(dosya, blok)]: Maddeler bolumunde okunamadi izi tasiyan madde bloklari, sirayla."""
    m = MADDELER.search(metin)
    sonuc = []
    for parca in MADDE_BASI.split(m.group(2)) if m else []:
        b = re.match(r'(?is)<p>\s*(?:<b>\s*)?<a\s+href="([^"]+)"', parca)
        if not b:
            continue
        blok = re.split(r"(?i)<h[23]", parca, maxsplit=1)[0]  # sonraki grubun basligi bloga girmez
        if izli(blok):
            dosya = urllib.parse.unquote(b.group(1)).split("/")[-1].replace(" ", "")
            sonuc.append((dosya, blok))
    return sonuc


def belge_metni(tarih, dosya):
    """Maddenin ve eklerinin indirilmis metni (calisma/<tarih>/)."""
    klasor = os.path.join(KOK, "calisma", tarih)
    taban = os.path.splitext(dosya)[0]
    if not re.fullmatch(r"\d{8}(?:M\d+)?-\d+(?:-\d+)?", taban) or not os.path.isdir(klasor):
        return ""
    ana, ek = "", []
    for ad in sorted(os.listdir(klasor)):
        if not ad.endswith(".txt"):
            continue
        govde = re.sub(r"(?:\.(?:pdf|xlsx?|docx?|html?))?\.txt$", "", ad, flags=re.I)
        if govde != taban and not govde.startswith(taban + "-"):
            continue
        with open(os.path.join(klasor, ad), encoding="utf-8", errors="replace") as f:
            icerik = f.read().strip()
        if govde == taban:
            ana += icerik + "\n"
        elif icerik:
            ek.append("[EK %s]\n%s" % (ad, icerik))
    return (ana + "\n".join(ek)).strip()


# --- 1. atamalar -------------------------------------------------------------------------------------------

def _atama_kaynagi(tarih, sinir=CAGRI_KARAKTERI):
    klasor = os.path.join(KOK, "calisma", tarih)
    parcalar = []
    for ad in sorted(os.listdir(klasor)) if os.path.isdir(klasor) else []:
        if not ad.endswith(".txt") or ad.startswith("fihrist"):
            continue
        with open(os.path.join(klasor, ad), encoding="utf-8", errors="replace") as f:
            metin = f.read()
        metin = dt.atama_hukmu(metin)
        if metin:
            parcalar.append("--- DOSYA: %s ---\n%s" % (ad, metin))
    return "\n\n".join(parcalar)[:sinir]


def _kaynakta_olmayan(ad, kaynak):
    """Teshis: adin kaynakta gecmeyen sozcukleri (dt.ad_kaynakta ile ayni olcut)."""
    ad = re.sub(r"[’'`´][^\s;,]*", "", ad.split("(")[0]).strip()
    return [k for k in re.findall(r"[^\W\d_]{3,}", dt._kok(ad)) if k not in kaynak]


def kaynaktaki_adlar(hucre, kaynak):
    """Hucredeki "; " ile ayrilmis adlardan kaynakta gecenler.

    09.12.2026: Uyusmayan tek ad butun satirlarin geri alinmasina yol aciyordu (28.01.2023: 44 ad). Uyusmayan ad
    ayiklanir, kalanlar eklenir. Adin basindaki unvan ("Prof. Dr.", "Vergi Basmufettisi") kaynakta ayni yazimla
    gecmiyorsa unvan atilir, ad ve soyad korunur.
    """
    sonuc = []
    for ad in (a.strip() for a in hucre.split(";")):
        sozcukler = ad.split()
        while len(sozcukler) > 2 and not dt.ad_kaynakta(" ".join(sozcukler), kaynak) and not sozcukler[1].startswith("("):
            sozcukler.pop(0)
        if ad and dt.ad_kaynakta(" ".join(sozcukler), kaynak):
            sonuc.append(" ".join(sozcukler))
    return sonuc


def kaynak_adina_oturt(parca, adlar):
    """Kaynakta aynen gecmeyen ad parcasinin icindeki, kaynaktan cikarilmis adlar ([(anahtar, gorunen)]) - kaynaktaki
    yazimiyla, parcadaki sirayla.

    09.12.2026: Model adi dogru okuyup yanina kaynakta o bicimde gecmeyen sozcuk ekleyince ("Tarık TANGUROĞLU atandı",
    "... - Genel Müdür Yardımcısı") ad bütünüyle atiliyordu. Parcada kaynaktaki bir adin anahtari ("son ad soyad")
    sozcuk olarak geciyorsa kaynaktaki ad yazilir. Yalniz kaynaktan cikarilmis adlar yazilabildigi icin uydurma ad
    bu yoldan giremez.
    """
    def sozcukler(s):
        return " %s " % " ".join(re.findall(r"[^\W\d_]+", s))

    metin = sozcukler(dt._kok(parca))
    bulunan = []
    for anahtar, gorunen in adlar:
        a = sozcukler(anahtar)
        if len(a.split()) < 2 or a not in metin:
            continue
        # Kaynaktaki adin, parcada da aynen gecen en uzun sonu yazilir: "Büyükelçiliğine Gürsel DÖNMEZ" (kaynaktan
        # yanlis cikarilmis on sozcuk) parcada "Gürsel DÖNMEZ atandı" ise "Gürsel DÖNMEZ"; "Prof. Dr." korunur.
        kelimeler = gorunen.split()
        for t in range(len(kelimeler), 0, -1):
            aday = sozcukler(dt._kok(" ".join(kelimeler[-t:])))
            if a in aday and aday in metin:
                bulunan.append((metin.find(aday), " ".join(kelimeler[-t:])))
                break
    sonuc = []
    for _, ad in sorted(bulunan):
        if ad not in sonuc:
            sonuc.append(ad)
    return sonuc


def atama_tamamla(tarih, metin, cagir):
    """Kaynaktaki atama adlarindan tabloda olmayanlari satir olarak ekler; baska hicbir yere dokunmaz."""
    for tur in range(1, ATAMA_TURU + 1):
        adlar = dt.kaynak_atama_adlari(tarih)
        bolum = ATAMALAR.search(metin)
        adsiz = arsiv.adsiz_satirlar(bolum.group(2)) if bolum else []
        tablo_var = bool(bolum and len(re.findall(r"(?i)<tr[^>]*>(?=\s*<td)", bolum.group(2))) > len(adsiz))
        govde = dt._kok(dt.duz(bolum.group(2))) if bolum else ""
        eksik = [gorunen for kok, gorunen in adlar if not dt.ad_tabloda(kok, govde)]
        if tablo_var and (len(eksik) < 3 or len(eksik) < 0.1 * max(1, len(adlar))):
            return metin
        kaynak = _atama_kaynagi(tarih)
        if not kaynak or not adlar:
            return metin
        mevcut = [r for r in re.findall(r"(?is)<tr[^>]*>.*?</tr>", bolum.group(2)) if r not in adsiz] if bolum else []
        print("[%s] atama tamamlama %d. tur: kaynakta %d ad, tabloda yok %d" % (tarih, tur, len(adlar), len(eksik)))
        istem = (
            "Aşağıda bir Resmî Gazete sayısının atama kararlarının metni ve özetteki Atamalar tablosunda şu an bulunan "
            "satırlar var. Kararlarda olup tabloda henüz bulunmayan bütün atama, görevden alma ve görev yeri "
            "değişikliklerini tablo satırı olarak yaz.\n"
            "KURALLAR: Yalnızca <tr><td>Kurum · görev</td><td>Eski</td><td>Yeni</td><td>Eski görevlinin kaynağı</td></tr> "
            "satırları yaz; başka hiçbir metin, başlık, açıklama ya da kod bloğu yazma. Adları kararlardaki yazımıyla harfi "
            "harfine aktar; okuyamadığın adı yazma. Aynı unvana toplu atamada (müfettiş, başmüfettiş, uzman listeleri gibi) "
            "karar başına tek satır yaz ve Yeni hücresine adları '; ' ile ayırarak listedeki sırayla hepsini yaz; Eski hücresi "
            "'Belirtilmemiş', kaynak hücresi '—' olsun. Görev yeri kişiye göre değişen atamalarda (kaymakam, il müdürü gibi) "
            "her görev ayrı satırdır; aynı kararda önceki görevli yazıyorsa Eski hücresine onu ve kaynak hücresine 'Bu karar' "
            "yaz, yazmıyorsa 'Belirtilmemiş' ve '—'. Tabloda zaten olan satırları tekrar yazma. Satırlardan önce, bu sayıdaki "
            "bütün atama kararlarının sayısını ve kapsadığı kurumları söyleyen tek cümlelik bir <p>...</p> paragrafı yaz.\n"
            "Tabloda bulunmayan adlardan örnekler: " + "; ".join(eksik[:40]) + "\n\n"
            "TABLODAKİ MEVCUT SATIRLAR:\n" + "\n".join(mevcut[-60:]) + "\n\nATAMA KARARLARININ METNİ:\n" + kaynak
        )
        cikti = cagir("Resmî Gazete atama kararlarından HTML tablo satırı çıkaran dikkatli bir yardımcısın.", istem)
        satirlar = [r for r in re.findall(r"(?is)<tr[^>]*>.*?</tr>", cikti)
                    if len(re.findall(r"(?is)<td[^>]*>", r)) == 4 and "<th" not in r.lower()]
        # Kaynakta gecmeyen ad (OCR'dan "duzeltilmis" ya da uydurma) satirdan cikarilir; tabloda zaten olan atlanir
        kaynak_kok = dt.kaynak_metni(tarih)[0]
        var_olan = {dt._kok(dt.duz(r)) for r in mevcut}
        temiz, atilan, atilan_ornek, oturan = [], 0, [], 0
        for r in satirlar:
            hucre = [dt.duz(h) for h in re.findall(r"(?is)<td[^>]*>(.*?)</td>", r)]
            yeni, eski = hucre[2], hucre[1]
            if not arsiv.BOS_HUCRE.match(yeni):
                kalan = []
                for parca in (a.strip() for a in yeni.split(";")):
                    if not parca:
                        continue
                    bulunan = kaynaktaki_adlar(parca, kaynak_kok)
                    if not bulunan:
                        bulunan = kaynak_adina_oturt(parca, adlar)
                        oturan += len(bulunan)
                    if not bulunan:
                        atilan += 1
                        atilan_ornek.append("%s (%s)" % (parca, ", ".join(_kaynakta_olmayan(parca, kaynak_kok)) or "?"))
                    kalan += [b for b in bulunan if b not in kalan]
                if not kalan:
                    continue
                yeni = "; ".join(kalan)
            elif arsiv.BOS_HUCRE.match(eski):
                continue  # kimsenin adi yok
            if not arsiv.BOS_HUCRE.match(eski) and not dt.ad_kaynakta(eski, kaynak_kok):
                eski, hucre[3] = "Belirtilmemiş", "—"
                if arsiv.BOS_HUCRE.match(yeni):
                    continue
            r = "<tr>" + "".join("<td>%s</td>" % html.escape(h, quote=False) for h in (hucre[0], eski, yeni, hucre[3])) + "</tr>"
            if dt._kok(dt.duz(r)) in var_olan:
                continue
            temiz.append(r)
            var_olan.add(dt._kok(dt.duz(r)))
        if oturan:
            print("[%s] kaynakta aynen geçmeyen %d ad kaynaktaki yazımıyla alındı" % (tarih, oturan))
        if atilan:
            print("[%s] kaynakla uyuşmayan %d ad ayıklandı" % (tarih, atilan))
            # 09.12.2026: hangi adin hangi sozcugu kaynakta bulunamadi (atilmanin nedeni kayitta gorunsun)
            print("[%s] ayıklanan adlardan örnek (kaynakta olmayan sözcük): %s" % (tarih, "; ".join(atilan_ornek[:8])))
        if not temiz:
            print("[%s] atama tamamlama: yeni satır gelmedi" % tarih)
            return metin
        giris = re.search(r"(?is)<p>(.*?)</p>", cikti.split("<tr", 1)[0])
        giris = giris.group(1).strip() if giris and not izli(giris.group(1)) and len(giris.group(1)) < 600 else ""
        if bolum and "</table>" in bolum.group(2):
            eski_govde = bolum.group(2)
            for r in adsiz if not tablo_var else []:  # yalniz karar numarasi yazan adsiz satirlarin yerini adlar alir
                eski_govde = eski_govde.replace(r, "", 1)
            yeni_govde = re.sub(r"\n{2,}(?=<tr|</table)", "\n", eski_govde).replace(
                "</table>", "\n".join(temiz) + "\n</table>", 1)
            # Giris cumlesi ("Bu sayida 4 atama karari var") artik eksik kalir; modelin yeni cumlesiyle degistirilir
            ilk_p = re.search(r"(?is)<p>.*?</p>", yeni_govde.split("<table", 1)[0])
            if giris and ilk_p:
                yeni_govde = yeni_govde.replace(ilk_p.group(0), "<p>" + giris + "</p>", 1)
        else:
            baslik = "<tr>" + "".join("<th>%s</th>" % b for b in dt.ATAMA_BASLIGI) + "</tr>"
            yeni_govde = ("\n<p>" + (giris or "Bu sayıdaki atama kararlarının görev ve adları aşağıdaki tablodadır.")
                          + "</p>\n<table>\n" + baslik + "\n" + "\n".join(temiz) + "\n</table>\n\n")
        if bolum:
            aday = metin[:bolum.start(2)] + yeni_govde + metin[bolum.end(2):]
        else:
            m = MADDELER.search(metin)
            if not m:
                return metin
            aday = metin[:m.start()] + "<h2>Atamalar</h2>" + yeni_govde + metin[m.start():]
        sonuc = _kabul(tarih, metin, aday, "atama satırları")
        if sonuc == metin:
            return metin
        print("[%s] atama tamamlama: %d satır eklendi" % (tarih, len(temiz)))
        metin = sonuc
    return metin


# --- 2. maddeler -------------------------------------------------------------------------------------------

def _blok_gecerli(dosya, blok, kaynak):
    """Modelin yazdigi madde blogu kullanilabilir mi; degilse neden (metin), uygunsa ""."""
    bas = re.match(r'(?is)\s*<p>\s*<a\s+href="([^"]+)"[^>]*>(.*?)</a>\s*</p>', blok)
    if not bas or urllib.parse.unquote(bas.group(1)).split("/")[-1].replace(" ", "") != dosya:
        return "bağlantı paragrafı yok ya da başka maddeye ait"
    if len(re.findall(r'(?i)<p>\s*(?:<b>\s*)?<a\s+href=', blok)) != 1:
        return "birden çok madde"
    etiketler = {e.lower() for e in re.findall(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)", blok)}
    if etiketler - {"p", "ul", "li", "b", "i", "mark", "a", "table", "tr", "th", "td"}:
        return "izin verilmeyen etiket"
    for e in ("p", "ul", "li", "table", "tr", "td"):
        if len(re.findall(r"(?i)<%s[\s>]" % e, blok)) != len(re.findall(r"(?i)</%s>" % e, blok)):
            return "kapanmamış etiket (%s)" % e
    if izli(blok):
        return "yine incelenemedi yazıyor"
    if len(dt.duz(blok[bas.end():])) < 60:
        return "açıklama çok kısa"
    duz_kaynak = re.sub(r"\s+", "", kaynak)
    sayilar = {s for s in re.findall(r"\d[\d./,]*\d", dt.duz(blok[bas.end():])) if len(re.sub(r"\D", "", s)) >= 3}
    # Tarihler GG.AA.YYYY'ye cevrilebilir; yil kaynakta geciyorsa kabul
    yok = [s for s in sayilar if s not in duz_kaynak and re.split(r"[./]", s)[-1] not in duz_kaynak]
    if len(yok) >= 2 and len(yok) > 0.3 * len(sayilar):
        return "kaynakta olmayan sayılar: " + ", ".join(sorted(yok)[:5])
    return ""


def madde_tamamla(tarih, metin, cagir):
    """Izli maddelerin bloklarini kendi belgelerinden yeniden yazar; oteki maddeler aynen kalir."""
    isler, metinsiz = [], []
    for dosya, blok in izli_maddeler(metin):
        belge = belge_metni(tarih, dosya)
        if len(belge) < BELGE_ALT:
            metinsiz.append(dosya)
            continue
        isler.append((dosya, blok, belge))
    if metinsiz:
        print("[%s] okunabilir metni olmayan %d maddeye dokunulmadı: %s" % (tarih, len(metinsiz), ", ".join(metinsiz[:8])))
    if not isler:
        return metin
    saglam = [p for p in MADDE_BASI.split(MADDELER.search(metin).group(2))
              if re.match(r"(?i)<p>\s*<a\s", p) and not izli(p) and "<b>Kurum:" in p]
    ornek = "\n".join(re.split(r"(?i)<h[23]", p, maxsplit=1)[0].strip()[:1500] for p in saglam[:2])
    for _ in range(MADDE_CAGRISI):
        if not isler:
            break
        grup, toplam = [], 0
        while isler and len(grup) < 8 and (not grup or toplam + min(len(isler[0][2]), BELGE_KARAKTERI) <= CAGRI_KARAKTERI):
            grup.append(isler.pop(0))
            toplam += min(len(grup[-1][2]), BELGE_KARAKTERI)
        print("[%s] yalnız şu maddeler yazılıyor: %s" % (tarih, ", ".join(d for d, _, _ in grup)))
        istem = (
            "Yayımlanmış bir Resmî Gazete özetinde aşağıdaki maddelerin metni daha önce okunamadığı için eksik kalmış. Her "
            "madde için sana belgenin metni ve özetteki mevcut hâli veriliyor. Yalnız bu maddelerin bloklarını yeniden yaz.\n"
            "BİÇİM: Her bloktan önce tek satırda '=== dosya adı ===' yaz, altına HTML bloğunu koy:\n"
            "<p><a href=\"mevcut bağlantı aynen\">Maddenin resmî başlığı</a></p>\n"
            "<p><b>Kurum:</b> Kurum adı · <b>Yürürlük:</b> Yayımı tarihinde ya da GG.AA.YYYY</p>\n"
            "<p>Ne getirdiğini ve kimi etkilediğini sade Türkçeyle anlatan 1-3 cümle.</p>\n"
            "KURALLAR: Yalnızca verilen metne dayan; tahmin etme, hafızandan ekleme. Rakam, tarih ve adları metindeki gibi yaz. "
            "Metinde yürürlük maddesi yoksa Yürürlük kısmını yazma. Var olan bir düzenlemeyi değiştiriyorsa ve eski ile yeni hâl "
            "metinde birlikte veriliyorsa sonuna <table> ile Hüküm, Eski, Yeni sütunlu tablo ekleyebilirsin. Atama kararında "
            "adları sayma, kapsamı bir cümleyle söyle. 'incelenemedi', 'okunamadı' yazma; metin yarıda kesildiyse yalnızca "
            "'Özet metnin ilk bölümüne dayanır.' cümlesini ekle. Mevcut blokta doğru olan bilgileri koru. Göreli zaman (bugün, "
            "yarın) kullanma. Kod bloğu ya da açıklama yazma.\n"
            + ("\nAYNI ÖZETTEN BİÇİM ÖRNEĞİ:\n" + ornek + "\n" if ornek else "")
        )
        for dosya, blok, belge in grup:
            kesik = belge[:BELGE_KARAKTERI] + ("\n[metin burada kesildi]" if len(belge) > BELGE_KARAKTERI else "")
            istem += "\n\n##### MADDE %s\nMEVCUT BLOK:\n%s\nBELGENİN METNİ:\n%s" % (dosya, blok.strip(), kesik)
        cikti = cagir("Resmî Gazete maddelerini yalnızca verilen metne dayanarak özetleyen dikkatli bir yardımcısın.", istem)
        yeniler = {}
        parcalar = re.split(r"(?m)^\s*===\s*(\S+)\s*===\s*$", cikti)
        for ad, govde in zip(parcalar[1::2], parcalar[2::2]):
            yeniler[ad.strip()] = govde.strip()
        for dosya, blok, belge in grup:
            yeni = yeniler.get(dosya, "")
            neden = _blok_gecerli(dosya, yeni, belge) if yeni else "yanıtta yok"
            if neden:
                print("[%s] %s yazılmadı: %s" % (tarih, dosya, neden))
                continue
            metin = _kabul(tarih, metin, metin.replace(blok, yeni + "\n\n", 1), dosya)
    return metin


# --- 3. ust bolumler ---------------------------------------------------------------------------------------

def ust_tamamla(tarih, metin, cagir):
    """Maddeler tamamlandiktan sonra ust bolumlerde kalan "incelenemedi" paragraflari/satirlari."""
    if izli_maddeler(metin):
        return metin  # hala okunamayan madde var: cumle dogru, kalsin
    disi = []
    for b in re.finditer(r"(?is)<h2[^>]*>(.*?)</h2>(.*?)(?=<h2|\Z)", metin):
        if re.match(r"(?i)\s*(Maddeler|Atamalar)", b.group(1)):
            continue
        disi += [p for p in re.findall(r"(?is)<p>.*?</p>|<li>.*?</li>", b.group(2)) if izli(p)]
    disi = [p for p in dict.fromkeys(disi) if metin.count(p) == 1][:8]
    m = MADDELER.search(metin)
    if not disi or not m:
        return metin
    istem = (
        "Bir Resmî Gazete özetinin üst bölümlerindeki aşağıdaki parçalar bazı maddelerin metninin incelenemediğini söylüyor; "
        "maddeler sonradan tamamlandı. Her parçayı, yalnızca aşağıdaki Maddeler bölümüne dayanarak, incelenemedi/okunamadı "
        "ifadesi kalmayacak biçimde yeniden yaz; parçanın doğru olan kısımlarını ve etiketini (<p> ya da <li>) koru. Her "
        "parçadan önce tek satırda '=== numara ===' yaz. Başka açıklama yazma.\n\n"
        + "\n\n".join("=== %d ===\n%s" % (i, p) for i, p in enumerate(disi, 1))
        + "\n\nMADDELER BÖLÜMÜ:\n" + m.group(2)[:60000]
    )
    cikti = cagir("Resmî Gazete özetindeki cümleleri verilen bilgiye göre güncelleyen dikkatli bir yardımcısın.", istem)
    parcalar = re.split(r"(?m)^\s*===\s*(\d+)\s*===\s*$", cikti)
    for no, govde in zip(parcalar[1::2], parcalar[2::2]):
        i, govde = int(no), govde.strip()
        if not 1 <= i <= len(disi):
            continue
        etiket = disi[i - 1][1:3].strip(">").lower()
        if not re.fullmatch(r"(?is)<%s>.*</%s>" % (etiket, etiket), govde) or izli(govde) or len(dt.duz(govde)) < 20 \
                or len(re.findall(r"(?i)<%s>" % etiket, govde)) != 1 or re.search(r"(?i)<h\d|<table|```", govde):
            print("[%s] üst bölüm parçası %d kullanılmadı" % (tarih, i))
            continue
        metin = _kabul(tarih, metin, metin.replace(disi[i - 1], govde, 1), "üst bölüm parçası")
    return metin


# --- hepsi -------------------------------------------------------------------------------------------------

def eksikleri_tamamla(tarih, metin, cagir):
    """Ozetin yalniz eksik parcalarini tamamlar; yeni metni dondurur (degisiklik yoksa ayni metin).

    Dosya donuste bu metni icerir. Cagirma hatasinda (kota, ag) istisna gecer; dosyayi cagiran geri alir.
    09.12.2026: hata, onceki cagrilarla eklenip denetimden gecmis parcalardan sonra gelirse (ornegin 2. turda yogunluk)
    o ana kadar kabul edilen metin dosyaya yazilir ve istisnaya eklenir; cagiran kismi_metin(exc) ile alip yayimlar.
    Eskiden bu parcalar gunle birlikte geri aliniyordu (14.08.2025'e iki calismada eklenen 52 ve 25 satir kayboldu).
    """
    metin = girdi = metin.replace("\r\n", "\n")
    _SON_KABUL[tarih] = girdi
    try:
        # 09.12.2026: atama_eksik'e bakilmaz; uzun suren tur kapsam dosyalarini basta okuyup bellekte tuttugu icin sonradan
        # eklenen gunler "eksik degil" sanilip atlaniyordu. atama_tamamla zaten kaynaktaki adlara bakar, eksik yoksa cagri yapmaz.
        metin = atama_tamamla(tarih, metin, cagir)
        metin = madde_tamamla(tarih, metin, cagir)
        metin = ust_tamamla(tarih, metin, cagir)
    except Exception as exc:
        son = _SON_KABUL.pop(tarih, girdi)
        if son != girdi:
            exc.kismi = son
            _yaz(tarih, son)
        raise
    _SON_KABUL.pop(tarih, None)
    _yaz(tarih, metin)
    return metin


def kismi_metin(exc):
    """eksikleri_tamamla yarida kaldiysa o ana kadar denetimden gecip eklenen metin; hic ilerleme yoksa None."""
    return getattr(exc, "kismi", None)
