# Hızlı başlangıç

VoxForge bu bilgisayarda çalışır. İnternete bağlanmaz, model indirmez, sesinizi hiçbir yere göndermez.

## 1. Programı açmak

**Taşınabilir sürüm:** ZIP dosyasını boş bir klasöre açın, `VoxForge.exe` dosyasını çalıştırın. Program imzasızdır; Windows ilk açılışta uyarabilir. Projeleriniz programın yanındaki `data` klasöründe durur.

**Kaynak klasörden:**

```powershell
.\run_desktop.ps1
```

Eski bir projeyi ilk açışınızda program ne olacağını yazar ve onay ister. Önce `project.sqlite.bak-v7` gibi bir yedek alır, sonra yükseltir.

## 2. İlk ses

1. **Hızlı ses** sayfasını açın, metni yazın.
2. Dili, sesi ve modeli seçin.
3. **Seslendir** düğmesine basın. Ses çalar ve listede kalır.

İki tür ses vardır:

- **Deneme sesi (TEST)** yalnız bip üretir. Model istemez; akışı öğrenmek içindir ve oyuna son paket olarak verilemez.
- **Gerçek ses** kurulu bir modelden gelir. Varsayılan model VoxCPM2'dir. İlk üretimde belleğe yüklenir, bu bir dakika sürebilir.

## 3. Model eklemek

1. **Modeller** sayfasında modeli açın, **Elle kurulum adımları** bölümünü okuyun.
2. Dosyaları kendiniz indirip yazan klasöre koyun.
3. **Dosyaları denetle** düğmesine basın.

| Yazan durum | Anlamı |
|---|---|
| Eksik model | Dosyalar yok veya eksik |
| Dosya hatalı | Dosyanın boyutu veya içeriği beklenenden farklı |
| Eksik çalışma ortamı | Dosyalar tamam, çalıştıracak program eksik |
| Kurulu, doğrulanmadı | Seçilebilir; bu bilgisayarda henüz ses üretmedi |
| Kurulu, çalıştı | Bu dosyalarla gerçek ses üretildi |
| Deneysel, kapalı | Bu bilgisayar için uygun değil |

## 4. Oyun seslendirme

1. **Oyun seslendirme** sayfasında proje açın.
2. **İçe aktar:** CSV veya JSON tablonuzu verin. Unity Localization ve Unreal String Table dosyaları da okunur. Önce fark gösterilir, onaylamadan hiçbir şey yazılmaz.
3. **Karakter ve dil:** her karaktere ses seçin.
4. **Plan:** kaç satırın üretileceğini ve ne kadar süreceğini görün.
5. **Üret:** başlatın. Duraklatabilir, durdurabilir, sonra kaldığı yerden sürdürebilirsiniz.
6. **İncele:** renkli haritada şüpheli satırları dinleyin, gerekirse yalnız o satırı yeniden üretin, beğendiğinizi onaylayın.
7. **Dışa aktar:** oyunun klasörünü seçip numaralı bir sürüm oluşturun. Metin değişirse yalnız o satırlar yenilenir. Eski bir sürümün yanındaki **Bu sürüme dön** düğmesi o sürümü klasöre geri yazar.

Denemek için: `examples/localization/ornek_diyalog.csv`.

## 5. Kitap ve dublaj

**Kitap ve dublaj** sayfasında metin, EPUB veya altyazı verin. Adımlar oyunla aynıdır. Seviye ve duraklamaları **Editör**'de düzeltin; ham ses değişmez, her adım geri alınır.

## 6. Ses seçmek ve kaydetmek

- **Kayıt stüdyosu** (Ses kütüphanesi içinde): mikrofon yalnız siz başlatınca açılır. Ham kayıt değişmez; temizlenmiş hâli ayrı sürüm olur. Kütüphaneye eklemek için en az 15 saniyelik kayıt gerekir.
- **Dinleme odası:** aynı cümleyi iki ya da üç sesle, adlar gizliyken dinleyip puanlayın. Adlar puanlar bitince açılır. Karar saklanır, projelerinizde hiçbir sesi kendiliğinden değiştirmez.

## 7. Yedek

Projede **Dışa aktar** adımında **Projeyi yedekle** düğmesine basın. Yedeği **Kitap ve dublaj** sayfasından geri yüklersiniz.

## Takılırsanız

- Sol menüdeki **Rehber** üç işi adım adım anlatır.
- Bir iş durduysa üstteki **İşler** panelinde nedeni ve **Yeniden dene** düğmesi vardır.
- Başka araçlardan kullanmak için: [OTOMASYON.md](OTOMASYON.md). Ayrıntılar: [DESKTOP.md](DESKTOP.md).
