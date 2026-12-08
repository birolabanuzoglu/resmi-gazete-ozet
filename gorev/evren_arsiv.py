from datetime import date
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
import html as _html
import requests

KOK = Path(__file__).resolve().parent.parent
TALIMAT_YOLU = KOK / "gorev" / "TALIMAT.md"
OZETLER_DIZINI = KOK / "ozetler"
EVREN_API_BASE = "https://evren-llmapi.ssyz.org.tr/v1"
EVREN_MODELLER = ["deepseek-v4.1-flash", "qwen3.8-flash-next", "gemma-4-31b"]
YOGUN_MODELLER: set[str] = set()
SARTLAR_ONAYLANDI = False
# 03.12.2026: Birden cok Evren hesabi (EVREN_API_KEY, EVREN_API_KEY_2, _3 ...). Her calisma farkli bir
# anahtarla baslar (GITHUB_RUN_NUMBER'a gore), boylece paralel turlar hesaplara dagilir. Bir anahtarin gunluk
# kotasi ya da kredisi bitince (ya da anahtar gecersizse) o calismada birakilir, siradakine gecilir.
ANAHTARLAR: list[str] = []
TUKENEN_ANAHTARLAR: set[str] = set()
AKTIF_INDEKS = [0]
KREDI_IZI = re.compile(r"credit|kredi|balance|bakiye|insufficient", re.I)


def anahtarlari_topla(ortam, ana: str) -> list[str]:
    """Ana anahtar + EVREN_API_KEY_<n> (n sirayla) anahtarlari; bos ve yinelenenler atlanir."""
    ek = []
    for ad, deger in ortam.items():
        m = re.fullmatch(r"EVREN_API_KEY_(\d+)", ad)
        if m and (deger or "").strip():
            ek.append((int(m.group(1)), deger.strip()))
    sonuc = [ana]
    for _, deger in sorted(ek):
        if deger not in sonuc:
            sonuc.append(deger)
    return sonuc


def aktif_anahtar(varsayilan: str) -> str:
    return ANAHTARLAR[AKTIF_INDEKS[0]] if ANAHTARLAR else varsayilan


def anahtar_degistir(kullanilan: str) -> str | None:
    """Anahtari bu calismada tukenmis sayar ve sirada kalan anahtari secer; kalmadiysa None doner."""
    TUKENEN_ANAHTARLAR.add(kullanilan)
    n = len(ANAHTARLAR)
    for adim in range(1, n + 1):
        aday = (AKTIF_INDEKS[0] + adim) % n
        if ANAHTARLAR[aday] not in TUKENEN_ANAHTARLAR:
            AKTIF_INDEKS[0] = aday
            return ANAHTARLAR[aday]
    return None


class GunlukKotaDolduHatasi(Exception):
    pass


class AkisZamanAsimi(Exception):
    pass


AKIS_SINIRI = 1080  # sn; 05.12.2026 aksam: 12 -> 18 dk (uzun atama tablolu gunler yavas yaziliyor)
AKIS_ILERLEDI = 8000  # bu kadar karakter geldiyse akis takili degil, yavastir


class GeciciApiHatasi(Exception):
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


def evren_sartlari_onayla(evren_key: str) -> None:
    global SARTLAR_ONAYLANDI
    if SARTLAR_ONAYLANDI:
        return
    basliklar = {"X-API-Key": evren_key, "Content-Type": "application/json"}
    try:
        r = requests.get(f"{EVREN_API_BASE}/terms/status", headers=basliklar, timeout=20)
        if r.ok:
            veri = r.json()
            if not veri.get("accepted", True):
                surum = veri.get("current_version", 1)
                requests.post(
                    f"{EVREN_API_BASE}/terms/accept",
                    headers=basliklar,
                    json={"version": surum},
                    timeout=20,
                )
                print(f"[Evren] Kullanım şartları onaylandı (sürüm {surum}).")
        SARTLAR_ONAYLANDI = True
    except Exception as exc:
        print(f"[Evren] Şart kontrol uyarısı: {exc}")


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
            metin = metin[:pay] + "\n[Uzunluk sınırı nedeniyle kısaltıldı]"
        bolumler.append(f"\n--- DOSYA: {goreli} ---\n{metin}\n")

    return "\n".join(bolumler)


