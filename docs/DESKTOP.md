# VoxForge masaüstü (VF-030, VF-034)

İlk kez açıyorsanız [QUICKSTART.md](QUICKSTART.md) yeterlidir; burada pencerenin ayrıntıları var.

VoxForge tek pencerede çalışır: hızlı ses, ses kütüphanesi, oyun seslendirme, kitap ve dublaj, yönetmen, editör ve modeller. Ses üreten kısım aynı Python çekirdeğidir. Gradio arayüzü ve komut satırı yedek olarak duruyor.

## Açmak

```powershell
.\run_desktop.ps1
```

Pencere için gereken Electron dosyası `C:\AvenoxData\Cache\electron-dl` klasöründen alınır ve özeti denetlenir. Dosya yoksa program indirmez, aynı ekranları tarayıcıda açar. Doğrudan tarayıcı istiyorsanız:

```powershell
.\run_desktop.ps1 -Browser
```

Kendi projelerinize dokunmadan denemek için ayrı bir veri klasörü verin:

```powershell
.\run_desktop.ps1 -Data C:\VoxForgeDeneme
```

## İlk ses

1. **Hızlı ses** sayfasını açın.
2. Ses motoru olarak VoxCPM2'yi seçin. Model yoksa **Deneme sesi (TEST)** seçin; bu yalnız bip üretir ve her yerde TEST diye görünür.
3. Bir ses seçin. Kütüphane boşsa **Ses kütüphanesi** sayfasından, kullanma hakkınız olan bir kayıt ekleyin veya yazılı tarifle ses tasarlayın.
4. Metni yazıp **Seslendir** düğmesine basın.

Motor ilk üretimde belleğe yüklenir; program açılırken hiçbir model yüklenmez.

## Model eklemek

1. **Modeller** sayfasında adayı açın. Kaynak adresi, tam sürüm, lisans, boyut ve elle kurulum adımları orada yazar.
2. Dosyaları kendiniz indirip gösterilen klasöre koyun. Başka klasör kullanacaksanız **Klasör seç** ile gösterin.
3. **Dosyaları denetle** düğmesine basın. Eksik, yanlış boyutta veya içeriği farklı dosyalar tek tek listelenir.
4. Durum "Kurulu, doğrulanmadı" olunca motor seçilebilir. Öbür durumlar "Eksik model", "Eksik çalışma ortamı" ve "Deneysel, kapalı"dır. Bir motor bu bilgisayarda ses üretmeden doğrulanmış sayılmaz.

Ayrıntı ve komut satırı karşılıkları: [MODEL_MANAGER.md](MODEL_MANAGER.md).

## Ekranlar

| Yer | Ne var |
|---|---|
| Ana sayfa | Dört başlangıç kartı, son projeler ve son işler |
| Hızlı ses | Metin, dil, ses, model; CFG, adım ve seed "Gelişmiş" altında |
| Oyun seslendirme | Proje içinde sırayla çeviri tablosu, karakter ve sesler, üretim planı, kalite haritası, sürümler ve klasöre yazma |
| Kitap ve dublaj | Kitap, altyazı ve metin; üretim planı ve kalite haritası oyunla aynı düzendedir |
| Ses kütüphanesi | Sesler, izin ve kaynak, referans incelemesi, kayıt stüdyosu |
| Dinleme odası | Adı gizli A/B/C karşılaştırması: ses seçimi, karakter ayarı, okunuş ve sahne |
| İşler (üst çubuk) | Süren ve biten bütün işler, hata, durdur, yeniden dene, dosyayı göster |

## Klavye

| Tuş | İş |
|---|---|
| Boşluk | Çal veya duraklat |
| Alt+1 … Alt+9 | Sol menüdeki sayfalar arasında geçiş |
| Ctrl+Z, Ctrl+Y | Editörde geri al, yinele |
| Sol ve sağ ok | Çizelgede imleci taşı |

Ayarlar sayfasında açık veya koyu görünüm, %100 ile %150 arası boyut ve basit veya profesyonel biçim seçilir. Seçimler veri klasöründeki `outputs/desktop_settings.json` dosyasında durur.

## Taşınabilir sürüm

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\desktop\package.py --portable
```

`desktop\release` altında bir klasör ve ZIP üretir. İçinde pencere, ekranlar, çekirdek ve küçük bir Python vardır. Torch, ses motorları, modeller, FFmpeg ve kişisel veri yoktur. Komut bitmeden önce ZIP'i temiz bir klasöre açar, CRC'yi ve her dosyanın SHA-256 özetini içindeki `dosyalar.json` ile karşılaştırır ve çekirdeği paketteki Python ile açar.

- Projeler programın yanındaki `data` klasöründe durur. Klasörde `data` varsa paketleyici üzerine yazmaz.
- `voxforge.json` içindeki `data` ile var olan bir VoxForge klasörü, `python` ile başka bir Python ortamı gösterilebilir.
- Gerçek motorlar `C:\AvenoxData\Environments` altındaki kurulu ortamları kullanır. Başka bilgisayarda bu ortamlar yoksa Modeller sayfası bunu yazar.
- Program **imzasızdır**; Windows SmartScreen uyarı gösterebilir. `VoxForge.exe` Electron'un kendi simgesini taşır.
- MSI/EXE kurulum dosyası **yoktur**: `electron-builder` önbellekte değil (WAITING_RUNTIME).
- Depo kökünde lisans seçilmedi. Karar kullanıcınındır; o zamana kadar paketi dağıtmayın.

## Geliştirme

```powershell
cd desktop
```

```powershell
npm install --offline --ignore-scripts
```

```powershell
npx --offline tsc --noEmit
```

```powershell
npx --offline vite build
```

Pencereyi masaüstünüze dokunmadan, ayrı bir Windows masaüstünde ve sessiz denemek için (`--args` en sonda durur ve Electron'a olduğu gibi geçer):

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\desktop\window_check.py --help
```

`electron` paketi bilerek bağımlılık listesinde değildir: npm paketi, dosyası eksikse kendisi indirme yapar.

## Güvenlik

- Servis yalnız `127.0.0.1` üzerinde, her açılışta değişen portta dinler. Her istek oturum belirteci ister; `Host` başlığı da denetlenir.
- Pencerede belirteci sayfa görmez, ana süreç isteklere kendisi ekler. Tarayıcıda bağlantıdaki kod bir kez geçer.
- Pencere `contextIsolation`, `sandbox` ve kapalı `nodeIntegration` ile açılır. Sayfanın iki yetkisi vardır: klasör seçme penceresini açmak ve biten dosyayı Gezgin'de göstermek.
- Uzak adres, yeni pencere, izin isteği ve dış ağ isteği reddedilir. Python tarafında da dış ağ kapalıdır.
- Sayfa dosya yolu gönderip dosya okuyamaz; sesler tahmin edilemeyen geçici biletlerle açılır.
- Pencere kapanınca veya çökünce servis kendi başlattığı motorları kapatıp çıkar.

## Sınırlar

- Editör tek kanallı satır düzeni için tasarlandı; satır taşıma yerine duraklama ve dublaj yuvası kullanılır.
- Editörde satır genişliği sesi hazır olmayan satırda metin uzunluğunu gösterir, süreyi değil.
- İngilizce arayüz yalnız menü ve temel düğmeleri kapsar.
- Ekran okuyucuyla ve yalnız klavyeyle tam gezinti denenmedi.
- Neyin gerçek modelle, neyin yalnız test sesiyle denendiği: [VF031-034-REPORT.md](vf031-034/VF031-034-REPORT.md).
