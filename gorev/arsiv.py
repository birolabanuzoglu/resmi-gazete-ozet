#!/usr/bin/env python3
"""Arsiv: gecmis gunlerin ozetleri icin siradaki gunu secer ve denemeleri kaydeder.

Kullanicinin 2026-11-18 istegi: 2020'den bu yana butun sayilarin ozeti, gunluk ozetle ayni
bicimde, yeniden eskiye dogru. Ilk asama 90 gunluk deneme (ARALIK_BAS - ARALIK_SON). Aralik
yalnizca bu dosyada degisir; arsiv rutini betiklere dokunamaz (is akisi reddeder).

Kullanim:
  python3 gorev/arsiv.py sonraki                    siradaki (ozeti olmayan) gunu verir, denemesini kaydeder
  python3 gorev/arsiv.py sonraki --parca            ayrica ozeti olup bir parcasi eksik gunleri de verir (DUZELTME
                                                    satiriyla); yalniz gorev/tamamla.py kullananlar icin: var olan
                                                    ozet bastan yazilmaz, yalniz eksik parca tamamlanir
  python3 gorev/arsiv.py hata <yyyyMMdd> "<neden>"  o gunu sorunlu olarak kaydeder (atlanir)
  python3 gorev/arsiv.py durum                      ilerleme: yazilan, kalan, sorunlu gunler

"sonraki" ciktisinin ilk satiri:
  GUNLUK_BEKLENIYOR <bugun>  bugunun gunluk ozeti henuz yayinda degil; arsiv beklesin, bitir
  ARSIV_BITTI                aralikta yazilacak gun kalmadi
  ARSIV_TARIHI <yyyyMMdd>    bu gunu ozetle: python3 gorev/indir.py <tarih> --arsiv
Ardindan bilgi satirlari: DENEME <n>/<sinir> ve KALAN <gun sayisi>.

Denemeler arsiv/durum.json dosyasinda tutulur ("gunler": tarih -> {"deneme", "son", "hata"}; duzeltme
secimleri "duzeltme" (27.11 ilk tur) ve "duzeltme2", "duzeltme2_iz" (02.12 ikinci tur)).
Ozeti yazilamadan DENEME_SINIRI kez secilen gun (kullanim siniri, cok buyuk sayi) ya da "hata"
ile kaydedilen gun (denetim gecmedi, sayi bulunamadi) atlanir; "durum" ciktisinda SORUNLU
olarak gorunur. Elle bakildiktan sonra durum.json'dan silinirse yeniden denenir.
"""
import datetime
import hashlib
import json
import random
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yayinla  # noqa: E402  (git yardimcisi ve depo koku)

KOK = yayinla.KOK
ARALIK_BAS = "20000101"  # 27.11.2026: patron hedefi 2000'e cekti (once 20200101); yeniden eskiye
#   dogru secildigi icin once 2020-2026 bosluklari dolar, sonra 2019'dan geriye inilir
ARALIK_SON = "20260917"  # gunluk ozetler 11 Kasim 2026'da basladi; arsiv bunun oncesidir
# Kullanim sinirina takilan calisma da deneme sayilir (calisma yarida kesilir, kayit dusemez);
# 18 Kasim'daki ilk elle calistirma boyle kesildi. Bu yuzden sinir 3 degil 5.
DENEME_SINIRI = 5
# 05.12.2026: girdi/OCR iyilestirmeleri ve denetimdeki "okunamadi" atama hucresi hatasinin duzeltilmesinden sonra
# sinira takilmis gunler (129 gun; 23'u atama karari iceren gun) iki deneme daha alir. "hata" kaydi olanlar
# (sayi bulunamadi) yeniden secilmez. durum.json'daki sayaclara dokunulmaz (paralel calismalar geri yazar).
YENI_DENEME_SINIRI = 7
DURUM = os.path.join(KOK, "arsiv", "durum.json")
TR = datetime.timezone(datetime.timedelta(hours=3))
# Ayni anda birden cok arsiv calismasi olabilir (18 Kasim'da kullanici 81 gunun hemen yazilmasini
# istedi). Her secimden once main'deki yayin ve deneme kayitlarina bakilir; baska bir calismanin
# son MESGUL_DAKIKA icinde sectigi (ve henuz yayimlamadigi) gun atlanir.
MESGUL_DAKIKA = 40
ADAY_SAYISI = 25  # 08.12.2026: secimde rastgele secilen ilk uygun gun sayisi (paralel cakismayi azaltir)
# 27.11.2026: "Metni incelenemedi" duzeltmesi. Okunamayan madde iceren arsiv ozeti (ARALIK_BAS -
# DUZELTME_SON) bir kez yeniden yazilir; durum.json'da gunun kaydina "duzeltme": 1 yazilir. Yeni gunler
# ve duzeltmeler sirayla secilir (dakikanin tek/ciftine gore once biri; o bos ise oteki).
DUZELTME_SON = "20261110"  # arsiv ozetlerinin son gunu; sonrasi gunluk rutinindir
DUZELTME_IZI = re.compile(r"incelenemedi|incelenememi|dahil edilemedi|dahil edilememi|okunamad|erişilemedi|"
                          r"ulaşılamadı|metni (?:verilmedi|alınamadı|mevcut değil|bulunmuyor|sağlanmadı)", re.I)
