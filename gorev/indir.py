#!/usr/bin/env python3
"""Gunluk Resmi Gazete sayisini indirir ve ozetlenmeye hazir hale getirir.

Kullanim: python3 gorev/indir.py [yyyyMMdd]   (tarih verilmezse Turkiye saatine gore bugun)
          python3 gorev/indir.py --sonra yyyyMMdd   (telafiye o gunden sonraki gunlerden devam et)
          python3 gorev/indir.py yyyyMMdd --arsiv   (arsiv: gecmis bir gun; siteyi yormamak icin
                                                     her indirmeden sonra ARSIV_BEKLEME saniye beklenir)
Ciktinin ilk satiri: ZATEN_VAR | YAYINLANMADI | AG_HATASI | HAZIR <klasor>

HAZIR'dan sonraki satirlar:
  TARIH <yyyyMMdd>
  FIHRIST_ADRESI <adres>
  MUKERRER M1 fihrist-M1.txt <adres>      ayni gun cikan mukerrer sayi (varsa)
  DOSYA <ad> <boyut> KB                   klasordeki her dosya
  EK <ek dosyasi> <- <madde dosyasi> <adres>   bir maddenin sayfasindan bulunan ek
  INDIRILEMEDI <dosyalar>                 indirilemeyenler (varsa)
  GUNCELLE ozetler/<tarih>.html M<n>      ozet zaten var ama sonradan mukerrer sayi cikti:
                                          yeni ozet yazilmaz, mevcut ozet guncellenir
  KACIRILAN <tarih>                       son 3 gunden birinin ozeti hic yazilmamis; once o gun
                                          (eksik olan en eski gun) ozetlenir
  YENIDEN_CALISTIR python3 gorev/indir.py --sonra <tarih>   o gun yayinlandiktan sonra calistirilir;
                                          siradaki eksik gune ya da bugune gecer

Her PDF'in metni, cikarilabiliyorsa, yanina <ad>.pdf.txt olarak yazilir (buyuk PDF'ler icin).
Metni cikmayan (taranmis) ve 10 MB'tan buyuk PDF'lerin ilk 8 sayfasi <ad>-ilk8.pdf olarak
ayrica kaydedilir (pypdf, qpdf ya da mutool varsa). Arsivde (--arsiv) ayrica: metni olan PDF'te asil
icerigi resim olan sayfalar (atama kararlari) ve HTML sayfalarina gomulu gunun resimleri OCR ile okunur.
"""
import datetime
import html
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Mozilla/5.0 (X11; Linux x86_64) ResmiGazeteOzet/1.0"
# 05.12.2026: xls/xlsx/doc/docx maddeleri de indirilir (tablolar, ek listeler); eskiden hic inmiyor, ozette
# "Tam metin bu ozette incelenemedi" kaliyor ve gun duzeltme kuyruguna giriyordu.
MADDE = re.compile(r'href\s*=\s*"(\d{8}(?:M\d+)?-\d+(?:-\d+)?\.(?:htm|html|pdf|xlsx?|docx?))"', re.I)
OFIS = (".xls", ".xlsx", ".doc", ".docx")


BEKLEME = 0.0  # --arsiv ile ARSIV_BEKLEME olur: binlerce gecmis sayi siteyi yormasin
ARSIV_BEKLEME = 1.0


def indir(url, deneme=3):
    """Dosyayi indirir. Gecici ag hatalarinda birkac kez yeniden dener; 404 hemen bildirilir."""
    son_hata = None
    for i in range(deneme):
        try:
            istek = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(istek, timeout=45) as yanit:
                veri = yanit.read()
            if BEKLEME:
                time.sleep(BEKLEME)
            return veri
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            son_hata = e
        except (urllib.error.URLError, OSError) as e:
            son_hata = e
        if i < deneme - 1:
            time.sleep(3 * (i + 1))
    raise son_hata


def coz(bayt):
    # Sayfalar genellikle windows-1254 kodlamalidir; meta etiketi utf-8 diyorsa ona uy
    if re.search(rb'charset\s*=\s*"?utf-8', bayt[:2048], re.I):
        return bayt.decode("utf-8", "replace")
    return bayt.decode("cp1254", "replace")


def arsiv_kipi():
    """--arsiv ile mi calisiyor (gecmis gun). 02.12.2026'daki OCR eklemeleri yalniz arsivde calisir: gunluk
    rutin PDF'leri kendisi okuyor ve onun suresi uzamasin."""
    return BEKLEME == ARSIV_BEKLEME