def evren_cagir(evren_key: str, mesajlar: list[dict]) -> str:
    evren_key = aktif_anahtar(evren_key)
    evren_sartlari_onayla(evren_key)

    basliklar = {
        "Authorization": f"Bearer {evren_key}",
        "X-API-Key": evren_key,
        "Content-Type": "application/json",
    }

    son_hata = ""
    for model in EVREN_MODELLER:
        if model in YOGUN_MODELLER and len(EVREN_MODELLER) > len(YOGUN_MODELLER):
            continue

        govde = {
            "model": model,
            "messages": mesajlar,
            "temperature": 0.15,
            "max_tokens": 16384,  # 05.12.2026: 10240 -> 16384; genis girdide uzun gunler yarim kalmasin
            "reasoning_effort": "low",
            "stream": True,
        }

        for deneme in range(2):
            try:
                yanit = requests.post(
                    f"{EVREN_API_BASE}/chat/completions",
                    headers=basliklar,
                    json=govde,
                    timeout=(25, 180),  # 05.12.2026: 95 -> 180 sn; genis girdide ilk parca gec gelebilir
                    stream=True,
                )
            except requests.exceptions.RequestException as exc:
                son_hata = f"{model} gecikme ({exc.__class__.__name__})"
                print(f"  -> {model} yanıtı gecikti, sıradaki hızlı modele geçiliyor...")
                YOGUN_MODELLER.add(model)
                break

            if yanit.status_code == 400 and "reasoning_effort" in govde:
                yanit.close()
                govde.pop("reasoning_effort", None)
                continue

            if yanit.status_code == 403 and "terms_not_accepted" in yanit.text:
                yanit.close()
                global SARTLAR_ONAYLANDI
                SARTLAR_ONAYLANDI = False
                evren_sartlari_onayla(evren_key)
                continue

            if yanit.status_code == 429:
                hata_metni = yanit.text
                yanit.close()
                if "daily_token_limit_exceeded" in hata_metni:
                    yeni = anahtar_degistir(evren_key)
                    if yeni:
                        evren_key = yeni
                        basliklar["Authorization"] = f"Bearer {evren_key}"
                        basliklar["X-API-Key"] = evren_key
                        SARTLAR_ONAYLANDI = False
                        evren_sartlari_onayla(evren_key)
                        print(f"  -> Bir hesabın günlük kotası doldu, sıradaki hesaba geçildi (kalan hesap: "
                              f"{len(ANAHTARLAR) - len(TUKENEN_ANAHTARLAR)}).")
                        continue
                    raise GunlukKotaDolduHatasi("Evren günlük token kotası tüm hesaplarda doldu.")
                bekle = int(yanit.headers.get("Retry-After", "30"))
                bekle = min(max(bekle, 15), 45)
                print(f"  -> {model} hız sınırı (429), {bekle} sn bekleniyor...")
                time.sleep(bekle)
                continue

            # Kredisi biten (402, ya da 403'te kredi/bakiye ifadesi) ya da gecersiz (401) anahtar bu calismada
            # birakilir; bu yuzden gun "deneme siniri"na bos yere yaklasmaz.
            if yanit.status_code in (401, 402) or (yanit.status_code == 403 and KREDI_IZI.search(yanit.text or "")):
                kod, govde_metni = yanit.status_code, (yanit.text or "")[:200]
                yanit.close()
                yeni = anahtar_degistir(evren_key)
                print(f"  -> Hesap kullanılamıyor (HTTP {kod}: {govde_metni}); bırakıldı.")
                if yeni:
                    evren_key = yeni
                    basliklar["Authorization"] = f"Bearer {evren_key}"
                    basliklar["X-API-Key"] = evren_key
                    SARTLAR_ONAYLANDI = False
                    evren_sartlari_onayla(evren_key)
                    continue
                raise GunlukKotaDolduHatasi("Evren hesaplarının kredisi ya da günlük kotası bitti.")

            if yanit.status_code >= 500:
                kod = yanit.status_code
                yanit.close()
                son_hata = f"{model} yoğun ({kod})"
                print(f"  -> {model} yoğun ({kod}), sıradaki modele geçiliyor...")
                YOGUN_MODELLER.add(model)
                break

            if not yanit.ok:
                son_hata = f"{model} HTTP {yanit.status_code}: {yanit.text[:250]}"
                yanit.close()
                # 05.12.2026: sessiz gecilmesin (baglam siniri gibi hatalar gunlukte gorunsun)
                print(f"  -> {son_hata[:300]}; sıradaki modele geçiliyor...")
                break

            parcalar: list[str] = []
            bitis = ""
            kalan_kota = yanit.headers.get("x-evren-daily-remaining-tokens", "")
            try:
                # Akis 'text/event-stream' olarak karakter kumesiz gelirse requests ISO-8859-1 sayar ve Turkce
                # harfler bozulur (24 Kasim: Karinca'nin butun ciktilari denetimden gecemedi); UTF-8 zorlanir.
                akis_basi = time.monotonic()
                yanit.encoding = "utf-8"
                for satir in yanit.iter_lines(decode_unicode=True):
                    if time.monotonic() - akis_basi > AKIS_SINIRI:  # takili akis turu zaman asimina kadar tutmasin
                        alinan = sum(len(p) for p in parcalar)
                        raise AkisZamanAsimi(f"{model} akis {AKIS_SINIRI // 60} dakikayi asti ({alinan} karakter alindi)", alinan)
                    if not satir or not satir.startswith("data:"):
                        continue
                    veri_str = satir[5:].strip()
                    if veri_str == "[DONE]":
                        break
                    try:
                        olay = json.loads(veri_str)
                    except json.JSONDecodeError:
                        continue
                    secenekler = olay.get("choices", [])
                    if not secenekler:
                        continue
                    secim = secenekler[0]
                    if secim.get("finish_reason"):
                        bitis = secim["finish_reason"]
                    delta = secim.get("delta") or {}
                    parca = delta.get("content")
                    if parca:
                        parcalar.append(parca)
            except AkisZamanAsimi as exc:
                son_hata = str(exc.args[0])
                YOGUN_MODELLER.add(model)
                if exc.args[1] >= AKIS_ILERLEDI:
                    # 05.12.2026 aksam: akis ilerliyordu (yavas ama calisiyor); siradaki model de ayni uzun ciktiyi
                    # yazacagi icin genelde o da asiyor (gunlukte 56 asimin cogu cift). Gun sonraki tura birakilir.
                    print(f"  -> {son_hata}; çıktı uzun/yavaş, gün sonraki tura bırakılıyor.")
                    raise GeciciApiHatasi(son_hata)
                print(f"  -> {son_hata}; sıradaki modele geçiliyor...")
                break
            except requests.exceptions.RequestException as exc:
                son_hata = f"{model} akış kesintisi ({exc.__class__.__name__})"
                YOGUN_MODELLER.add(model)
                break
            finally:
                yanit.close()

            temiz = html_temizle("".join(parcalar))
            if temiz.strip():
                ek_bilgi = f" | Kalan günlük token: {kalan_kota}" if kalan_kota else ""
                print(f"  -> Kullanılan model: Evren / {model}{ek_bilgi}")
                return temiz

            son_hata = f"{model} boş akış (finish_reason={bitis})"

    raise GeciciApiHatasi(f"Evren yanıt üretemedi: {son_hata}")


