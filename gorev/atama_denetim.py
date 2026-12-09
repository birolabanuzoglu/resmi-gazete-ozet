"""Atama kapsam denetimi (08.12.2026).

Fihristinde "ATAMA KARARLARI" basligi olan gunlerde (arsiv/atama_gunleri.json) yalnizca atama maddelerini
indirir, metne cevirir (gerekirse OCR), kararlarda gecen kisi adlarini cikarir ve ozetteki Atamalar
bolumunde kacinin gectigine bakar. Sonuc arsiv/atama_kapsam/<yil>.json dosyasina yazilir; arsiv.atama_eksik
bu dosyalara gore adlari eksik kalan gunleri duzeltme kuyruguna (onde) alir.

Kullanim: python3 gorev/atama_denetim.py <yil> [<yil> ...]
LLM kullanmaz; yalnizca siteden indirme, pdftotext/tesseract ve metin karsilastirmasi yapar.
"""
import json
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arsiv  # noqa: E402
import denetle  # noqa: E402
import indir  # noqa: E402

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CIKTI = os.path.join(KOK, "arsiv", "atama_kapsam")
BASLIK = re.compile(r"(?i)ATAMA\s+KARAR")
# Atama bolumunden sonra gelebilecek bolum basliklari (buyuk harf)
SONRAKI = re.compile(r"YARGI B[ÖO]L[ÜU]M[ÜU]|[İI]L[ÂA]N B[ÖO]L[ÜU]M[ÜU]|Y[ÖO]NETMEL[İI]K|TEBL[İI][ĞG]|KURUL KARAR|"
                     r"GENELGE|KARARNAME|CUMHURBA[ŞS]KANI KARAR|[ÜU]N[İI]VERS[İI]TE|ANAYASA MAHKEMES|MAHKEME|"
                     r"MİLLETLERARASI|KANUN")


def atama_maddeleri(fihrist_html):
    """Fihristte ATAMA KARARLARI basligi ile sonraki bolum basligi arasindaki madde dosya adlari."""
    duz = fihrist_html
    m = BASLIK.search(re.sub(r"<[^>]+>", " ", duz))
    if not m:
        return []
    # Ham HTML'de basligin yeri
    i = BASLIK.search(duz)
    if not i:
        return []
    geri = duz[i.end():]
    bitis = len(geri)
    for s in SONRAKI.finditer(re.sub(r"<a\b[^>]*>.*?</a>", lambda x: " " * len(x.group(0)), geri, flags=re.S)):
        bitis = s.start()
        break
    return list(dict.fromkeys(indir.MADDE.findall(geri[:bitis])))


def gun_denetle(t):
    taban = indir.taban_adresi(t)
    try:
        fihrist = indir.coz(indir.indir(taban + t + ".htm"))
    except Exception as exc:  # ag hatasi
        return {"hata": "fihrist: %s" % exc.__class__.__name__}
    maddeler = atama_maddeleri(fihrist)
    klasor = os.path.join(KOK, "calisma", t)
    shutil.rmtree(klasor, ignore_errors=True)
    os.makedirs(klasor)
    indirilen = []
    for ad in maddeler:
        try:
            indir.kaydet(taban, klasor, ad)
            indirilen.append(ad)
        except Exception:
            continue
    adlar = denetle.kaynak_atama_adlari(t)
    ozet_yolu = os.path.join(KOK, "ozetler", t + ".html")
    if not os.path.exists(ozet_yolu):
        return {"madde": indirilen, "kaynak": len(adlar), "ozet": False}
    with open(ozet_yolu, "rb") as f:
        ham = f.read().replace(b"\r\n", b"\n")  # iz depodaki (LF) bayta gore; Windows kopyasi CRLF olabilir
    ozet = ham.decode("utf-8", "replace")
    bolum = re.search(r"(?is)<h2[^>]*>\s*Atamalar.*?</h2>(.*?)(?=<h2|\Z)", ozet)
    govde = denetle._kok(denetle.duz(bolum.group(1))) if bolum else ""
    eksik = [gorunen for kok, gorunen in adlar if not denetle.ad_tabloda(kok, govde)]
    shutil.rmtree(klasor, ignore_errors=True)
    return {"madde": indirilen, "kaynak": len(adlar), "eksik": len(eksik), "ornek": eksik[:15], "iz": arsiv.ozet_izi(ham)}


def main():
    yillar = sys.argv[1:]
    gunler = sorted(g for g in arsiv.atama_gunleri() if g[:4] in yillar)
    indir.BEKLEME = indir.ARSIV_BEKLEME
    indir.OCR_SAYFA = 60
    os.makedirs(CIKTI, exist_ok=True)
    for yil in yillar:
        yol = os.path.join(CIKTI, yil + ".json")
        sonuc = {}
        if os.path.exists(yol):
            with open(yol, encoding="utf-8") as f:
                sonuc = json.load(f).get("gunler", {})
        for t in [g for g in gunler if g[:4] == yil]:
            indir.OCR_KALAN[0] = 400
            bas = time.time()
            sonuc[t] = gun_denetle(t)
            sonuc[t]["sure"] = round(time.time() - bas)
            print(t, json.dumps(sonuc[t], ensure_ascii=False)[:300], flush=True)
            with open(yol, "w", encoding="utf-8") as f:
                json.dump({"tarih": time.strftime("%Y-%m-%d"), "gunler": sonuc}, f, ensure_ascii=False, indent=0, sort_keys=True)


if __name__ == "__main__":
    main()
