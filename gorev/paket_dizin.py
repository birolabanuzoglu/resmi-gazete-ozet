#!/usr/bin/env python3
"""Yil paketleri (uygulama 2.8.7): bir yilin butun ozetleri tek dosyada, mevzuat/paket/YYYY.json.

Neden: Uygulamanin "eski ozetleri indir" secenegi arsivi gun gun, her gun icin ayri istekle indiriyordu
(08.12.2026'da 5.064 istek; bilgisayarda bile yarim saat, telefonda kullanici vazgeciyordu). Patronun istegiyle
(08.12.2026) yil yil iner: 2012-2026 icin 15 dosya, GitHub sikistirdigi icin telefona toplam 14 MB kadar gelir.

Bicim: gecerli JSON; her gun ayri satirda, en yeni basta. Uygulama akis hâlinde okur: gun indikce kaydedilir, yarida
kalan yil kaldigi gunden surer, yalniz son gunler gerekiyorsa gerisi hic indirilmez.

  {"surum":1,"yil":"2026","n":341,"b":5400000,"z":1080000,"iz":"a1b2c3d4","g":[
  ["20261208","<h1>..."],
  ["20261207","<h1>..."]
  ]}

  n: gun sayisi · b: ozet dosyalarinin toplam boyutu (bayt; telefonda kaplayacagi yer) · z: indirme boyutu (gzip, bayt)
  iz: yilin iceriginin ozeti; ayni kaldiysa dosya yeniden yazilmaz (her yayinda yalniz degisen yil yenilenir)

Metin, ozetler/<tarih>.html dosyasinin aynisidir (satir sonu LF); UTF-8 bayt sayisi index.json'daki "boyutlar"
degerine esittir. Uygulama eksik ya da bayat gunu bundan anlar ve tek dosya olarak indirir.

Ilk satirin sonunda 0-3 bosluk olabilir: GitHub (raw) bir dosyanin metin olup olmadigina ilk 2 MB'ina bakarak karar verir;
kesim iki baytlik bir harfin ("ğ", "ı") ortasina denk gelirse dosyayi ikili sayar ve SIKISTIRMADAN gonderir. 09.12.2026'da
2014.json bu yuzden 1,1 MB yerine 5,5 MB indi (kural, depodaki buyuk dosyalarin 48 eski surumunde sinandi: 48/48).
Bosluk icerigi kaydirir, harf bolunmez.
"""
import gzip
import json
import os
import re
import zlib

KLASOR = os.path.join("mevzuat", "paket")
SURUM = 1
KESIM = 2 * 1024 * 1024  # GitHub'in metin mi diye baktigi ilk bolum (bkz. yukarida)
BASLIK =re.compile(r'"n":(\d+),"b":(\d+),"z":(\d+),"iz":"([0-9a-f]{8})"')


def _baslik(yol):
    """Var olan paketin ilk satirindaki (n, b, z, iz); paket yoksa ya da okunamazsa None."""
    try:
        with open(yol, encoding="utf-8") as f:
            m = BASLIK.search(f.readline(400))
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)) if m else None
    except (OSError, UnicodeDecodeError):
        return None


def iz(metin):
    """Bir gunun icerik izi (CRC32)."""
    return zlib.crc32(metin.encode("utf-8"))


def yaz(kok, izler, boyutlar):
    """Degisen yillarin paketlerini yazar; index.json icin {"2026": {"n", "b", "z"}} dondurur.

    [izler]: {yyyyMMdd: iz(metin)}, [boyutlar]: {yyyyMMdd: bayt}. Ikisi de index_yaz'da zaten hesaplanir; boylece
    degismeyen yillarin ozetleri ikinci kez okunmaz.
    """
    klasor = os.path.join(kok, KLASOR)
    os.makedirs(klasor, exist_ok=True)
    yillar = {}
    for t in sorted(izler, reverse=True):
        yillar.setdefault(t[:4], []).append(t)
    sonuc = {}
    for yil, gunler in yillar.items():
        yol = os.path.join(klasor, yil + ".json")
        yil_izi = "%08x" % zlib.crc32(",".join("%s:%08x" % (t, izler[t]) for t in gunler).encode("ascii"))
        toplam = sum(boyutlar[t] for t in gunler)
        var = _baslik(yol)
        if var and (var[0], var[1], var[3]) == (len(gunler), toplam, yil_izi) and _tam(yol):
            sonuc[yil] = {"n": var[0], "b": var[1], "z": var[2]}
            continue
        satirlar = []
        for t in gunler:
            with open(os.path.join(kok, "ozetler", t + ".html"), encoding="utf-8") as f:
                satirlar.append(json.dumps([t, f.read()], ensure_ascii=False, separators=(",", ":")))
        govde = ",\n".join(satirlar)
        z = len(gzip.compress(govde.encode("utf-8"), 6))
        bas = ('{"surum":%d,"yil":"%s","n":%d,"b":%d,"z":%d,"iz":"%s","g":['
               % (SURUM, yil, len(gunler), toplam, z, yil_izi)).encode("ascii")
        veri = bas + ("\n%s\n]}\n" % govde).encode("utf-8")
        bosluk = 0
        while _boler(veri, bosluk):
            bosluk += 1
        with open(yol, "wb") as f:
            f.write(bas + b" " * bosluk + veri[len(bas):])
        sonuc[yil] = {"n": len(gunler), "b": toplam, "z": z}
    for ad in os.listdir(klasor):  # gunu kalmayan yilin paketi
        if re.fullmatch(r"\d{4}\.json", ad) and ad[:4] not in yillar:
            os.remove(os.path.join(klasor, ad))
    return sonuc


def _boler(veri, kayma=0):
    """[veri]'nin basina [kayma] bosluk eklense KESIM'inci bayt bir harfin ortasina denk gelir mi."""
    return len(veri) > KESIM and (veri[KESIM - kayma] & 0xC0) == 0x80


def _tam(yol):
    """Paket yarim kalmamis mi (son satir kapanis) ve GitHub onu metin sayar mi. Es zamanli gonderimlerin birlestirmesi
    dosyayi bozmus olabilir."""
    with open(yol, "rb") as f:
        bas = f.read(KESIM + 4096).replace(b"\r\n", b"\n")
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - 8))
        return f.read().replace(b"\r\n", b"\n").endswith(b"\n]}\n") and not _boler(bas)
