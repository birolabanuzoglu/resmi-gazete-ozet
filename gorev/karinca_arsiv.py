import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
import requests

import tamamla  # yalniz eksik parcayi tamamlar (ayni klasorde)

KOK = Path(__file__).resolve().parent.parent
TALIMAT_YOLU = KOK / "gorev" / "TALIMAT.md"
OZETLER_DIZINI = KOK / "ozetler"
KARINCA_API_BASE = "https://api.karincalabs.com"
KARINCA_MODELLER = [
    "claude-sonnet-4-6",
    "claude-opus-5-5",
    "claude-sonnet-5",
    "claude-opus-4-7",
]
DEVRE_DISI_MODELLER: set[str] = set()


class BakiyeVeyaLisansHatasi(Exception):
    pass


class GunlukLimitDolduHatasi(Exception):
    pass


class GeciciApiHatasi(Exception):
    pass


class AnahtarGecersizHatasi(Exception):
    pass


def calistir(komut: list[str]) -> tuple[int, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    sonuc = subprocess.run(
        komut,
        cwd=KOK,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    cikti = (sonuc.stdout + "\n" + sonuc.stderr).strip()
    return sonuc.returncode, cikti


def html_temizle(metin: str) -> str:
    metin = re.sub(r"<think>.*?</think>", "", metin, flags=re.DOTALL).strip()
    metin = re.sub(r"^```(?:html)?\s*", "", metin, flags=re.IGNORECASE)
    metin = re.sub(r"\s*```$", "", metin)
    return metin.strip() + "\n"


def ham_html_ayikla(metin: str) -> str:
    metin = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", metin, flags=re.DOTALL | re.IGNORECASE)
    metin = re.sub(r"<[^>]+>", " ", metin)
    metin = re.sub(r"[ \t]+", " ", metin)
    metin = re.sub(r"\n\s*\n+", "\n", metin)
    return metin.strip()


def belge_sirasi(p):
    """27.11.2026: once fihrist (madde basliklari hep modele gitsin), sonra maddeler numara sirasiyla
    (-2, -10'dan once), en sonda ilanlar. Eskiden ada gore siralaniyordu: fihrist sona dusup sinirda
    kesiliyor, basliklar "Madde 1" diye kaliyordu."""
    ad = p.name.lower()
    if ad.startswith("fihrist"):
        return (0, ad, [])
    return (2 if "ilan" in ad else 1, "", [int(x) for x in re.findall(r"\d+", ad)])


def adil_pay(uzunluklar, butce):
    """Butce asilirsa her belge ortak bir esige kadar alinir (kisa belgeler tam, uzunlar kirpilir);
    boylece sondaki belgeler hic gitmemezlik etmez, her maddenin en azindan basi modele ulasir."""
    if sum(uzunluklar) <= butce:
        return list(uzunluklar)
    alt, ust = 0, max(uzunluklar)
    while alt < ust:
        orta = (alt + ust + 1) // 2
        if sum(min(u, orta) for u in uzunluklar) <= butce:
            alt = orta
        else:
            ust = orta - 1
    return [min(u, alt) for u in uzunluklar]


def metin_icerigi_hazirla(klasor: Path, tarih: str, talimat: str, maks_karakter: int = 85000) -> str:
    bolumler = [
        f"Aşağıdaki biçim ve üslup talimatlarına eksiksiz uyarak {tarih} tarihli T.C. Resmî Gazete "
        f"arşiv özetini HTML biçiminde üret.\n\n"
        f"ZORUNLU BİÇİM KURALI: Ana başlıktan (<h1>) hemen sonra mutlaka "
        f"'<p><b>Kapsam:</b> Arşiv özeti – ...</p>' satırını ekle (kısa çizgi '–' karakteri birebir kullanılmalıdır).\n"
        f"ÖNEMLİ UYARI: TALIMAT.md içindeki tarih, sayı ve madde örnekleri YALNIZCA HTML yapısını "
        f"göstermek içindir. O örnek metinleri ASLA kopyalama; içeriği yalnızca aşağıda verilen "
        f"{tarih} tarihli gerçek Resmî Gazete belgelerinden oluştur.\n\n"
        f"OKUNAMAYAN MADDE KURALI: Fihristteki her maddeyi yaz. 'incelenemedi', 'okunamadı', 'ulaşılamadı' gibi ifadeleri YALNIZCA aşağıda o maddenin metni HİÇ verilmediyse kullan: o zaman başlığı fihristten AYNEN yaz (asla 'Madde 1' gibi yazma), kurumunu ve türünü başlıktan çıkar, başlıktan anlaşılanı tek cümleyle ver ve 'Tam metin bu özette incelenemedi; ayrıntı için resmî metne bakın.' ekle. Maddenin metni verildiyse (kısaltılmış, [OCR ile okundu] işaretli ya da tablo/liste olsa bile) bu ifadeleri yazma; verilen kısma dayanarak özetle. Metnin yalnızca başı verildiyse (kısaltıldı işareti) özetin sonuna yalnızca 'Özet metnin ilk bölümüne dayanır.' ekle. Liste, cetvel ve tablo niteliğindeki belgelerde (yatırım teşvik belgeleri listesi, kadro cetveli, tarife, ek liste gibi) listenin ne olduğunu, hangi dönemi ve kimleri kapsadığını, okunabiliyorsa kaç kayıt içerdiğini yaz; satırları tek tek aktarmaman 'incelenemedi' gerektirmez. Karşılaştırma tablosunda eski hâl verilmediyse hücreye yalnızca 'Önceki metne ulaşılamadı' yaz; bunu açıklayan ayrı bir cümle kurma. [OCR ile okundu] işaretli metinde ad ve sayıları dikkatle aktar; OCR hatası olabilir diye 'incelenemedi' ekleme. Atama kararlarında [OCR ile okundu] metnindeki görev ve adları Atamalar tablosuna aktar; harfleri seçilemeyen adı tahmin etme, o satıra 'okunamadı' yaz; Atamalar bölümünün ilk paragrafına 'Kararların metni görüntüden (OCR) okunmuştur; adlarda okuma hatası olabilir.' cümlesini ekle.\n\n"
        f"=== gorev/TALIMAT.md ===\n{talimat}\n=== TALİMAT SONU ===\n\n"
        f"=== {tarih} TARİHLİ GERÇEK RESMÎ GAZETE BELGELERİ ==="
    ]

    tum_dosyalar = sorted(p for p in klasor.rglob("*") if p.is_file())
    if not tum_dosyalar:
        raise RuntimeError(f"İndirilen klasör boş: {klasor}")

    duz_metinler = [p for p in tum_dosyalar if p.suffix.lower() in {".txt", ".md"}]
    secilen_dosyalar = duz_metinler if duz_metinler else [
        p for p in tum_dosyalar if p.suffix.lower() in {".html", ".htm", ".json", ".xml"}
    ]

    secilen_dosyalar.sort(key=belge_sirasi)

    metinler = []
    for dosya in secilen_dosyalar:
        metin = dosya.read_text(encoding="utf-8", errors="replace")
        if dosya.suffix.lower() in {".html", ".htm"}:
            metin = ham_html_ayikla(metin)
        if metin.strip():
            metinler.append((dosya.relative_to(klasor), metin))
    butce = max(0, maks_karakter - len(bolumler[0]) - 90 * len(metinler))  # 90: DOSYA basligi ve isaret payi
    paylar = adil_pay([len(m) for _, m in metinler], butce)
    for (goreli, metin), pay in zip(metinler, paylar):
        if pay <= 0:
            continue
        if pay < len(metin):
            metin = metin[:pay] + "\n[Dakikalık token sınırı nedeniyle kısaltıldı]"
        bolumler.append(f"\n--- DOSYA: {goreli} ---\n{metin}\n")

    return "\n".join(bolumler)


def karinca_cagir(karinca_key: str, sistem: str, mesajlar: list[dict]) -> str:
    basliklar = {
        "x-api-key": karinca_key,
        "Authorization": f"Bearer {karinca_key}",
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }

    son_hata = ""
    for model in KARINCA_MODELLER:
        if model in DEVRE_DISI_MODELLER:
            continue

        govde = {
            "model": model,
            "system": sistem,
            "messages": mesajlar,
            "max_tokens": 32000,
            "temperature": 0.15,
            "stream": True,
        }

        try:
            yanit = requests.post(
                f"{KARINCA_API_BASE}/v1/messages",
                headers=basliklar,
                json=govde,
                timeout=(30, 420),  # 24 Kasim: 180 sn'de cok sayida ReadTimeout (ilk bayt gec geliyor)
                stream=True,
            )
        except requests.exceptions.RequestException as exc:
            raise GeciciApiHatasi(f"{model} bağlantı gecikmesi ({exc.__class__.__name__})")

        if yanit.status_code == 401:
            govde_401 = " ".join(yanit.text.split())[:200]
            yanit.close()
            raise AnahtarGecersizHatasi(f"Karınca Labs API anahtarı geçersiz ya da eksik (401): {govde_401}")

        if yanit.status_code == 402:
            yanit.close()
            raise BakiyeVeyaLisansHatasi("Karınca Labs paket bakiyesi tükendi (402).")

        if yanit.status_code == 403:
            hata_metni = yanit.text
            yanit.close()
            if any(k in hata_metni for k in ("LICENSE_", "UNAUTHORIZED")):
                raise BakiyeVeyaLisansHatasi(f"Karınca Labs lisans/yetki durdu: {hata_metni[:180]}")
            print(f"  -> {model} bu pakette açık değil, yedek modele geçiliyor...")
            DEVRE_DISI_MODELLER.add(model)
            son_hata = f"{model} kapalı (403)"
            continue

        if yanit.status_code == 400:
            hata_metni = yanit.text
            yanit.close()
            if "MODEL_NOT_AVAILABLE" in hata_metni or "model" in hata_metni.lower():
                print(f"  -> {model} bulunamadı, yedek modele geçiliyor...")
                DEVRE_DISI_MODELLER.add(model)
                son_hata = f"{model} bulunamadı (400)"
                continue
            son_hata = f"{model} HTTP 400: {hata_metni[:250]}"
            break

        if yanit.status_code == 429:
            detay = " ".join(yanit.text.split())[:260]
            retry_after = yanit.headers.get("Retry-After", "")
            yanit.close()
            if "Daily message limit" in detay or "midnight" in detay.lower():
                raise GunlukLimitDolduHatasi(
                    f"Karınca Labs günlük 1250 mesaj limiti doldu (gece 00:00'da sıfırlanır): {detay}"
                )
            ek = f" (Retry-After={retry_after})" if retry_after else ""
            raise GeciciApiHatasi(f"{model} hız sınırı (429){ek}: {detay}")

        if yanit.status_code >= 500:
            kod = yanit.status_code
            yanit.close()
            raise GeciciApiHatasi(f"{model} sunucu yoğunluğu ({kod})")

        if not yanit.ok:
            son_hata = f"{model} HTTP {yanit.status_code}: {yanit.text[:300]}"
            yanit.close()
            break

        parcalar: list[str] = []
        try:
            # Akis 'text/event-stream' olarak karakter kumesiz gelirse requests ISO-8859-1 sayar ve Turkce
            # harfler bozulur (24 Kasim: Karinca'nin butun ciktilari denetimden gecemedi); UTF-8 zorlanir.
            akis_basi = time.monotonic()
            yanit.encoding = "utf-8"
            for satir in yanit.iter_lines(decode_unicode=True):
                if time.monotonic() - akis_basi > 720:  # takili akis turu 55 dk zaman asimina kadar tutmasin
                    raise GeciciApiHatasi(f"{model} akis 12 dakikayi asti")
                if not satir or not satir.startswith("data:"):
                    continue
                veri_str = satir[5:].strip()
                if veri_str == "[DONE]":
                    break
                try:
                    olay = json.loads(veri_str)
                except json.JSONDecodeError:
                    continue

                olay_tipi = olay.get("type", "")
                if olay_tipi == "content_block_delta":
                    delta = olay.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        parcalar.append(delta["text"])
                elif olay_tipi == "message_stop":
                    break
                elif "choices" in olay:
                    secenekler = olay.get("choices") or []
                    if secenekler:
                        parca = (secenekler[0].get("delta") or {}).get("content")
                        if parca:
                            parcalar.append(parca)
        except requests.exceptions.RequestException as exc:
            raise GeciciApiHatasi(f"{model} akış kesintisi ({exc.__class__.__name__})")
        finally:
            yanit.close()

        temiz = html_temizle("".join(parcalar))
        if temiz.strip():
            print(f"  -> Kullanılan model: Karınca Labs / {model}")
            return temiz

        son_hata = f"{model} boş yanıt döndürdü"

    raise RuntimeError(f"Karınca Labs yanıt üretemedi: {son_hata}")


def anahtar_dene(karinca_key: str) -> None:
    """Bir tokenlik istekle anahtarin gecerli oldugunu dogrular; gecersizse tur hic gun secmeden biter.

    24 Kasim gecesi gecersiz bir anahtarla baslayan 5 paralel tur, her gunu (indirmeden sonra HTTP 401 alip)
    sonraki gune gecerek 34 gunun deneme hakkini yakmisti.
    """
    basliklar = {
        "x-api-key": karinca_key,
        "Authorization": f"Bearer {karinca_key}",
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    govde = {"model": KARINCA_MODELLER[0], "max_tokens": 1, "messages": [{"role": "user", "content": "ok"}]}
    try:
        r = requests.post(f"{KARINCA_API_BASE}/v1/messages", headers=basliklar, json=govde, timeout=(20, 45))
    except requests.exceptions.RequestException:
        return  # ag sorunu: dogrulanamadi, tur normal akisla devam eder
    metin = " ".join(r.text.split())[:200]
    if r.status_code == 401 or (r.status_code == 403 and "UNAUTHORIZED" in r.text):
        raise AnahtarGecersizHatasi(f"Karınca Labs API anahtarı geçersiz ya da eksik ({r.status_code}): {metin}")
    if r.status_code == 402:
        raise BakiyeVeyaLisansHatasi("Karınca Labs paket bakiyesi tükendi (402).")
    if r.status_code == 429 and ("Daily message limit" in r.text or "midnight" in r.text.lower()):
        raise GunlukLimitDolduHatasi(f"Karınca Labs günlük mesaj limiti doldu: {metin}")


def isaret_satiri(cikti: str) -> str:
    """arsiv.py sonraki ciktisinda ARSIV_TARIHI / ARSIV_BITTI satirini bulur.

    Paralel turlarda deneme kaydinin gonderimi yeniden denenince git'in mesajlari ("Current branch main
    is up to date." gibi) bu satirin onune karisabilir; yalnizca ilk satira bakmak turu oldururdu.
    """
    satirlar = (cikti or "").splitlines()
    for s in satirlar:
        s = s.strip()
        if s.startswith("ARSIV_TARIHI ") or s.startswith("GUNLUK_BEKLENIYOR") or s == "ARSIV_BITTI":
            return s
    return satirlar[0].strip() if satirlar else ""


def duzeltme_secimi(cikti: str) -> bool:
    """02.12.2026: arsiv.py sonraki ciktisinda DUZELTME satiri varsa gun "Metni incelenemedi" duzeltmesi icin
    secilmistir: ozeti zaten vardir; bastan yazilmaz, yalniz eksik parcasi tamamlanir (gorev/tamamla.py)."""
    return any(s.strip().startswith("DUZELTME") for s in (cikti or "").splitlines())


def geri_al(hedef_html: Path, eski_ozet) -> None:
    """Basarisiz denemeden sonra: duzeltmede eski ozet geri yazilir (silinmez), yeni gunde yarim dosya silinir."""
    if eski_ozet is not None:
        hedef_html.write_bytes(eski_ozet)
    elif hedef_html.exists():
        hedef_html.unlink()



# 05.12.2026: "30479 sayili" metnin herhangi bir yerinde geciyorsa sablon kopyasi sayiliyordu. Oysa 15/7/2018 tarihli
# ve 30479 sayili Resmi Gazete'de yayimlanan 4 sayili Cumhurbaskanligi Kararnamesi'ne yonetmelik girisleri cok sik
# atif yapar; genis girdiyle bu atiflar ozete girince gunler bos yere iptal ediliyordu. Artik yalniz <h1>'e bakilir:
# baslikta talimat orneklerinin sayilari (eski 30479, yeni 33427/33428) baska bir gunde geciyorsa kopyadir.
SABLON_SAYILARI = {"30479": "20180715", "33427": "20261111", "33428": "20261112"}


def sablon_kopyasi(tarih, html_icerik):
    m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", html_icerik or "")
    baslik = m.group(1) if m else ""
    return any(sayi in baslik and tarih != gun for sayi, gun in SABLON_SAYILARI.items())

def main() -> int:
    karinca_key = os.environ.get("KARINCA_API_KEY", "").strip()
    if not karinca_key:
        print("HATA: KARINCA_API_KEY tanımlı değil.", file=sys.stderr)
        return 1

    hedef_adet = int(os.environ.get("GUN_SAYISI", "35"))
    talimat = TALIMAT_YOLU.read_text(encoding="utf-8")
    OZETLER_DIZINI.mkdir(parents=True, exist_ok=True)

    try:
        anahtar_dene(karinca_key)
    except AnahtarGecersizHatasi as exc:
        print(f"HATA: {exc}\nGitHub > Settings > Secrets and variables > Actions > KARINCA_API_KEY değerini kontrol edin.",
              file=sys.stderr)
        return 1
    except (BakiyeVeyaLisansHatasi, GunlukLimitDolduHatasi) as exc:
        print(f"\nBilgi: {exc}")
        return 0

    sistem = (
        "Sen T.C. Resmî Gazete arşiv özetleyicisisin. "
        "Yalnızca verilen o günün belgelerindeki gerçek maddeleri özetle. "
        "Ana başlıktan hemen sonra mutlaka '<p><b>Kapsam:</b> Arşiv özeti – ...</p>' satırını yaz. "
        "TALIMAT.md içindeki şablon örneklerini asla kopyalama. "
        "Sonraki yıllardaki değişiklikleri veya iptalleri hafızandan ekleme. "
        "Yanıt olarak yalnızca saf HTML döndür; açıklama veya ```html etiketi yazma."
    )

    def parca_cagir(sis, ist):
        return karinca_cagir(karinca_key, sis, [{"role": "user", "content": ist}])

    tamamlanan = 0
    beklenmeyen = 0
    indirme_hatasi = 0
    ust_uste_hata = 0
    baslangic = time.monotonic()
    while tamamlanan < hedef_adet:
        if ust_uste_hata >= 6:
            # Eyleme donusturulemeyen durum (cogu kez taranmis PDF'li zor gunler): kirmizi hata + e-posta yerine
            # basarili cikis; anahtar sorunu ayri ele alinir (anahtar_dene / 401 -> cikis 1).
            print("Bilgi: art arda 6 başarısız deneme; tur çağrı harcamamak için bitiriliyor (neden yukarıda). Sonraki tur yeniden dener.")
            return 0
        if time.monotonic() - baslangic > 38 * 60:
            print("Tur zaman butcesi (38 dk) doldu; sonraki saatlik tur devam edecek.")
            break
        calistir(["git", "pull", "--rebase", "origin", "main"])
        _, cikti = calistir([sys.executable, "gorev/arsiv.py", "sonraki", "--parca"])
        ilk_satir = isaret_satiri(cikti)
        print(f"\n[arsiv.py] {ilk_satir}")

        if ilk_satir in {"GUNLUK_BEKLENIYOR", "ARSIV_BITTI"}:
            print("İşlenecek gün kalmadı, tüm arşiv tamamlandı!")
            break

        if not ilk_satir.startswith("ARSIV_TARIHI "):
            print(f"Beklenmeyen çıktı:\n{cikti}", file=sys.stderr)
            beklenmeyen += 1
            if beklenmeyen >= 5:
                return 1
            time.sleep(10)
            continue
        beklenmeyen = 0

        tarih = ilk_satir.split()[1]
        hedef_html = OZETLER_DIZINI / f"{tarih}.html"
        duzeltme_kipi = duzeltme_secimi(cikti)
        eski_ozet = hedef_html.read_bytes() if duzeltme_kipi and hedef_html.exists() else None
        if hedef_html.exists() and not duzeltme_kipi:
            print(f"[{tarih}] Zaten oluşturulmuş, atlanıyor.")
            continue

        _, indir_cikti = calistir([sys.executable, "gorev/indir.py", tarih, "--arsiv"])
        indir_ilk = indir_cikti.splitlines()[0].strip() if indir_cikti else ""
        print(f"[indir.py {tarih}] {indir_ilk}")

        if indir_ilk.startswith("ZATEN_VAR"):  # 11.12.2026: cikti "ZATEN_VAR <tarih>" bicimindedir
            continue
        if indir_ilk == "YAYINLANMADI":
            calistir([sys.executable, "gorev/arsiv.py", "hata", tarih, "sayı bulunamadı"])
            continue
        if indir_ilk.startswith("AG_HATASI") or not indir_ilk.startswith("HAZIR "):
            print(f"İndirme sorunu (gün sonra yeniden denenecek):\n{indir_cikti}", file=sys.stderr)
            indirme_hatasi += 1
            if indirme_hatasi >= 4:
                print("Bilgi: resmigazete.gov.tr art arda 4 kez yanıt vermedi; tur bitiriliyor, sonraki tur devam eder.")
                return 0
            time.sleep(20)
            continue
        indirme_hatasi = 0

        klasor = Path(indir_ilk.split(" ", 1)[1].strip())
        if not klasor.is_absolute():
            klasor = KOK / klasor

        gun_basarili = False
        for boyut in (85000, 70000, 55000):  # 27.11.2026: 35000'de TALIMAT tek basina siniri asiyor, belge gitmiyordu
            try:
                # 08.12.2026 (patronun istegi): var olan ozet bastan yazilmaz; yalniz eksik parcasi (atama satirlari, okunamamis
                # maddeler) tamamlanir. Sonuc alinamazsa eski ozet oldugu gibi kalir.
                if eski_ozet is not None:
                    eski_metin = eski_ozet.decode("utf-8", "replace").replace("\r\n", "\n")
                    kesinti = None
                    try:
                        yeni_metin = tamamla.eksikleri_tamamla(
                            tarih, eski_metin, parca_cagir)
                    except Exception as exc:
                        # 09.12.2026: hata onceki cagrilarla eklenip denetimden gecmis parcalardan sonra geldiyse once o
                        # kisim yayimlanir, sonra hata asagida her zamanki gibi ele alinir (evren_arsiv.py ile ayni).
                        yeni_metin, kesinti = tamamla.kismi_metin(exc), exc
                        if yeni_metin is None:
                            raise
                        print(f"[{tarih}] tamamlama yarıda kaldı; o ana kadar eklenen kısım yayımlanıyor")
                    if yeni_metin == eski_metin:
                        geri_al(hedef_html, eski_ozet)
                        print(f"[{tarih}] eksik parça tamamlanamadı; özet olduğu gibi kaldı")
                        gun_basarili = True
                        break
                    if tamamla.baskasi_yazdi(tarih, eski_ozet):
                        geri_al(hedef_html, eski_ozet)
                        print(f"[{tarih}] bu sırada başka bir tur güncelledi; atlandı")
                        gun_basarili = True
                        break
                    yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
                    print(f"[yayinla.py {tarih}] kod={yayin_kod}\n{yayin_cikti}")
                    if yayin_kod != 0:
                        return 1
                    tamamlanan += 1
                    print(f"Bu turda tamamlanan: {tamamlanan}/{hedef_adet} (yalnız eksik parça)")
                    if kesinti is not None:
                        eski_ozet = hedef_html.read_bytes()  # yayimlanan hal: asagidaki geri_al bunu yazar, yayin bozulmaz
                        raise kesinti
                    gun_basarili = True
                    break
                if tamamla.baskasi_yazdi(tarih, None):
                    print(f"[{tarih}] başka bir tur zaten yayımladı; atlandı")
                    gun_basarili = True
                    break

                kullanici_metni = metin_icerigi_hazirla(klasor, tarih, talimat, maks_karakter=boyut)
                mesajlar = [{"role": "user", "content": kullanici_metni}]
                html_icerik = karinca_cagir(karinca_key, sistem, mesajlar)

                if sablon_kopyasi(tarih, html_icerik):
                    raise RuntimeError("Model şablon örneğini kopyaladı, iptal edildi.")

                hedef_html.write_text(html_icerik, encoding="utf-8")
                _, denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
                print(f"[denetle.py {tarih}]\n{denetim}")

                duzeltme = 0
                # Ilk duzeltme HATA ya da UYARI icin; sonraki duzeltmeler (toplam en cok 3 tur) yalnizca HATA icin.
                while duzeltme < 3 and ("DENETIM_HATA" in denetim or (duzeltme == 0 and "UYARI" in denetim)):
                    time.sleep(15)
                    mesajlar.append({"role": "assistant", "content": html_icerik})
                    mesajlar.append(
                        {
                            "role": "user",
                            "content": (
                                f"Ürettiğin HTML şu denetim uyarılarını verdi:\n{denetim}\n\n"
                                "Yalnızca verilen kaynak belgelere sadık kalarak hataları düzelt "
                                "ve tam HTML çıktısını yeniden ver."
                            ),
                        }
                    )
                    html_icerik = karinca_cagir(karinca_key, sistem, mesajlar)
                    hedef_html.write_text(html_icerik, encoding="utf-8")
                    _, denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
                    duzeltme += 1
                    print(f"[denetle.py {duzeltme + 1}. tur {tarih}]\n{denetim}")

                if "DENETIM_TAMAM" not in denetim:
                    geri_al(hedef_html, eski_ozet)
                    hata_satiri = next((s for s in denetim.splitlines() if "HATA" in s), "denetim hatası")
                    print(f"[{tarih}] denetim gecmedi ({hata_satiri[:80]}): gun isaretlenmedi, sonraki turda yeniden denenecek")
                    ust_uste_hata += 1
                    gun_basarili = True
                    break

                if tamamla.baskasi_yazdi(tarih, None):
                    hedef_html.unlink(missing_ok=True)
                    print(f"[{tarih}] bu sırada başka bir tur yayımladı; ikinci kez yayımlanmadı")
                    gun_basarili = True
                    break
                calistir(["git", "pull", "--rebase", "origin", "main"])
                yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
                if yayin_kod != 0:
                    calistir(["git", "pull", "--rebase", "origin", "main"])
                    yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
                print(f"[yayinla.py {tarih}] kod={yayin_kod}\n{yayin_cikti}")
                if yayin_kod != 0:
                    return 1

                tamamlanan += 1
                ust_uste_hata = 0
                print(f"Bu turda tamamlanan: {tamamlanan}/{hedef_adet}")
                gun_basarili = True
                if tamamlanan < hedef_adet:
                    time.sleep(15)
                break

            except AnahtarGecersizHatasi as exc:
                geri_al(hedef_html, eski_ozet)
                print(f"[{tarih}] HATA: {exc}", file=sys.stderr)
                return 1
            except (BakiyeVeyaLisansHatasi, GunlukLimitDolduHatasi) as exc:
                geri_al(hedef_html, eski_ozet)
                print(f"\nBilgi: {exc}")
                return 0
            except GeciciApiHatasi as exc:
                geri_al(hedef_html, eski_ozet)
                print(f"[{tarih}] Geçici sınır (boyut={boyut}), 65 sn beklenip aynı gün tekrar denenecek:\n  {exc}")
                time.sleep(65)
            except Exception as exc:
                geri_al(hedef_html, eski_ozet)
                print(f"[{tarih}] Hata: {exc}", file=sys.stderr)
                print(f"[{tarih}] gecici hata: gun isaretlenmedi, sonraki turda yeniden denenecek (en cok 5 deneme)")
                ust_uste_hata += 1
                gun_basarili = True
                break

        if not gun_basarili:
            print(f"[{tarih}] 3 denemede de hız sınırına takıldı, daha sonra tekrar denenecek.")
            time.sleep(30)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