# 05.12.2026: modele giden girdi (karakter). Ilk deger denenir; model baglam sinirini asarsa siradaki.
# 05.12.2026 ogleden sonra: 220 bin karakterde model cagrisi ~3 dk'dan ~6 dk'ya cikti, arsiv hizi dustu. 150 bin,
# ornek gunlerde kirpilan belge sayisini 66'dan 32'ye indiriyor (220 binde 24); hiz/kalite dengesi icin.
GIRDI_BOYUTLARI = (150000, 110000, 85000)
BAGLAM_IZI = re.compile(r"context|maximum.{0,40}length|too long|too large|token limit|max_tokens|HTTP 413", re.I)


def baglam_asimi(exc: Exception) -> bool:
    """Evren hatasi girdinin modelin baglam sinirini astigini mi soyluyor (HTTP 400/413)."""
    metin = str(exc)
    return bool(re.search(r"HTTP 4(?:00|13)", metin) and BAGLAM_IZI.search(metin))


FIHRIST_ONARIM_SINIRI = 6  # bundan fazla madde eksikse model yeniden yazar (ozet zayif demektir)
INCELENEMEDI_CUMLESI = "Tam metin bu özette incelenemedi; ayrıntı için resmî metne bakın."


def fihrist_onar(tarih: str, html_icerik: str, denetim: str, hedef_html: Path) -> tuple[str, str]:
    """Denetimin tek hatasi "fihristteki N madde ozette baglantisiyla yok" ise eksik maddeleri koda ekler.

    03.12.2026: Model eksik maddeyi yazsin diye 85 bin karakterlik girdiyle baska bir tur harcamamak icin.
    Eklenen madde sessiz birakilmaz: baslik fihristten aynen alinir ve talimattaki "incelenemedi" cumlesi
    yazilir; bu iz arsiv.DUZELTME_IZI ile eslesir, gun duzeltme kuyruguna girer ve metin (OCR dahil)
    sonra gercekten yazilir. Baska bir HATA varsa (Maddeler bolumu yok, Mukerrer sayi yok...) dokunmaz.
    """
    hatalar = [s.strip() for s in denetim.splitlines() if s.strip().startswith("HATA")]
    if not hatalar or not all(s.startswith("HATA fihristteki") for s in hatalar):
        return html_icerik, denetim
    try:
        import denetle

        sayilar = denetle.fihristler(tarih)
        ozetteki = {d.lower() for d in denetle.MADDE_YOLU.findall(html_icerik)}
        eksik: list[tuple[str, str]] = []
        for _, metin in sayilar:
            for dosya in dict.fromkeys(denetle.FIHRIST_MADDESI.findall(metin)):
                if dosya.lower() in ozetteki or dosya in {e[0] for e in eksik}:
                    continue
                m = re.search(r"\[BAGLANTI:[^\]\n]*" + re.escape(dosya) + r"\]\s*([^\n\[]*)", metin, re.I)
                baslik = (m.group(1).strip() if m else "")[:300] or f"Fihristteki madde ({dosya})"
                eksik.append((dosya, baslik))
        if not eksik or len(eksik) > FIHRIST_ONARIM_SINIRI:
            return html_icerik, denetim
        bolum = re.search(r"(?is)<h2[^>]*>\s*Maddeler[^<]*</h2>", html_icerik)
        if not bolum:
            return html_icerik, denetim
        sonraki = re.search(r"(?i)<h2", html_icerik[bolum.end():])
        nokta = bolum.end() + sonraki.start() if sonraki else len(html_icerik)
        satirlar = ["", "<h3>Fihristteki diğer maddeler</h3>", ""]
        for dosya, baslik in eksik:
            adres = f"https://www.resmigazete.gov.tr/eskiler/{dosya[:4]}/{dosya[4:6]}/{dosya}"
            satirlar.append(f'<p><a href="{adres}">{_html.escape(baslik, quote=False)}</a></p>')
            satirlar.append(f"<p>{INCELENEMEDI_CUMLESI}</p>")
            satirlar.append("")
        yeni = html_icerik[:nokta].rstrip() + "\n" + "\n".join(satirlar) + html_icerik[nokta:]
        hedef_html.write_text(yeni, encoding="utf-8")
        _, yeni_denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
        print(f"[fihrist_onar {tarih}] {len(eksik)} eksik madde koda eklendi (incelenemedi izi ile)\n{yeni_denetim}")
        return yeni, yeni_denetim
    except Exception as exc:
        print(f"[fihrist_onar {tarih}] atlandı: {exc}")
        return html_icerik, denetim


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
    secilmistir: ozeti zaten vardir, atlanmaz, yeniden yazilir."""
    return any(s.strip().startswith("DUZELTME") for s in (cikti or "").splitlines())


def geri_al(hedef_html: Path, eski_ozet) -> None:
    """Basarisiz denemeden sonra: duzeltmede eski ozet geri yazilir (silinmez), yeni gunde yarim dosya silinir."""
    if eski_ozet is not None:
        hedef_html.write_bytes(eski_ozet)
    elif hedef_html.exists():
        hedef_html.unlink()


TUR_ZAMAN_BUTCESI = 33 * 60  # yeni gune bu sureden sonra baslanmaz (is akisi zaman asimi 75 dk)


def yeniden_baslat_isaretle() -> None:
    """Is akisina 'bu tur saglikli bitti, is ve kota varsa yenisini baslat' bilgisini verir."""
    yol = os.environ.get("GITHUB_OUTPUT")
    if not yol:
        return
    with open(yol, "a", encoding="utf-8") as f:
        f.write("yeniden=evet\n")



# 05.12.2026: "30479 sayili" metnin herhangi bir yerinde geciyorsa sablon kopyasi sayiliyordu. Oysa 15/7/2018 tarihli
# ve 30479 sayili Resmi Gazete'de yayimlanan 4 sayili Cumhurbaskanligi Kararnamesi'ne yonetmelik girisleri cok sik
# atif yapar; genis girdiyle bu atiflar ozete girince gunler bos yere iptal ediliyordu. Artik yalniz <h1>'e bakilir:
# baslikta talimat orneklerinin sayilari (eski 30479, yeni 33427/33428) baska bir gunde geciyorsa kopyadir.
SABLON_SAYILARI = {"30479": "20180715", "33427": "20261111", "33428": "20261112"}


def sablon_kopyasi(tarih, html_icerik):
    m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", html_icerik or "")
    baslik = m.group(1) if m else ""
    return any(sayi in baslik and tarih != gun for sayi, gun in SABLON_SAYILARI.items())


# 08.12.2026: Uzun atama listeleri tek ciktiya sigmiyor (20.04.2023: 35 karar ~190 ad, ozete 4 karar girdi;
# 29.05.2015: "dosya uzunluk siniri nedeniyle incelenemedi"). Ozet denetimden gectikten sonra kaynaktaki atama
# adlarinin tabloda olmayanlari icin ayri cagri(lar) yapilir: model yalnizca eksik <tr> satirlarini yazar,
# satirlar tabloya eklenir. Butun cikti butcesi yalniz satirlara gittigi icin binlerce ad da sigar.
ATAMA_TAMAMLAMA_TURU = 4


def _atama_kaynak_metni(tarih: str, sinir: int = 110000) -> str:
    klasor = Path("calisma") / tarih
    parcalar = []
    for yol in sorted(klasor.glob("*.txt")):
        if yol.name.startswith("fihrist"):
            continue
        metin = yol.read_text(encoding="utf-8", errors="replace")
        if re.search(r"atanm[ıi][sş]t[ıi]r|atanm[ıi][sş]lard[ıi]r|g[öo]revden al[ıi]nm", metin, re.I):
            parcalar.append(f"--- DOSYA: {yol.name} ---\n{metin}")
    birlesik = "\n\n".join(parcalar)
    return birlesik[:sinir]


def atama_tamamla(evren_key: str, tarih: str, html_icerik: str, denetim: str, hedef_html: Path):
    import denetle as dt  # gec yukleme
    for tur in range(1, ATAMA_TAMAMLAMA_TURU + 1):
        adlar = dt.kaynak_atama_adlari(tarih)
        bolum = re.search(r"(?is)(<h2[^>]*>\s*Atamalar.*?</h2>)(.*?)(?=<h2|\Z)", html_icerik)
        govde = dt._kok(dt.duz(bolum.group(2))) if bolum else ""
        eksik = [gorunen for kok, gorunen in adlar if kok not in govde]
        if len(eksik) < 3 or len(eksik) < 0.1 * max(1, len(adlar)):
            return html_icerik, denetim
        kaynak = _atama_kaynak_metni(tarih)
        if not kaynak:
            return html_icerik, denetim
        mevcut = re.findall(r"(?is)<tr[^>]*>.*?</tr>", bolum.group(2)) if bolum else []
        print(f"[{tarih}] atama tamamlama {tur}. tur: kaynakta {len(adlar)} ad, tabloda yok {len(eksik)}")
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
            f"Tabloda bulunmayan adlardan örnekler: {'; '.join(eksik[:40])}\n\n"
            "TABLODAKİ MEVCUT SATIRLAR:\n" + "\n".join(mevcut[-60:]) + "\n\nATAMA KARARLARININ METNİ:\n" + kaynak
        )
        mesajlar = [
            {"role": "system", "content": "Resmî Gazete atama kararlarından HTML tablo satırı çıkaran dikkatli bir yardımcısın."},
            {"role": "user", "content": istem},
        ]
        try:
            cikti = evren_cagir(evren_key, mesajlar)
        except GeciciApiHatasi as exc:
            print(f"[{tarih}] atama tamamlama atlandı: {str(exc)[:120]}")
            return html_icerik, denetim
        satirlar = [r for r in re.findall(r"(?is)<tr[^>]*>.*?</tr>", cikti)
                    if len(re.findall(r"(?is)<td[^>]*>", r)) == 4 and "<th" not in r.lower()]
        # Kaynakta gecmeyen ad (OCR'dan "duzeltilmis" ya da uydurma) satirdan cikarilir; tabloda zaten olan atlanir
        kaynak_kok = dt._kok(dt.kaynak_metni(tarih)[0])
        var_olan = {dt._kok(dt.duz(r)) for r in mevcut}
        temiz = []
        for r in satirlar:
            hucre = re.findall(r"(?is)<td[^>]*>(.*?)</td>", r)
            adlar_ = [a.strip() for a in dt.duz(hucre[2]).split(";") if a.strip()]
            kalan = [a for a in adlar_ if a in ("—", "-") or
                     all(dt._kok(k) in kaynak_kok for k in re.findall(r"[A-ZÇĞİÖŞÜ]{3,}", a.split("(")[0]))]
            if not kalan or dt._kok(dt.duz(r)) in var_olan:
                continue
            if kalan != adlar_:
                r = r.replace(hucre[2], "; ".join(kalan), 1)
            temiz.append(r)
        satirlar = temiz
        if not satirlar:
            print(f"[{tarih}] atama tamamlama: yeni satır gelmedi")
            return html_icerik, denetim
        if bolum and "</table>" in bolum.group(2):
            yeni_govde = bolum.group(2).replace("</table>", "\n".join(satirlar) + "\n</table>", 1)
            # Giris cumlesi ("Bu sayida 4 atama karari var") artik eksik kalir; modelin yeni cumlesiyle degistirilir
            giris = re.search(r"(?is)<p>(.*?)</p>", cikti.split("<tr", 1)[0])
            ilk_p = re.search(r"(?is)<p>.*?</p>", yeni_govde.split("<table", 1)[0])
            import arsiv as arsiv_mod
            if giris and ilk_p and not arsiv_mod.DUZELTME_IZI.search(giris.group(1)) and len(giris.group(1)) < 600:
                yeni_govde = yeni_govde.replace(ilk_p.group(0), "<p>" + giris.group(1).strip() + "</p>", 1)
        else:
            baslik = "<tr><th>Kurum ve görev</th><th>Eski</th><th>Yeni</th><th>Eski görevlinin kaynağı</th></tr>"
            yeni_govde = ("\n<p>Bu sayıdaki atama kararlarının görev ve adları aşağıdaki tablodadır.</p>\n<table>\n"
                          + baslik + "\n" + "\n".join(satirlar) + "\n</table>\n\n")
        if bolum:
            aday = html_icerik[:bolum.start(2)] + yeni_govde + html_icerik[bolum.end(2):]
        else:
            i = html_icerik.find("<h2>Maddeler</h2>")
            if i < 0:
                return html_icerik, denetim
            aday = html_icerik[:i] + "<h2>Atamalar</h2>" + yeni_govde + html_icerik[i:]
        hedef_html.write_text(aday, encoding="utf-8")
        _, yeni_denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
        if "DENETIM_TAMAM" not in yeni_denetim:
            # Uydurma ad ya da bozuk yapi: eklenen satirlar geri alinir
            print(f"[{tarih}] atama tamamlama satırları denetimden geçmedi, geri alındı:\n{yeni_denetim[:400]}")
            hedef_html.write_text(html_icerik, encoding="utf-8")
            return html_icerik, denetim
        print(f"[{tarih}] atama tamamlama: {len(satirlar)} satır eklendi")
        html_icerik, denetim = aday, yeni_denetim
    return html_icerik, denetim

def main() -> int:
    # 01.12.2026: 1 Aralik tarih korumasi kullanicinin istegiyle kaldirildi.
    evren_key = os.environ.get("EVREN_API_KEY", "").strip()
    if not evren_key:
        print("HATA: EVREN_API_KEY tanımlı değil.", file=sys.stderr)
        return 1
    ANAHTARLAR[:] = anahtarlari_topla(os.environ, evren_key)
    # Calismalar sirayla (GITHUB_RUN_NUMBER) farkli hesapla baslar: paralel turlar hesaplara dagilir.
    AKTIF_INDEKS[0] = int(os.environ.get("GITHUB_RUN_NUMBER", "0") or 0) % len(ANAHTARLAR)
    print(f"[Evren] {len(ANAHTARLAR)} hesap anahtarı tanımlı; bu çalışma {AKTIF_INDEKS[0] + 1}. hesapla başlıyor.")

    hedef_adet = int(os.environ.get("GUN_SAYISI", "25"))
    talimat = TALIMAT_YOLU.read_text(encoding="utf-8")
    OZETLER_DIZINI.mkdir(parents=True, exist_ok=True)

    sistem = (
        "Sen T.C. Resmî Gazete arşiv özetleyicisisin. "
        "Yalnızca verilen o günün belgelerindeki gerçek maddeleri özetle. "
        "Ana başlıktan hemen sonra mutlaka '<p><b>Kapsam:</b> Arşiv özeti – ...</p>' satırını yaz. "
        "TALIMAT.md içindeki şablon örneklerini asla kopyalama. "
        "Sonraki yıllardaki değişiklikleri veya iptalleri hafızandan ekleme. "
        "Yanıt olarak yalnızca saf HTML döndür; açıklama veya ```html etiketi yazma."
    )

    tamamlanan = 0
    beklenmeyen = 0
    indirme_hatasi = 0
    baslangic = time.monotonic()
    while tamamlanan < hedef_adet:
        if time.monotonic() - baslangic > TUR_ZAMAN_BUTCESI:
            print("Tur zaman butcesi doldu; is akisi yeni bir tur baslatacak.")
            yeniden_baslat_isaretle()
            break
        calistir(["git", "pull", "--rebase", "origin", "main"])
        _, cikti = calistir([sys.executable, "gorev/arsiv.py", "sonraki"])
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

        if indir_ilk == "ZATEN_VAR":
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

        # 08.12.2026: Ozetin tek sorunu eksik atama adlariysa (Atamalar disinda iz yok) sayfa bastan yazilmaz:
        # mevcut ozet korunur, yalnizca eksik atama satirlari eklenir (atama_tamamla). Elle duzeltilmis ya da
        # saglam ozetlerin geri kalani boylece degismez. Sonuc alinamazsa tam yeniden yazima gecilir.
        sadece_atama = False
        if duzeltme_kipi and eski_ozet:
            import arsiv as arsiv_mod  # gec yukleme
            eski_metin = eski_ozet.decode("utf-8", "replace")
            atamasiz = re.sub(r"(?is)<h2[^>]*>\s*Atamalar.*?(?=<h2)", "", eski_metin)
            sadece_atama = arsiv_mod.atama_eksik(eski_metin, tarih) and not arsiv_mod.okunamaz(atamasiz)

        try:
            if sadece_atama:
                print(f"[{tarih}] yalnız Atamalar tamamlanacak (sayfanın geri kalanı korunuyor)")
                _, denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
                yeni_html, yeni_denetim = (eski_metin, denetim)
                if "DENETIM_TAMAM" in denetim:
                    yeni_html, yeni_denetim = atama_tamamla(evren_key, tarih, eski_metin, denetim, hedef_html)
                if yeni_html != eski_metin and "DENETIM_TAMAM" in yeni_denetim:
                    calistir(["git", "pull", "--rebase", "origin", "main"])
                    yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
                    if yayin_kod != 0:
                        calistir(["git", "pull", "--rebase", "origin", "main"])
                        yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
                    print(f"[yayinla.py {tarih}] kod={yayin_kod}\n{yayin_cikti}")
                    if yayin_kod != 0:
                        return 1
                    tamamlanan += 1
                    print(f"Bu turda tamamlanan: {tamamlanan}/{hedef_adet}")
                    continue
                geri_al(hedef_html, eski_ozet)
                print(f"[{tarih}] Atamalar tamamlanamadı; sayfa baştan yazılacak")

            # 05.12.2026: girdi 85 bin karakterdi; TALIMAT tek basina ~37 bin tuttugu icin belgelere ~47 bin
            # kaliyor, uzun belgeler kirpiliyor ve model "incelenemedi" yaziyordu (yeni gunlerin ~%35'i duzeltme
            # kuyruguna giriyordu). Gunluk kota bol (~23 milyon token/hesap); once genis girdi denenir, model
            # baglam sinirini asarsa daha kucuguyle yeniden denenir.
            for boyut in GIRDI_BOYUTLARI:
                kullanici_metni = metin_icerigi_hazirla(klasor, tarih, talimat, maks_karakter=boyut)
                mesajlar = [
                    {"role": "system", "content": sistem},
                    {"role": "user", "content": kullanici_metni},
                ]
                try:
                    html_icerik = evren_cagir(evren_key, mesajlar)
                    break
                except GeciciApiHatasi as exc:
                    if boyut == GIRDI_BOYUTLARI[-1] or not baglam_asimi(exc):
                        raise
                    print(f"  -> Girdi modelin bağlam sınırını aştı (boyut={boyut}); daha kısa girdiyle yeniden deneniyor.")
                    YOGUN_MODELLER.clear()

            if sablon_kopyasi(tarih, html_icerik):
                raise RuntimeError("Model şablon örneğini kopyaladı, iptal edildi.")

            hedef_html.write_text(html_icerik, encoding="utf-8")
            _, denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
            print(f"[denetle.py {tarih}]\n{denetim}")
            # Duzeltme kipinde onarim yapilmaz: yeni cikti eskisinden zayifsa geri_al eski ozeti korur.
            if not duzeltme_kipi:
                html_icerik, denetim = fihrist_onar(tarih, html_icerik, denetim, hedef_html)

            duzeltme = 0
            # Ilk duzeltme HATA ya da UYARI icin; sonraki duzeltmeler (toplam en cok 3 tur) yalnizca HATA icin.
            while duzeltme < 3 and ("DENETIM_HATA" in denetim or (duzeltme == 0 and "UYARI" in denetim)):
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
                try:
                    yeni_html = evren_cagir(evren_key, mesajlar)
                except GeciciApiHatasi as exc:
                    if not baglam_asimi(exc):
                        raise
                    # Duzeltme turu konusma gecmisiyle baglami asti: eldeki son cikti ve denetim sonucu kalir
                    print(f"[{tarih}] düzeltme turu bağlam sınırını aştı; son çıktı denetim sonucuna göre değerlendirilecek.")
                    hedef_html.write_text(html_icerik, encoding="utf-8")
                    break
                html_icerik = yeni_html
                hedef_html.write_text(html_icerik, encoding="utf-8")
                _, denetim = calistir([sys.executable, "gorev/denetle.py", tarih, "--arsiv"])
                duzeltme += 1
                print(f"[denetle.py {duzeltme + 1}. tur {tarih}]\n{denetim}")
                if not duzeltme_kipi:
                    html_icerik, denetim = fihrist_onar(tarih, html_icerik, denetim, hedef_html)

            if "DENETIM_TAMAM" in denetim:
                html_icerik, denetim = atama_tamamla(evren_key, tarih, html_icerik, denetim, hedef_html)

            if "DENETIM_TAMAM" not in denetim:
                geri_al(hedef_html, eski_ozet)
                hata_satiri = next((s for s in denetim.splitlines() if "HATA" in s), "denetim hatası")
                print(f"[{tarih}] denetim gecmedi ({hata_satiri[:80]}): gun isaretlenmedi, sonraki turda yeniden denenecek")
                continue

            calistir(["git", "pull", "--rebase", "origin", "main"])
            yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
            if yayin_kod != 0:
                calistir(["git", "pull", "--rebase", "origin", "main"])
                yayin_kod, yayin_cikti = calistir([sys.executable, "gorev/yayinla.py", tarih, "main"])
            print(f"[yayinla.py {tarih}] kod={yayin_kod}\n{yayin_cikti}")
            if yayin_kod != 0:
                return 1

            tamamlanan += 1
            print(f"Bu turda tamamlanan: {tamamlanan}/{hedef_adet}")
            if tamamlanan < hedef_adet:
                time.sleep(3)

        except GunlukKotaDolduHatasi as exc:
            geri_al(hedef_html, eski_ozet)
            print(f"\nBilgi: {exc} Yarın kota yenilendiğinde devam edilecek.")
            return 0
        except GeciciApiHatasi as exc:
            geri_al(hedef_html, eski_ozet)
            print(f"[{tarih}] Geçici yoğunluk, sonra tekrar denenecek: {exc}")
            YOGUN_MODELLER.clear()
            time.sleep(15)
        except Exception as exc:
            geri_al(hedef_html, eski_ozet)
            print(f"[{tarih}] Hata: {exc}", file=sys.stderr)
            print(f"[{tarih}] gecici hata: gun isaretlenmedi, sonraki turda yeniden denenecek (en cok 7 deneme)")
    else:
        # while kosulu bozulmadan bitti: tur hedef gun sayisina ulasti
        yeniden_baslat_isaretle()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