# 02.12.2026: Talimatin karsilastirma tablosunda istedigi "Onceki metne ulasilamadi" ifadesi okunamayan icerik
# degildir (eski metin bulunamadi demektir); iz sayilmaz. Sayildigi icin 463 gun bos yere duzeltmeye seciliyordu.
IZ_DISI = re.compile(r"önceki metne ulaşılamad\w*"
                     # 05.12.2026: model ayni seyi baska sozlerle de yaziyor ("Eski metin, degisiklik metninde
                     # verilmedigi icin onceki hale ulasilamadi", "(eski metne ulasilamadi)"). Bu cumleler okunamayan
                     # icerik degil, karsilastirma tablosunun aciklamasidir; yeni gunlerin %10'u yalniz bu yuzden
                     # duzeltme kuyruguna giriyordu. "eski/onceki/mulga" ile "ulasilama-" ayni cumledeyse iz sayilmaz.
                     r"|[^.<>]*\b(?:eski|önceki|mülga)\b[^.<>]*?ulaşılama(?:d|m)\w*[^.<>]*", re.I)
# 02.12.2026: Ikinci duzeltme turu. Ilk turda secilen gunun "duzeltme" kaydi hemen 1 oluyordu; Evren ve Karinca
# ozeti zaten olan gunu "zaten olusturulmus" diye atladigi icin secilen 2.876 gunun yalniz 127'si yeniden
# yazildi. Atama kararlarindaki resimler de OCR'a girmiyordu (indir.karisik_ocr). Ikinci turda secimde
# "duzeltme2" bir artar ve ozetin o anki izi ("duzeltme2_iz") yazilir. Ozet sonradan degistiyse gun bu turda
# bitmistir; degismediyse (deneme yarida kaldi) DUZELTME_SINIRI'na kadar yeniden secilir. Okunamayan atama
# iceren gunler once gelir (patronun 02.12.2026 istegi: gorsel atamalar Atamalar bolumunde gorunsun).
DUZELTME_SINIRI = 3
ATAMA_SINIRI = 2  # 05.12.2026: eksik atamali gun en cok bu kadar yeniden secilir (atama3 sayaci)
# 08.12.2026 (patronun istegi): var olan ozet artik bastan yazilmaz; yalniz eksik parcasi tamamlanir
# (gorev/tamamla.py). Secim sayaci "parca", secildigi andaki ozet izi "parca_iz". Eski sayaclar (duzeltme,
# duzeltme2, atama3) gecmis kayittir, secimde kullanilmaz. Gun en cok PARCA_SINIRI kez secilir.
PARCA_SINIRI = 2
ATAMA_PARCA_SINIRI = 8  # 09.12.2026: eksik atamali gunler; ilk haklari tamamla.py'deki hatalarla bosa gitmisti.
# 09.12.2026 (2): 5'ten 8'e: dogru okunan adlarin atilmasi duzeltildi; hakki biten gunler 3 kez daha denensin.
ATAMALAR_BOLUMU = re.compile(r"<h2>\s*Atamalar\s*</h2>(.*?)(?=<h2|\Z)", re.S | re.I)


