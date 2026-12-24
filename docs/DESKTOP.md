# VoxForge masaüstü (VF-030)

VoxForge artık tek pencerede çalışır: hızlı ses, ses kütüphanesi, oyun sesleri, kitap ve dublaj, yönetmen, editör ve modeller. Ses üreten kısım aynı Python çekirdeğidir. Gradio arayüzü ve komut satırı yedek olarak duruyor.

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
4. Durum "Gerçek model denemesine hazır" olunca motor seçilebilir. Bir motor bu bilgisayarda ses üretmeden "çalıştı" diye işaretlenmez.

Ayrıntı ve komut satırı karşılıkları: [MODEL_MANAGER.md](MODEL_MANAGER.md).

## Klavye

| Tuş | İş |
|---|---|
| Boşluk | Çal veya duraklat |
| Alt+1 … Alt+0 | Sayfalar arasında geçiş |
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

`electron` paketi bilerek bağımlılık listesinde değildir: npm paketi, dosyası eksikse kendisi indirme yapar.

## Güvenlik

- Servis yalnız `127.0.0.1` üzerinde, her açılışta değişen portta dinler. Her istek oturum belirteci ister; `Host` başlığı da denetlenir.
- Pencerede belirteci sayfa görmez, ana süreç isteklere kendisi ekler. Tarayıcıda bağlantıdaki kod bir kez geçer.
- Pencere `contextIsolation`, `sandbox` ve kapalı `nodeIntegration` ile açılır. Sayfanın iki yetkisi vardır: klasör seçme penceresini açmak ve biten dosyayı Gezgin'de göstermek.
- Uzak adres, yeni pencere, izin isteği ve dış ağ isteği reddedilir. Python tarafında da dış ağ kapalıdır.
- Sayfa dosya yolu gönderip dosya okuyamaz; sesler tahmin edilemeyen geçici biletlerle açılır.
- Pencere kapanınca veya çökünce servis kendi başlattığı motorları kapatıp çıkar.

## Sınırlar

- Gerçek GPU motorlarıyla pencere içinden üretim henüz denenmedi; sabah listesinde duruyor.
- Editör tek kanallı satır düzeni için tasarlandı; satır taşıma yerine duraklama ve dublaj yuvası kullanılır.
- Ekran okuyucuyla deneme yapılmadı.
