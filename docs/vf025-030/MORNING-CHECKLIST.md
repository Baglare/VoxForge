# Sabah listesi

Yukarıdan aşağı ilerleyin. İlk üç adım için indirme gerekmez. Bir adım takılırsa sonrakine geçin; not alanına ne duyduğunuzu yazın.

## 1. Programı açın

```powershell
.\run_desktop.ps1
```

- [ ] Pencere açıldı, **Genel bakış** sayfasında eski projeleriniz adlarıyla göründü.
- [ ] Bir eski projeyi açıp bir satırını dinlediniz.

İlk açılışta proje veritabanı v7'den v11'e yükselir ve yanına `project.sqlite.bak-v7` yazılır. Kopyalarda denendi, kayıp olmadı. Yine de içiniz rahat etsin isterseniz önce `studio_projects` klasörünü (44 MB) kopyalayın.

## 2. Kurulu VoxCPM2 ile kısa regresyon

- [ ] **Hızlı ses** sayfasında VoxCPM2 ve kendi sesinizle bir Türkçe, bir İngilizce cümle üretin.
- [ ] Eskiden ürettiğiniz bir cümleyi tekrar üretip karşılaştırın. Ayarlar değişmedi: CFG 2,0, 10 adım, `32279eff`.

Not:

## 3. Oyun sahnesi ve çok karakterli sahne

- [ ] **Oyun sesleri**, yeni proje, **Tablo al**, `examples/game_voice/ornek_replikler.csv`. Karakterlere ses verin, 16 repliği üretin.
- [ ] Telsiz ve anons efektlerini dinleyin. Efektler yalnız ölçümle ayarlandı, kulakla denenmedi.
- [ ] **Dışa aktar** ile paketi alıp oyun motorunuzda iki dosyayı deneyin.
- [ ] **Kitap ve dublaj** sayfasında `examples/director/ornek_kesit.txt` dosyasını açın, **Yönetmende aç**, **Metni incele**, konuşanları onaylayın, üretin. Bu 60–90 saniyelik çok karakterli sahnedir.
- [ ] Yönetmende yerel dil modeli olarak `gemma3:4b` seçip **Modelden öneri al** deneyin. Gece hiç çalıştırılmadı.

Not:

## 4. İlk yeni model: MOSS-TTS-Nano ONNX

- [ ] [MODEL-DOWNLOAD-PLAN.md](../vf031-034/MODEL-DOWNLOAD-PLAN.md) içindeki ilk bölümün komutlarını sırayla çalıştırın (763 MB, ayrıca Python paketleri).
- [ ] **Modeller** sayfasında adayı açıp **Dosyaları denetle**. Beklenen durum: "Gerçek model denemesine hazır".
- [ ] Plandaki üç cümlelik karşılaştırma komutunu izinli bir referans kayıtla çalıştırın.

Sonra isterseniz FreyaTTS-small. VoxCPM2 GGUF için önce CUDA Toolkit gerekir.

## 5. Eşit koşulda karşılaştırma

Aynı cümleler, aynı referans, aynı tohum. `--lines 3` yerine 6 ile 12 arasında bir sayı verin:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants voxcpm2,moss-nano-onnx --lines 8 --asr --reference C:\yol\izinli_referans.wav
```

- [ ] Kayıtları hangi motordan geldiğine bakmadan dinleyin: doğal mı, aynı kişi mi, kelime bölünüyor mu, dil doğru mu?
- [ ] Kararı dinledikten sonra tabloya bakarak verin. Varsayılan motoru değiştirmek sizin kararınız.

## 6. Editör ve dublaj

- [ ] Editörde gerçek bir kayıttan nefes veya boşluk kesin, geri alın, dinleyin.
- [ ] `examples/dubbing/ornek_en.srt` ile dublaj açın, çeviriyi `ornek_tr.srt` ile alın, üretin ve zamana uydurun.

## 7. Taşınabilir paket

- [ ] `desktop\release` içindeki ZIP'i **boş bir klasöre** açın, `VoxForge.exe` çalıştırın. Windows imza uyarısı verebilir.
- [ ] "Deneme sesi (TEST)" ile bir cümle üretip kapatın.

## 8. Sizin kararlarınız

- [ ] Dal `vf-025-030-studio` yalnız bu bilgisayarda. Beğenirseniz push ve PR için söyleyin.
- [ ] Depo lisansı, kod imzası ve v1.0 etiketi.