def ozet_izi(ham):
    return hashlib.sha1(ham).hexdigest()[:12]


def okunamaz(metin):
    """Metinde okunamayan madde izi var mi ("Onceki metne ulasilamadi" haric; bkz. IZ_DISI)."""
    return bool(DUZELTME_IZI.search(IZ_DISI.sub("", metin)))


def atama_okunamadi(metin):
    """Ozette okunamayan atama karari var mi: Atamalar bolumunde ya da "atama" gecen ayni paragraf, madde
    ya da satirda okunamadi izi (eski ozetlerde Atamalar bolumu yok)."""
    m = ATAMALAR_BOLUMU.search(metin)
    if m and okunamaz(m.group(1)):
        return True
    return any(re.search(r"atama", b, re.I) and okunamaz(b)
               for b in re.split(r"</(?:p|li|tr|h3)>", metin, flags=re.I))


# 05.12.2026: Atama karari olup adlari ozete girmemis gunler de duzeltme kuyruguna girer (iz olmasa bile):
# Atamalar bolumu yok ya da tablosu bos, ya da bolumun girisi listenin kisaltildigini/bir bolumunun
# aktarilmadigini soyluyor. Boyle gunler okunamayan atama iceren gunlerle birlikte kuyrugun basina alinir;
# adlar ozete girince Atamalar sayfasina (atama_dizin) kendiliginden eklenir.
ATAMA_MADDESI = re.compile(r"<h3[^>]*>[^<]*atama karar[^<]*</h3>|<a\s[^>]*href=[^>]*>[^<]*atama karar", re.I | re.S)
ATAMA_KISMI = re.compile(r"kısaltıl|uzunluk sınırı|bir bölümü|bir kısmı|listenin devamı|yalnızca (?:ilk|bir)|"
                         r"tamamı (?:bu özette |tabloya )?(?:aktarılma|verilme|yer verilme)|aktarılamamış|"
                         r"tabloya (?:alınmadı|aktarılmadı)", re.I)


ATAMA_GUNLERI = os.path.join(KOK, "arsiv", "atama_gunleri.json")
_atama_gunleri = []


def atama_gunleri():
    """Fihristinde "ATAMA KARAR" basligi olan gunler (arsiv/atama_gunleri.json; 05.12.2026'da siteden tarandi).

    Ozetler atama maddesini cogu zaman "Metni incelenemeyen maddeler" ya da "8 numarali karar (basligi okunamadi)"
    diye yaziyor; ozetin kendisinden atama oldugu anlasilmiyordu (2022'deki 66 atamali gunun 33'unde Atamalar
    bolumu hic yoktu).
    """
    if not _atama_gunleri:
        try:
            with open(ATAMA_GUNLERI, encoding="utf-8") as f:
                _atama_gunleri.append(set(json.load(f).get("gunler", [])))
        except (OSError, ValueError):
            _atama_gunleri.append(set())
    return _atama_gunleri[0]


ATAMA_KAPSAM = os.path.join(KOK, "arsiv", "atama_kapsam")
_atama_kapsam = []


def atama_kapsam():
    """arsiv/atama_kapsam/<yil>.json (gorev/atama_denetim.py): gun -> kaynakta/ozette eksik ad sayilari."""
    if not _atama_kapsam:
        veri = {}
        if os.path.isdir(ATAMA_KAPSAM):
            for ad in sorted(os.listdir(ATAMA_KAPSAM)):
                if ad.endswith(".json"):
                    try:
                        with open(os.path.join(ATAMA_KAPSAM, ad), encoding="utf-8") as f:
                            veri.update(json.load(f).get("gunler", {}))
                    except (OSError, ValueError):
                        continue
        _atama_kapsam.append(veri)
    return _atama_kapsam[0]


BOS_HUCRE = re.compile(r"(?:belirtilmem|okunamad|—|-|–|$)", re.I)