# 02.12.2026 (arsiv): 2000'lerin basinda bazi kararlar sayfaya resim (GIF/JPEG) olarak konmus (ornek
# 15.04.2003, Kamu Ihale Kurulu karari). Metne cevirmede resimler tamamen kayboluyordu. Gunun kendi resimleri
# (adi "20030415-1.gif" gibi) indirilip OCR ile okunur ve <img> etiketinin yerine yazilir.
HTM_GORSEL = re.compile(r"""(?is)<img\b[^>]*?\bsrc\s*=\s*["']?([^"'\s>]+)[^>]*>""")
GUNUN_GORSELI = re.compile(r"\d{8}(?:M\d+)?-\d+(?:-\d+)*\.(?:gif|jpe?g|png)", re.I)
GORSEL_EN_AZ_BAYT = 8 * 1024  # simge, cizgi ve kucuk amblemler sayilmaz


def gorsel_boyutu(bayt):
    """GIF, PNG ya da JPEG basligindan (en, boy); okunamazsa (0, 0)."""
    if bayt[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(bayt[6:8], "little"), int.from_bytes(bayt[8:10], "little")
    if bayt[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(bayt[16:20], "big"), int.from_bytes(bayt[20:24], "big")
    if bayt[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(bayt):
            if bayt[i] != 0xFF:
                i += 1
                continue
            if bayt[i + 1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return int.from_bytes(bayt[i + 7:i + 9], "big"), int.from_bytes(bayt[i + 5:i + 7], "big")
            i += 2 + int.from_bytes(bayt[i + 2:i + 4], "big")
    return 0, 0


def gorsel_ocr(bayt, uzanti):
    """Resim dosyasini tesseract (Turkce) ile okur; arac yoksa, hak bittiyse ya da basarisizsa bos doner."""
    tes = shutil.which("tesseract")
    if not tes or OCR_KALAN[0] <= 0:
        return ""
    import tempfile
    OCR_KALAN[0] -= 1
    with tempfile.TemporaryDirectory() as gecici:
        yol = os.path.join(gecici, "g" + uzanti)
        with open(yol, "wb") as f:
            f.write(bayt)
        try:
            r = subprocess.run([tes, yol, "stdout", "-l", "tur"], check=True, timeout=120, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            return ""
    return r.stdout.decode("utf-8", "replace").strip()


def gorselleri_oku(sayfa, taban, indirici=None, ocr=None):
    """Sayfadaki gunun resimlerini OCR ile okuyup <img> yerine yazar (yalniz arsivde ve tesseract varsa).

    Kucuk resim, baska siteden gelen resim ya da okunamayan resim oldugu gibi kalir (metne cevirmede duser).
    [indirici] ve [ocr] deneme icindir.
    """
    if not ocr and not (arsiv_kipi() and shutil.which("tesseract")):
        return sayfa
    indirici = indirici or indir
    ocr = ocr or gorsel_ocr

    def oku(m):
        src = html.unescape(m.group(1))
        ad = src.rsplit("/", 1)[-1]
        if not GUNUN_GORSELI.fullmatch(ad) or (re.match(r"https?:", src) and "resmigazete.gov.tr" not in src):
            return m.group(0)
        try:
            bayt = indirici(src if re.match(r"https?:", src) else taban + src, deneme=2)
        except (urllib.error.URLError, OSError):
            return m.group(0)
        en, boy = gorsel_boyutu(bayt)
        if len(bayt) < GORSEL_EN_AZ_BAYT or en < 300 or boy < 150:
            return m.group(0)
        metin = ocr(bayt, os.path.splitext(ad)[1].lower())
        if len(metin) < 20:
            return m.group(0)
        return ("<p>[OCR ile okundu: görsel %s; ad ve sayılarda okuma hatası olabilir]</p><p>%s</p>"
                % (ad, html.escape(metin).replace("\n", "<br>")))

    return HTM_GORSEL.sub(oku, sayfa)


def metne_cevir(sayfa, taban):
    t = re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", "", sayfa)
    # 05.12.2026: Word'den kaydedilmis sayfalarin <xml> belge ozellikleri ve kosullu yorumlari ("Normal AHMET 4 566
    # 2014-12-25T18:54:00Z ... Clean Clean false") metne karisip girdi butcesini yiyordu.
    t = re.sub(r"(?is)<xml\b[^>]*>.*?</xml>", "", t)
    t = re.sub(r"(?s)<!--.*?-->", "", t)
    t = re.sub(r"[\r\n]+", " ", t)

    def baglanti(m):
        h = m.group(1)
        if not re.match(r"https?:", h):
            h = taban + h
        return " [BAGLANTI: %s] " % h

    t = re.sub(r'(?is)<a\s[^>]*?href\s*=\s*"([^"]+)"[^>]*>', baglanti, t)
    t = re.sub(r"(?i)</p>|<br\s*/?>|</tr>|</h\d>|</div>", "\n", t)
    t = re.sub(r"(?s)<[^>]+>", "", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t ]+", " ", t)
    t = re.sub(r" ?\n[ \n]*", "\n", t)
    return t.strip()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    argumanlar = sys.argv[1:]
    if "--arsiv" in argumanlar:
        # Arsiv (gecmis gun): tarih zorunlu, telafi yapilmaz, indirmeler yavaslatilir
        global BEKLEME
        argumanlar = [a for a in argumanlar if a != "--arsiv"]
        if len(argumanlar) != 1:
            sys.exit("--arsiv ile tek bir tarih (yyyyMMdd) verilmeli")
        BEKLEME = ARSIV_BEKLEME
    sonra = None
    if len(argumanlar) == 2 and argumanlar[0] == "--sonra":
        sonra = argumanlar[1]
        argumanlar = []
        if not re.fullmatch(r"\d{8}", sonra):
            sys.exit("--sonra tarihi yyyyMMdd biciminde olmali")
    if argumanlar:
        tarih = argumanlar[0]
    else:
        turkiye = datetime.timezone(datetime.timedelta(hours=3))
        tarih = datetime.datetime.now(turkiye).strftime("%Y%m%d")
    if not re.fullmatch(r"\d{8}", tarih):
        sys.exit("Tarih yyyyMMdd biciminde olmali")

    # Tarih verilmeden calistirildiysa (gunluk rutin) once son 3 gune, en eskisinden baslayarak bakilir:
    # - bir gunun ozeti hic yazilmamissa (sayi rutinden sonra yayimlandi, rutin calismadi ya da
    #   kullanim siniri yuzunden basarisiz oldu...) ve sayi sitede yayindaysa once o gun ozetlenir;
    # - ozeti olan bir gunde ozet yayinlandiktan sonra mukerrer sayi ciktiysa once o gun guncellenir.
    # Ikisinde de ciktinin sonundaki YENIDEN_CALISTIR satiri, o gun yayinlandiktan sonra calistirilacak
    # komutu verir (--sonra <o gun>): sira bir sonraki eksik gune, eksik kalmadiysa bugune gecer.
    bugun = None
    kacirilan = False
    if not argumanlar:
        bulunan = telafi(tarih, sonra)
        if bulunan:
            bugun = tarih
            tarih, kacirilan = bulunan

    guncelle = 0
    if os.path.exists(os.path.join(KOK, "ozetler", tarih + ".html")) and not duzeltme_secildi(tarih):
        guncelle = yeni_mukerrer(tarih)
        if not guncelle:
            print("ZATEN_VAR", tarih)
            return

    taban = taban_adresi(tarih)
    try:
        fihrist = coz(indir(taban + tarih + ".htm"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print("YAYINLANMADI", tarih)
            return
        print("AG_HATASI", "HTTP", e.code)
        sys.exit(2)
    except (urllib.error.URLError, OSError) as e:
        print("AG_HATASI", e)
        sys.exit(2)

    cikti = os.path.join(KOK, "calisma", tarih)
    shutil.rmtree(cikti, ignore_errors=True)
    os.makedirs(cikti)

    hatalar, ekler = [], []
    sayi_indir(fihrist, taban, cikti, "fihrist.txt", hatalar, ekler)

    # Ayni gun cikan mukerrer sayilar: 20261231M1.htm, M2.htm ... (ilk 404'te dur)
    mukerrerler = []
    for n in range(1, MUKERRER_SINIRI + 1):
        sayi = "%sM%d" % (tarih, n)
        try:
            ek_fihrist = coz(indir(taban + sayi + ".htm"))
        except (urllib.error.URLError, OSError):
            break
        sayi_indir(ek_fihrist, taban, cikti, "fihrist-M%d.txt" % n, hatalar, ekler)
        mukerrerler.append((n, taban + sayi + ".htm"))

    print("HAZIR", cikti)
    print("TARIH", tarih)
    print("FIHRIST_ADRESI", taban + tarih + ".htm")
    if kacirilan:
        print("KACIRILAN", tarih)
    for n, adres in mukerrerler:
        print("MUKERRER", "M%d" % n, "fihrist-M%d.txt" % n, adres)
    for ad in sorted(os.listdir(cikti)):
        print("DOSYA", ad, round(os.path.getsize(os.path.join(cikti, ad)) / 1024), "KB")
    for madde, ek in ekler:
        print("EK", ek, "<-", madde, taban + ek)
    if hatalar:
        print("INDIRILEMEDI", ", ".join(hatalar))
    if guncelle:
        print("GUNCELLE", "ozetler/%s.html" % tarih, "M%d" % guncelle)
    if bugun:
        print("YENIDEN_CALISTIR", "python3 gorev/indir.py --sonra", tarih)


MUKERRER_SINIRI = 9
TELAFI_GUN = 3  # tarih verilmeden calistirildiginda kac gun geriye bakilir


def ilk_ozet():
    """Depodaki en eski ozetin tarihi (yyyyMMdd); hic ozet yoksa None."""
    klasor = os.path.join(KOK, "ozetler")
    if not os.path.isdir(klasor):
        return None
    tarihler = [ad[:8] for ad in os.listdir(klasor) if re.fullmatch(r"\d{8}\.html", ad)]
    return min(tarihler) if tarihler else None


def telafi(tarih, sonra=None):
    """Son TELAFI_GUN gune, en eskisinden baslayarak bakar; ilk islenecek gunu dondurur.

    Donus: (gun, True) ozeti hic yazilmamis ve sayisi sitede yayinda olan gun (KACIRILAN);
    (gun, False) ozeti var ama sonradan mukerrer sayi cikmis gun (GUNCELLE); yoksa None.
    [sonra] verilirse yalnizca ondan sonraki gunlere bakilir; boylece ayni oturumda telafi
    edilen gun yeniden secilmez ve dongu olusmaz. Depodaki ilk ozetten onceki gunler telafi
    edilmez (proje oncesi gunler kendiliginden ozetlenmesin).
    """
    ilk = ilk_ozet()
    if ilk is None:
        return None
    t = datetime.datetime.strptime(tarih, "%Y%m%d")
    for fark in range(TELAFI_GUN, 0, -1):  # 3, 2, 1: eksik olan en eski gunden baslanir
        gun = (t - datetime.timedelta(days=fark)).strftime("%Y%m%d")
        if gun < ilk or (sonra and gun <= sonra):
            continue
        if os.path.exists(os.path.join(KOK, "ozetler", gun + ".html")):
            if yeni_mukerrer(gun):
                return gun, False
        elif yayinda(gun):
            return gun, True
    return None
PDF_METIN_ALT_SINIRI = 200  # bundan kisa cikan metin, taranmis goruntu sayilir ve yazilmaz
# 05.12.2026: sinirlar artirildi (25 -> 40 sayfa, 150 -> 250 sayfa) ve OCR paralel calisir (OCR_ISCI). Uzun
# taranmis belgelerde (uluslararasi anlasmalar, mahkeme kararlari) ilk sayfalardan sonrasi okunmuyor, ozette
# "Ozet metnin ilk bolumune dayanir; tamami incelenemedi" kaliyordu.
OCR_SAYFA = 40  # taranmis bir PDF'te OCR ile okunacak en cok sayfa
OCR_KALAN = [250]  # bir calismada (bir gun) OCR ile okunacak toplam sayfa
OCR_ISCI = max(1, min(4, os.cpu_count() or 1))  # ayni anda calisan tesseract sayisi


def _tesseract(yol):
    """Tek bir sayfa resmini OCR ile okur; olmazsa bos doner. Paralel calistigi icin tesseract tek is
    parcacigiyla calistirilir (OMP_THREAD_LIMIT=1): 4 surec x 4 is parcacigi makineyi bogar."""
    tes = shutil.which("tesseract")
    if not tes:
        return ""
    ortam = dict(os.environ, OMP_THREAD_LIMIT="1")
    try:
        r = subprocess.run([tes, yol, "stdout", "-l", "tur"], check=True, timeout=120, capture_output=True, env=ortam)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace")


def _paralel_ocr(yollar):
    """Sayfa resimlerini OCR_ISCI kadar paralel okur; sonuclar ayni sirada doner."""
    if not yollar:
        return []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=OCR_ISCI) as havuz:
        return list(havuz.map(_tesseract, yollar))


def pdf_ocr(yol):
    """Metin katmani olmayan (taranmis) PDF'i OCR ile okur: pdftoppm + tesseract (Turkce).

    Araclar yoksa, sayfa hakki bittiyse ya da basarisizsa bos doner. Metnin basina OCR uyarisi konur:
    ozetleyen model ad ve sayilarda okuma hatasi olabilecegini bilsin.
    """
    ppm, tes = shutil.which("pdftoppm"), shutil.which("tesseract")
    sayfa = min(OCR_SAYFA, OCR_KALAN[0])
    if not (ppm and tes) or sayfa <= 0:
        return ""
    import tempfile
    with tempfile.TemporaryDirectory() as gecici:
        try:
            subprocess.run([ppm, "-r", "200", "-gray", "-l", str(sayfa), "-png", yol, os.path.join(gecici, "s")],
                           check=True, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return ""
        resimler = [os.path.join(gecici, ad) for ad in sorted(os.listdir(gecici))]
        OCR_KALAN[0] -= len(resimler)
        parcalar = _paralel_ocr(resimler)
    metin = "\n\n".join(p for p in parcalar if p.strip()).strip()
    if not metin:
        return ""
    return "[OCR ile okundu: taranmış belge; ad ve sayılarda okuma hatası olabilir]\n" + metin


# 02.12.2026: Karisik PDF. Cumhurbaskanligi atama kararlarinda baslik, karar sayisi ve imza metin katmaninda;
# atananlarin listesi (gorev ve ad) ise sayfaya gomulu resimdir. Toplam metin PDF_METIN_ALT_SINIRI'ni gectigi
# icin pdf_ocr hic calismiyor, ozette "Metin incelenemedi" kaliyordu. Metni kisa olup buyuk resim iceren
# sayfa ayrica OCR ile okunur ve sonucu o sayfanin metninin altina eklenir.
KARISIK_SAYFA_METNI = 1500  # bosluksuz metni bundan uzun sayfa zaten okunur sayilir
GORSEL_EN_AZ_GENISLIK = 800  # piksel; amblem ve kase gibi kucuk resimler sayilmaz
GORSEL_EN_AZ_ALAN = 100000  # piksel kare; tek satirlik ince seritler sayilmaz
KARISIK_COZUNURLUK = "300"  # ad ve unvanlardaki Turkce harfler icin taranmis PDF'tekinden yuksek
KARISIK_SAYFA = 40  # bir PDF'te OCR ile okunacak en cok karisik sayfa (24 kararlik gun 12 sayfa)


def _buyuk_gorsel(kaynak, derinlik=0):
    """Sayfanin (ya da icindeki form nesnesinin) kaynaklarinda metin tasiyabilecek buyuklukte resim var mi."""
    if kaynak is None or derinlik > 3:
        return False
    xo = kaynak.get_object().get("/XObject")
    if xo is None:
        return False
    for ref in xo.get_object().values():
        nesne = ref.get_object()
        tur = nesne.get("/Subtype")
        if tur == "/Image":
            en, boy = int(nesne.get("/Width", 0)), int(nesne.get("/Height", 0))
            if en >= GORSEL_EN_AZ_GENISLIK and en * boy >= GORSEL_EN_AZ_ALAN:
                return True
        elif tur == "/Form" and _buyuk_gorsel(nesne.get("/Resources"), derinlik + 1):
            return True
    return False


def gorselli_sayfalar(yol):
    """Buyuk resim iceren sayfalarin numaralari (1'den baslar). pypdf yoksa ya da PDF okunamazsa bos liste."""
    try:
        from pypdf import PdfReader  # yoksa ImportError
        sayfalar = PdfReader(yol).pages
    except Exception:
        return []
    sonuc = []
    for no, sayfa in enumerate(sayfalar, 1):
        try:
            if _buyuk_gorsel(sayfa.get("/Resources")):
                sonuc.append(no)
        except Exception:  # bozuk sayfa nesnesi: o sayfa atlanir
            continue
    return sonuc


def sayfa_ocr(yol, no):
    """Tek sayfayi KARISIK_COZUNURLUK ile goruntuye cevirip OCR ile okur; olmazsa bos doner."""
    ppm, tes = shutil.which("pdftoppm"), shutil.which("tesseract")
    if not (ppm and tes) or OCR_KALAN[0] <= 0:
        return ""
    import tempfile
    with tempfile.TemporaryDirectory() as gecici:
        try:
            subprocess.run([ppm, "-r", KARISIK_COZUNURLUK, "-gray", "-f", str(no), "-l", str(no), "-png", yol,
                            os.path.join(gecici, "s")],
                           check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return ""
        resimler = [os.path.join(gecici, ad) for ad in sorted(os.listdir(gecici))]
        OCR_KALAN[0] -= len(resimler)
        parcalar = [_tesseract(r) for r in resimler]
    return "\n".join(parcalar).strip()


def karisik_ocr(yol, metin, ocr=None):
    """Metin katmani olan PDF'te, metni kisa ve buyuk resim iceren sayfalari OCR ile de okur.

    [metin] pdftotext ciktisidir; sayfalar form feed (\\f) ile ayrilir. OCR sonucu, ilgili sayfanin metninin
    hemen altina isaretle eklenir; metin katmani (karar sayisi, tarih, imza) oldugu gibi kalir. Okunacak sayfa
    yoksa ya da OCR yapilamazsa [metin] degismeden doner. [ocr] deneme icindir (varsayilan sayfa_ocr).
    """
    ocr = ocr or sayfa_ocr
    sayfa_metinleri = metin.split("\f")
    # 05.12.2026: uzunluk bosluksuz olculur. pdftotext -layout satirlari boslukla doldurdugu icin ust yarisi metin,
    # alt yarisi resim olan sayfa (07.01.2016 atama kararlari: karar sayisi + resim liste + yonetmelik basi)
    # 1500'u gecip OCR'a girmiyor, adlar "okunamadi" kaliyordu. Tam dolu bir metin sayfasi bosluksuz ~2500+ tutar.
    adaylar = [no for no in gorselli_sayfalar(yol)
               if no <= len(sayfa_metinleri)
               and len(re.sub(r"\s", "", sayfa_metinleri[no - 1])) < KARISIK_SAYFA_METNI]
    eklenen = 0
    adaylar = adaylar[:KARISIK_SAYFA]
    # 05.12.2026: sayfalar paralel okunur (her sayfa ayri pdftoppm + tesseract)
    if ocr is sayfa_ocr and len(adaylar) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=OCR_ISCI) as havuz:
            okunanlar = list(havuz.map(lambda n: ocr(yol, n), adaylar))
    else:
        okunanlar = [ocr(yol, no) for no in adaylar]
    for no, okunan in zip(adaylar, okunanlar):
        if len(okunan) < 20:
            continue
        sayfa_metinleri[no - 1] = (sayfa_metinleri[no - 1].rstrip() + "\n\n[OCR ile okundu: sayfa %d, sayfadaki "
                                   "görüntü; ad ve sayılarda okuma hatası olabilir]\n%s\n" % (no, okunan))
        eklenen += 1
    return "\f".join(sayfa_metinleri) if eklenen else metin


def duzeltme_secildi(tarih):
    """27.11.2026: arsiv.py bu gunu "Metni incelenemedi" duzeltmesi icin sectiyse (yalniz --arsiv kipinde)
    ozet var olsa da gunun belgeleri yeniden indirilir (08.12.2026: "parca"; yalniz
    eksik parca yazilir, bkz. gorev/tamamla.py)."""
    if BEKLEME != ARSIV_BEKLEME:
        return False
    import json
    try:
        with open(os.path.join(KOK, "arsiv", "durum.json"), encoding="utf-8") as f:
            kayit = json.load(f).get("gunler", {}).get(tarih, {})
        return any(kayit.get(ad, 0) > 0 for ad in ("duzeltme", "duzeltme2", "atama3", "parca"))
    except (OSError, ValueError, AttributeError):
        return False


def taban_adresi(tarih):
    return "https://www.resmigazete.gov.tr/eskiler/%s/%s/" % (tarih[:4], tarih[4:6])


def yayinda(tarih):
    """O gunun sayisi sitede yayindaysa True. Ag hatasi, yayinda degil sayilir."""
    try:
        indir("%s%s.htm" % (taban_adresi(tarih), tarih), deneme=2)
        return True
    except (urllib.error.URLError, OSError):
        return False


def yeni_mukerrer(tarih):
    """Ozeti yayinlanmis bir gun icin, ozette henuz yer almayan bir mukerrer sayi ciktiysa numarasini dondurur.

    Ozetteki "N. Mükerrer Sayı" ibarelerinin en buyugu islenmis sayilir; bir sonraki
    mukerrerin fihristi sitede varsa o numara dondurulur. Ozet yoksa ya da yeni mukerrer
    yoksa 0 doner. Ag hatasi, mukerrer yok sayilir.
    """
    yol = os.path.join(KOK, "ozetler", tarih + ".html")
    if not os.path.exists(yol):
        return 0
    with open(yol, encoding="utf-8") as f:
        ozet = f.read()
    islenen = max([int(n) for n in re.findall(r"(\d+)\.\s*Mükerrer", ozet)] or [0])
    sonraki = islenen + 1
    if sonraki > MUKERRER_SINIRI:
        return 0
    try:
        indir("%s%sM%d.htm" % (taban_adresi(tarih), tarih, sonraki), deneme=1)
    except (urllib.error.URLError, OSError):
        return 0
    return sonraki


# 08.12.2026: Bazi PDF'lerin metin katmani bozuktur (yazi tipinin harf eslemesi yok): "BU TEBLİĞ" yerine "0A I4EF3"
# gibi anlamsiz metin cikar. 31.12.2025 sayisinda 100'den cok belge boyleydi; okunur sanilip modele gidiyor, gun
# defalarca denenip yazilamiyordu. Turkce'nin en sik sozcukleri gecmiyor ve isaretler coksa metin atilir, OCR yapilir.
SIK_SOZCUK = re.compile(r"\b(?:ve|bir|bu|ile|için|olarak|madde|sayılı|tarihli)\b", re.I)
BOZUK_ISARET = re.compile(r"[<>=?@&#$%*!\"':;+^~{}|\\\[\]]")


def bozuk_metin(metin):
    """PDF'ten cikan metin yazi tipi eslemesi bozuk oldugu icin anlamsiz mi."""
    dolu = re.sub(r"\s+", "", metin)
    if len(dolu) < 300 or len(SIK_SOZCUK.findall(metin)) > len(dolu) / 600:
        return False
    return len(BOZUK_ISARET.findall(dolu)) > 0.05 * len(dolu)


def pdf_metni(yol):
    """PDF'in metnini <ad>.pdf.txt dosyasina cikarir; buyuk PDF'ler bu sayede okunabilir.

    Sistemde pdftotext komutu ya da pypdf modulu varsa kullanilir; ikisi de yoksa ya da PDF
    taranmis goruntuyse (metin cikmiyorsa) dosya yazilmaz. Yazilan dosyanin yolunu dondurur.
    """
    hedef = yol + ".txt"
    metin = ""
    komut = shutil.which("pdftotext")
    if komut:
        try:
            subprocess.run([komut, "-layout", "-enc", "UTF-8", yol, hedef], check=True, timeout=180,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(hedef, encoding="utf-8", errors="replace") as f:
                metin = f.read()
        except (OSError, subprocess.SubprocessError):
            metin = ""
    if not metin.strip():
        try:
            from pypdf import PdfReader  # yoksa ImportError
            # sayfalar pdftotext'teki gibi form feed ile ayrilir (karisik_ocr sayfa sayfa bakar)
            metin = "\f".join((sayfa.extract_text() or "") for sayfa in PdfReader(yol).pages)
        except Exception:  # modul yok ya da PDF okunamadi
            metin = ""
    if bozuk_metin(metin):
        metin = pdf_ocr(yol)  # OCR araci yoksa bos kalir: anlamsiz metin yerine PDF'in kendisi okunur
    elif len(metin.strip()) < PDF_METIN_ALT_SINIRI:
        metin = pdf_ocr(yol) or metin  # 27.11.2026: taranmis PDF
    elif arsiv_kipi():
        metin = karisik_ocr(yol, metin)  # 02.12.2026: metni olan ama asil icerigi resim olan sayfalar
    if len(metin.strip()) < PDF_METIN_ALT_SINIRI:
        if os.path.exists(hedef):
            os.remove(hedef)
        return None
    with open(hedef, "w", encoding="utf-8") as f:
        f.write(metin)
    return hedef


BUYUK_PDF = 10 * 1024 * 1024  # bundan buyuk taranmis PDF'ler okuma aracina sigmayabilir
ILK_SAYFA = 8


def pdf_ilk_sayfalar(yol):
    """Buyuk, taranmis bir PDF'in ilk 8 sayfasini <ad>-ilk8.pdf olarak ayri kaydeder.

    Boylece model hic degilse ilk sayfalardaki tablolari Read araciyla okuyabilir. Sirayla
    pypdf modulu, qpdf ve mutool komutlari denenir; hicbiri yoksa ya da basarisizsa None doner.
    """
    hedef = os.path.splitext(yol)[0] + "-ilk%d.pdf" % ILK_SAYFA
    try:
        from pypdf import PdfReader, PdfWriter  # yoksa ImportError
        okuyucu = PdfReader(yol)
        yazici = PdfWriter()
        for sayfa in okuyucu.pages[:ILK_SAYFA]:
            yazici.add_page(sayfa)
        with open(hedef, "wb") as f:
            yazici.write(f)
        return hedef
    except Exception:  # modul yok ya da PDF okunamadi; komut satiri araclarina gec
        pass
    komutlar = []
    if shutil.which("qpdf"):
        komutlar.append([shutil.which("qpdf"), yol, "--pages", ".", "1-%d" % ILK_SAYFA, "--", hedef])
    if shutil.which("mutool"):
        komutlar.append([shutil.which("mutool"), "merge", "-o", hedef, yol, "1-%d" % ILK_SAYFA])
    for komut in komutlar:
        try:
            subprocess.run(komut, check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.exists(hedef) and os.path.getsize(hedef) > 0:
                return hedef
        except (OSError, subprocess.SubprocessError):
            continue
    return None


OFIS_SATIR = 3000  # bir tablodan metne cevrilecek en cok satir


def _hucre(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def ofis_metni(yol):
    """xls/xlsx/doc/docx dosyasinin duz metni; cevrilemezse bos dizgi.

    xlsx: openpyxl, xls: xlrd (pip), docx: zip icindeki document.xml (ek modul gerekmez),
    doc: antiword ya da catdoc (apt). Tablolar satir satir, hucreler " | " ile ayrilarak yazilir.
    """
    uzanti = os.path.splitext(yol)[1].lower()
    satirlar = []
    try:
        if uzanti == ".xlsx":
            from openpyxl import load_workbook
            kitap = load_workbook(yol, read_only=True, data_only=True)
            for sayfa in kitap.worksheets:
                satirlar.append("[Sayfa: %s]" % sayfa.title)
                for satir in sayfa.iter_rows(values_only=True):
                    hucreler = [_hucre(v) for v in satir]
                    if any(hucreler):
                        satirlar.append(" | ".join(hucreler).strip(" |"))
                    if len(satirlar) >= OFIS_SATIR:
                        break
        elif uzanti == ".xls":
            import xlrd
            kitap = xlrd.open_workbook(yol)
            for sayfa in kitap.sheets():
                satirlar.append("[Sayfa: %s]" % sayfa.name)
                for i in range(sayfa.nrows):
                    hucreler = [_hucre(v) for v in sayfa.row_values(i)]
                    if any(hucreler):
                        satirlar.append(" | ".join(hucreler).strip(" |"))
                    if len(satirlar) >= OFIS_SATIR:
                        break
        elif uzanti == ".docx":
            import zipfile
            with zipfile.ZipFile(yol) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
            xml = re.sub(r"</w:p>|<w:br/>|</w:tr>", "\n", xml)
            xml = re.sub(r"</w:tc>", " | ", xml)
            satirlar = [html.unescape(re.sub(r"<[^>]+>", "", xml))]
        elif uzanti == ".doc":
            for arac, secenek in (("antiword", ["-m", "UTF-8.txt"]), ("catdoc", ["-d", "utf-8"])):
                yolu = shutil.which(arac)
                if not yolu:
                    continue
                r = subprocess.run([yolu] + secenek + [yol], capture_output=True, timeout=120)
                if r.returncode == 0 and r.stdout.strip():
                    satirlar = [r.stdout.decode("utf-8", "replace")]
                    break
    except Exception:  # modul yok, dosya bozuk ya da bicim tanınmadi
        return ""
    metin = "\n".join(satirlar)
    return re.sub(r"[ \t]+\n", "\n", metin).strip()


def kaydet(taban, cikti, ad):
    """Tek bir dosyayi indirir: PDF oldugu gibi, HTML duz metne cevrilerek. HTML'in ham halini dondurur."""
    bayt = indir(taban + ad)
    if ad.lower().endswith(OFIS):
        yol = os.path.join(cikti, ad)
        with open(yol, "wb") as f:
            f.write(bayt)
        metin = ofis_metni(yol)
        if len(metin) >= 50:
            with open(yol + ".txt", "w", encoding="utf-8") as f:
                f.write(metin)
        return None
    if ad.lower().endswith(".pdf"):
        yol = os.path.join(cikti, ad)
        with open(yol, "wb") as f:
            f.write(bayt)
        # Metin katmani yoksa (taranmis goruntu) ve dosya buyukse ilk sayfalar ayrica kaydedilir
        if pdf_metni(yol) is None and len(bayt) > BUYUK_PDF:
            pdf_ilk_sayfalar(yol)
        return None
    sayfa = coz(bayt)
    with open(os.path.join(cikti, os.path.splitext(ad)[0] + ".txt"), "w", encoding="utf-8") as f:
        f.write(metne_cevir(gorselleri_oku(sayfa, taban), taban))
    return sayfa


def sayi_indir(fihrist, taban, cikti, fihrist_adi, hatalar, ekler):
    """Bir sayinin fihristini ve maddelerini indirir.

    Yonetmeliklerin ekleri (ornegin 20261112-1-1.pdf) fihristte degil, maddenin kendi
    sayfasinda baglanti olarak durur; bu yuzden her HTML maddenin icindeki ekler de indirilir.
    """
    with open(os.path.join(cikti, fihrist_adi), "w", encoding="utf-8") as f:
        f.write(metne_cevir(gorselleri_oku(fihrist, taban), taban))  # eski yillarda butun sayi fihristte

    maddeler = list(dict.fromkeys(MADDE.findall(fihrist)))
    gorulen = set(a.lower() for a in maddeler)
    for ad in maddeler:
        try:
            sayfa = kaydet(taban, cikti, ad)
        except (urllib.error.URLError, OSError) as e:
            hatalar.append("%s (%s)" % (ad, e))
            continue
        if sayfa is None:
            continue
        # Yalnizca bu maddeye ait ekler: adi "<madde>-" ile baslayanlar
        on_ek = os.path.splitext(ad)[0].lower() + "-"
        for ek in dict.fromkeys(MADDE.findall(sayfa)):
            if not ek.lower().startswith(on_ek) or ek.lower() in gorulen:
                continue
            gorulen.add(ek.lower())
            try:
                kaydet(taban, cikti, ek)
                ekler.append((ad, ek))
            except (urllib.error.URLError, OSError) as e:
                hatalar.append("%s (%s)" % (ek, e))


if __name__ == "__main__":
    main()
