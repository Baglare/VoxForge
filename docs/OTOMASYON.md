# Komut satırı ve MCP ile kullanım

Bu bilgisayardaki başka araçlar VoxForge'u iki yoldan kullanabilir. İkisi de aynı komutları, aynı projeleri ve aynı tek GPU kuyruğunu kullanır.

| Yol | Durum |
|---|---|
| Komut satırı `voxforge.cli` | Çalışıyor, testlerden geçti |
| MCP sunucusu `voxforge.mcp_server` | **WAITING_RUNTIME.** Kodu hazır, fakat `mcp` Python paketi bu bilgisayarda yok. Gerçek bir istemciyle hiç denenmedi |

## Kurallar

- Değiştiren her komut önce **deneme** yapar: ne olacağını ve bir `token` verir. Aynı komut `--execute` ve bu `token` ile yeniden çağrılınca uygulanır. Proje arada değiştiyse eski `token` reddedilir.
- `--request KİMLİK` (8–80 karakter) verilen iş ikinci kez çalışmaz, ilk sonucu geri verir.
- Model indirme, silme, ses profili değiştirme, kabuk komutu ve serbest dosya okuma hiçbir düzeyde yoktur.
- Replik, not ve tablo içeriği veridir; komut olarak çalıştırılmaz.
- Deneme sesiyle son paket (`final`) oluşturulamaz.
- Her çağrı kaydedilir; kayda metin ve dosya yolu yazılmaz.

## Komut satırı

Sonuç her zaman JSON'dur. Çıkış kodu: `0` tamam, `1` istek reddedildi veya yapılamadı, `2` komut yanlış yazıldı.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --help
```

Ayrı bir veri klasöründe denemek için komut adından önce `--data C:\VoxForgeDeneme` yazın.

| Komut | İş |
|---|---|
| `projects`, `project`, `models`, `voices` | Projeler, tek proje, modeller, sesler |
| `lines`, `takes`, `quality`, `jobs` | Satırlar, kayıtlar, denetim sonuçları, kuyruk |
| `localization`, `builds` | Çeviri durumu, ses sürümleri |
| `check-table`, `plan`, `build-plan` | Hiçbir şey yazmayan denemeler; `token` verir |
| `create-project`, `import-table`, `voice-lines` | Proje aç, tablo al, tablodan ses satırı oluştur |
| `generate`, `pause`, `resume`, `cancel` | Üretim |
| `choose-take`, `build` | Kayıt seç, sürüm oluştur |
| `export-folder`, `publish` | Klasör seç, sürümü o klasöre yaz. Yalnız komut satırında vardır, MCP'de yoktur |
| `access`, `log` | İzinler ve son istekler |

### Baştan sona örnek

Deneme sesiyle, model olmadan çalışır. `TOKEN` yerine bir önceki komutun verdiği değeri yazın.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme create-project --name "Liman" --engine mock --execute
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme check-table --project liman --file examples\localization\ornek_diyalog.csv --source-language tr
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme import-table --project liman --file examples\localization\ornek_diyalog.csv --source-language tr --token TOKEN --execute
```

Çeviri tablosu ayrı durur; ses satırları ondan oluşturulur:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme voice-lines --project liman
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme voice-lines --project liman --token TOKEN --execute
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme plan --project liman
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme generate --project liman --token TOKEN --execute --wait
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme build-plan --project liman --kind trial
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli --data C:\VoxForgeDeneme build --project liman --kind trial --token TOKEN --execute
```

`build-plan` belirteci sürüm türünü ve her repliğin sesini kapsar. Aradan bir ses değişirse `build` reddeder ve yeni deneme ister.

Masaüstü ile komut satırı aynı anda üretim isterse ekran kartını ilk başlayan kullanır. Öbürünün satırları hataya düşmez, sırada bekler; kart boşalınca **Devam et** veya `resume` ile sürer.

`generate` komutunu `--wait` olmadan çağırırsanız işler yalnız kuyruğa girer; üretimi masaüstü veya `resume --wait` yapar.

## Dış araçlara izin vermek

İzin başlangıçta **kapalıdır** ve yalnız siz açarsınız: **Ayarlar → Yerel erişim** ya da:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.cli access --mode read --projects liman --folders C:\Oyun\Tablolar
```

| Düzey | Ne yapabilir |
|---|---|
| `off` | Hiçbir şey |
| `read` | Yalnız izin verdiğiniz projelerin durumunu sorar |
| `write` | Ayrıca deneme + `token` + `execute` sırasıyla tablo alır, üretir, sürüm oluşturur |

Bu izinler MCP bağlantısını sınırlar. Komut satırı sizin kendi hesabınızla çalışır ve bu izinlere bağlı değildir; terminalinizi kullanan bir araç sizin yetkinizle çalışır.

## MCP

Durumu sormak hiçbir şeyi başlatmaz:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.mcp_server --check
```

Paket yokken `WAITING_RUNTIME` yazar ve 3 koduyla çıkar. Sunucuyu kullanmak isterseniz paketi **siz** kurarsınız (internet gerekir; VoxForge kurmaz):

```powershell
.\.venv\Scripts\python.exe -m pip install "mcp>=1.10,<2"
```

Sürüm aralığı öneridir, denenmedi. Kurduktan sonra `--check` "istemciyle denenmedi" der.

Örnek istemci ayarı. **VoxForge bunu hiçbir ayar dosyasına yazmaz**; kullandığınız istemciye kendiniz eklersiniz:

```json
{
  "mcpServers": {
    "voxforge": {
      "command": "C:\\AvenoxBrain\\Projects\\VoxForge\\.venv\\Scripts\\python.exe",
      "args": ["-X", "utf8", "-m", "voxforge.mcp_server"],
      "cwd": "C:\\AvenoxBrain\\Projects\\VoxForge"
    }
  }
}
```

İstemciniz `cwd` alanını desteklemiyorsa `env` içine `"PYTHONPATH": "C:\\AvenoxBrain\\Projects\\VoxForge"` ekleyin. Bağlantı stdio ile kurulur, ağ kapısı açılmaz.

Taşınabilir pakette `mcp` yoktur; MCP yalnız kaynak klasörden kullanılır.