def adsiz_satirlar(govde):
    """Atamalar tablosunda ne eski ne yeni gorevlinin adi olan satirlar (08.12.2026: 31.12.2021 ve 29 gunde model
    adlari okuyamayinca "Atama Karari 2021/617 | Belirtilmemis | Belirtilmemis" yazmisti; tablo dolu sayiliyordu)."""
    sonuc = []
    for satir in re.findall(r"<tr[^>]*>.*?</tr>", govde, re.S | re.I):
        hucre = re.findall(r"<td[^>]*>(.*?)</td>", satir, re.S | re.I)
        if len(hucre) >= 3 and all(BOS_HUCRE.match(re.sub(r"<[^>]+>", "", h).strip()) for h in hucre[1:3]):
            sonuc.append(satir)
    return sonuc


def atama_eksik(metin, tarih=None):
    """Ozette atama karari var (madde basligindan ya da fihristten bilinen) ama adlar tabloya (tam) girmemis mi."""
    # 08.12.2026: kaynakla karsilastirma (atama_denetim) bu ozetin bu hali icin eksik ad bulduysa
    k = atama_kapsam().get(tarih) if tarih else None
    if k and k.get("iz") and k.get("iz") == ozet_izi(metin.encode("utf-8")):
        if k.get("eksik", 0) >= 3 and k.get("eksik", 0) >= 0.1 * max(1, k.get("kaynak", 0)):
            return True
    fihristte = bool(tarih) and tarih in atama_gunleri()
    if not fihristte and not ATAMA_MADDESI.search(metin):
        return False
    m = ATAMALAR_BOLUMU.search(metin)
    if not m:
        return True
    govde = m.group(1)
    if not re.search(r"<td", govde, re.I) or okunamaz(govde):
        return True  # tablo yok/bos ya da adlarin bir kismi okunamamis (OCR iyilestirmesiyle yeniden denenir)
    if 2 * len(adsiz_satirlar(govde)) >= len(re.findall(r"<tr[^>]*>(?=\s*<td)", govde, re.I)):
        return True  # satirlarin en az yarisinda kimsenin adi yok
    return bool(ATAMA_KISMI.search(re.sub(r"<[^>]+>", " ", govde.split("<table")[0])))


def duzeltilecekler(veri):
    """Bir parcasi eksik arsiv ozetleri (PARCA_SINIRI'na ulasmamis): once okunamayan ya da eksik atama icerenler,
    sonra okunamayan maddesi olanlar; ikisinde de en yeni basta."""
    klasor = os.path.join(KOK, "ozetler")
    atama, diger = [], []
    for ad in sorted(os.listdir(klasor), reverse=True):
        t = ad[:8]
        if not (ad.endswith(".html") and t.isdigit() and ARALIK_BAS <= t <= DUZELTME_SON):
            continue
        hak = veri["gunler"].get(t, {}).get("parca", 0)
        if hak >= ATAMA_PARCA_SINIRI:
            continue
        try:
            with open(os.path.join(klasor, ad), "rb") as f:
                metin = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        if atama_eksik(metin, t):
            atama.append(t)
        elif hak < PARCA_SINIRI and okunamaz(metin):
            (atama if atama_okunamadi(metin) else diger).append(t)
    return atama + diger


def bugun():
    return datetime.datetime.now(TR).strftime("%Y%m%d")


def ozet_var(tarih):
    return os.path.exists(os.path.join(KOK, "ozetler", tarih + ".html"))


def durum_oku():
    try:
        with open(DURUM, encoding="utf-8") as f:
            veri = json.load(f)
        if isinstance(veri, dict) and isinstance(veri.get("gunler"), dict):
            return veri
    except (OSError, ValueError):
        pass
    return {"gunler": {}}


def durum_yaz(veri):
    os.makedirs(os.path.dirname(DURUM), exist_ok=True)
    veri["gunler"] = dict(sorted(veri["gunler"].items(), reverse=True))
    with open(DURUM, "w", encoding="utf-8", newline="\n") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def gunler():
    """Araliktaki gunler, en yeni basta."""
    bas = datetime.datetime.strptime(ARALIK_BAS, "%Y%m%d")
    gun = datetime.datetime.strptime(ARALIK_SON, "%Y%m%d")
    while gun >= bas:
        yield gun.strftime("%Y%m%d")
        gun -= datetime.timedelta(days=1)


def gonder(mesaj):
    """durum.json'u commit eder ve yayinla.py gibi oturumun dalina (claude/...) gonderir.

    Gonderilemezse yalnizca uyarir: deneme kaydi bir sonraki yayinla birlikte gider.
    ARSIV_GONDERME=0 ortam degiskeni gonderimi atlar (yerel deneme).
    """
    yayinla.git("add", "arsiv/durum.json")
    if yayinla.git("diff", "--cached", "--quiet", check=False).returncode != 0:
        kimlik = []
        if not yayinla.git("config", "user.name", check=False, capture=True).stdout.strip():
            kimlik = ["-c", "user.name=Resmi Gazete Ozet", "-c", "user.email=resmi-gazete-ozet@users.noreply.github.com"]
        yayinla.git(*kimlik, "commit", "-q", "-m", mesaj)
    if os.environ.get("ARSIV_GONDERME") == "0":
        return
    dal = yayinla.git("rev-parse", "--abbrev-ref", "HEAD", capture=True).stdout.strip()
    hedef = dal if dal.startswith("claude/") else "main"
    if not yayinla.gonder_dene(hedef, deneme=3):
        print("UYARI deneme kaydi gonderilemedi (" + hedef + "); yayinla.py ile birlikte gidecek")


def ana_dal():
    """origin/main'deki yayimlanmis gunler ve deneme kayitlari (es zamanli calismalar icin).

    Yalnizca okunur (fetch); oturumun dali main'le birlestirilmez. Ag yoksa ya da yerel denemede
    (ARSIV_GONDERME=0) bos doner.
    """
    if os.environ.get("ARSIV_GONDERME") == "0":
        return set(), {}
    if yayinla.git("fetch", "-q", "origin", "main", check=False).returncode != 0:
        return set(), {}
    liste = yayinla.git("ls-tree", "--name-only", "origin/main", "ozetler/", check=False, capture=True).stdout
    yayinda = set(re.findall(r"ozetler/(\d{8})\.html", liste))
    r = yayinla.git("show", "origin/main:arsiv/durum.json", check=False, capture=True)
    try:
        uzak = json.loads(r.stdout).get("gunler", {}) if r.returncode == 0 else {}
    except ValueError:
        uzak = {}
    return yayinda, uzak


SAYACLAR = ("deneme", "duzeltme", "duzeltme2", "atama3", "parca")


def birlestir(gunler_, uzak):
    """Iki deneme kaydini birlestirir: her gun icin daha yeni (son, deneme) olan kalir.

    08.12.2026: sayaclar (deneme, duzeltme, duzeltme2, atama3) iki kayittan buyugu alinarak korunur. Paralel 13 tur
    eski kopya uzerinden yazinca sayaclar geri dusuyor, ayni gun sinira hic ulasmadan defalarca yeniden yaziliyordu
    (20220915, 5-8 Aralik arasinda 15 kez).
    """
    for t, k in uzak.items():
        y = gunler_.get(t)
        if y is None:
            gunler_[t] = k
            continue
        yeni = dict(k) if (k.get("son", ""), k.get("deneme", 0)) > (y.get("son", ""), y.get("deneme", 0)) else dict(y)
        for ad in SAYACLAR:
            enbuyuk = max(k.get(ad, 0), y.get(ad, 0))
            if enbuyuk:
                yeni[ad] = enbuyuk
        gunler_[t] = yeni


def mesgul(kayit, simdi):
    """Gunu son MESGUL_DAKIKA icinde baska bir calisma secmis ve hata kaydetmemisse True."""
    if kayit.get("hata") or not kayit.get("son"):
        return False
    try:
        son = datetime.datetime.strptime(kayit["son"], "%Y-%m-%d %H:%M").replace(tzinfo=TR)
    except ValueError:
        return False
    return simdi - son < datetime.timedelta(minutes=MESGUL_DAKIKA)


def sonraki(parca=False):
    if False:
        print("GUNLUK_BEKLENIYOR", bugun())
        return
    yayinda, uzak = ana_dal()
    veri = durum_oku()
    birlestir(veri["gunler"], uzak)
    simdi = datetime.datetime.now(TR)
    kalan = [t for t in gunler() if not ozet_var(t) and t not in yayinda]
    duzelt = duzeltilecekler(veri) if parca else []
    sira = [("duzeltme", duzelt), ("yeni", kalan)]
    if simdi.minute % 2:
        sira.reverse()
    for tur, liste in sira:
        # 08.12.2026: 13 paralel tur ayni dakikada listenin basindaki ayni gunu seciyordu (7 Aralik'ta 668 yayinin
        # yalnizca 332'si farkli gundu). Uygun ilk ADAY_SAYISI gunden biri rastgele secilir; oncelik sirasi korunur.
        adaylar = []
        for t in liste:
            kayit = veri["gunler"].get(t, {})
            if mesgul(kayit, simdi) or (tur == "yeni" and (kayit.get("deneme", 0) >= YENI_DENEME_SINIRI
                                                         or (kayit.get("hata") and kayit.get("deneme", 0) >= DENEME_SINIRI))):
                continue
            adaylar.append(t)
            if len(adaylar) >= ADAY_SAYISI:
                break
        if adaylar:
            t = random.choice(adaylar)
            kayit = veri["gunler"].get(t, {})
            if tur == "duzeltme":
                with open(os.path.join(KOK, "ozetler", t + ".html"), "rb") as f:
                    ham = f.read()
                kayit["parca"] = kayit.get("parca", 0) + 1
                kayit["parca_iz"] = ozet_izi(ham)
            else:
                kayit["deneme"] = kayit.get("deneme", 0) + 1
            kayit["son"] = datetime.datetime.now(TR).strftime("%Y-%m-%d %H:%M")
            veri["gunler"][t] = kayit
            durum_yaz(veri)
            gonder(("Arsiv duzeltme " if tur == "duzeltme" else "Arsiv denemesi ") + t)
            print("ARSIV_TARIHI", t)
            print("DENEME %d/%d" % (kayit.get("deneme", 0), YENI_DENEME_SINIRI))
            if tur == "duzeltme":
                print("DUZELTME", len(duzelt))
            print("KALAN", len(kalan))
            return
    print("ARSIV_BITTI")


def hata(tarih, neden):
    veri = durum_oku()
    kayit = veri["gunler"].get(tarih, {})
    kayit["deneme"] = DENEME_SINIRI  # yeniden secilmesin; elle bakilacak
    kayit["hata"] = " ".join(neden.split())[:200] or "belirtilmedi"
    kayit["son"] = datetime.datetime.now(TR).strftime("%Y-%m-%d %H:%M")
    veri["gunler"][tarih] = kayit
    durum_yaz(veri)
    gonder("Arsiv hatasi " + tarih)
    print("KAYDEDILDI", tarih)


def rapor():
    yayinda, uzak = ana_dal()
    veri = durum_oku()
    birlestir(veri["gunler"], uzak)
    tum = list(gunler())
    yazilan = [t for t in tum if ozet_var(t) or t in yayinda]
    print("ARALIK", ARALIK_BAS, ARALIK_SON, len(tum), "gun")
    print("YAZILAN", len(yazilan))
    print("KALAN", len(tum) - len(yazilan))
    print("DUZELTME_KALAN", len(duzeltilecekler(veri)))
    for t in tum:
        kayit = veri["gunler"].get(t, {})
        if t not in yazilan and (kayit.get("deneme", 0) >= YENI_DENEME_SINIRI or kayit.get("hata")):
            print("SORUNLU", t, kayit.get("hata", "deneme siniri (%d)" % YENI_DENEME_SINIRI))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    komut = sys.argv[1] if len(sys.argv) > 1 else ""
    if komut == "sonraki" and sys.argv[2:] in ([], ["--parca"]):
        sonraki(parca="--parca" in sys.argv)
    elif komut == "hata" and len(sys.argv) >= 3 and len(sys.argv[2]) == 8 and sys.argv[2].isdigit():
        hata(sys.argv[2], " ".join(sys.argv[3:]))
    elif komut == "durum" and len(sys.argv) == 2:
        rapor()
    else:
        sys.exit("Kullanim: arsiv.py sonraki [--parca] | hata <yyyyMMdd> <neden> | durum")


if __name__ == "__main__":
    main()
