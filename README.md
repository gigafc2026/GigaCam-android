# GigaCam — HP jadi webcam PC lewat Wi-Fi

Dua aplikasi yang bekerja berpasangan:

| Aplikasi | Platform | Fungsi |
|---|---|---|
| **GigaCam** | Windows (Python 3.10+) | Menerima streaming video dari **maksimal 8 HP**, menampilkan grid, dan mengalirkannya ke virtual camera PC |
| **GigaCam HP** | Android & iOS (halaman web yang disajikan master) | Menangkap kamera HP dan mengirim frame JPEG lewat Wi-Fi |

Slave dibuat sebagai **PWA** yang disajikan langsung oleh master, bukan aplikasi native.
Alasannya praktis: satu basis kode jalan di Android *dan* iOS tanpa Android Studio,
macOS, atau akun signing — dan `getUserMedia` di browser sudah memberi akses kamera
belakang/depan, ganti resolusi, dan torch pada kedua platform.

```
  HP Android/iOS                          PC Windows
┌──────────────────┐                  ┌────────────────────────────────────┐
│ Kamera → JPEG    │  WSS 8443 (LAN)  │ GigaCam (Python 3)         │
│ PWA /slave       │ ───────────────► │  ├─ HTTPS 8443: halaman + API      │
│ 24 fps, 720p     │   frame JPEG     │  ├─ WebSocket /ws: port yang sama  │
└──────────────────┘                  │  ├─ Hub: 8 slot, thread-safe       │
                                       │  ├─ UI Tkinter: grid 8 kamera      │
                                       │  ├─ /mjpeg/<slot>: stream HTTP     │
                                       │  └─ VirtualCamera → NV12           │
                                       │        ↓ shared memory             │
                                       │     OBS Virtual Camera (driver)    │
                                       │        ↓                           │
                                       │     Zoom / Teams / Chrome          │
                                       └────────────────────────────────────┘
```

## Kebutuhan

- Windows 10/11 + Python 3.10 atau lebih baru (tes di Python 3.15).
- HP dan PC di **jaringan Wi-Fi yang sama**.
- Untuk virtual camera: **OBS Studio** (gratis) — lihat bagian *Virtual camera*.

## Instalasi

```bash
python -m pip install -r requirements.txt
```

Atau langsung jalankan `run_master.bat` (memasang dependensi otomatis bila perlu).

## Menjalankan master

```bash
python -m master.main
# atau
run_master.bat
```

Jendela akan menampilkan **PIN 6 digit** dan URL untuk HP, misalnya:

```
 Halaman HP  : https://192.168.1.5:8443/
 PIN         : 481920
 Virtual cam : AKTIF (1280x720@30)
```

## Memakai HP

1. Sambungkan HP ke Wi-Fi yang sama dengan PC.
2. Di **aplikasi GigaCam HP**, ketuk **Cari PC otomatis** lalu pilih PC yang
   muncul — alamat terisi sendiri. Tanpa aplikasi (browser/iOS): buka
   `https://<ip-pc>:8443/` dan ketik alamatnya.
3. Browser menampilkan peringatan sertifikat (self-signed) → pilih
   **Lanjutan / Advanced → Lanjutkan**. Ini wajib: browser hanya memberi akses
   kamera pada HTTPS.
4. Masukkan PIN, tekan **Sambungkan**, lalu **Mulai kirim**.
5. Tile kamera muncul di jendela master. Ulangi untuk HP lain (maks. 8).

Klik tile (atau tombol `1`–`8`) untuk memilih kamera mana yang dikirim ke virtual camera.
Tombol **Cermin** membalik gambar (berguna untuk kamera depan), **PIN baru** mencabut
semua token lama.

Tombol **Zoom −** / **Zoom +** (atau tombol `+` / `-`, dan `0` untuk kembali ke 1×)
memperbesar gambar sampai 5× dengan memotong bagian tengah. Hasil zoom terlihat di
tile dan ikut terkirim ke virtual camera, jadi yang Anda lihat sama dengan yang
diterima Zoom/Teams.

## Virtual camera (wajib dibaca)

Windows **tidak** punya API user-mode untuk membuat perangkat kamera: setiap virtual
camera butuh driver. GigaCam memakai driver gratis standar industri —
**OBS Virtual Camera** — dengan menulis frame ke shared memory yang dibacanya
(protokol yang sama dengan OBS sendiri).

Sekali setup:

1. Pasang **OBS Studio** ([obsproject.com](https://obsproject.com)).
2. Buka OBS sekali, klik **Start Virtual Camera**, lalu tutup OBS.
   (Langkah ini yang mendaftarkan driver ke Windows.)
3. Jalankan GigaCam → status menjadi
   `Virtual camera menulis frame · 1280x720@30 …`.
4. Di Zoom / Teams / Google Meet / Chrome, pilih kamera **OBS Virtual Camera**.

Kalau OBS belum terpasang, aplikasi tetap berjalan normal (streaming + grid tetap
tampil). Status di bawah jendela akan memberi peringatan bahwa driver belum terdeteksi,
dan setiap kamera masih bisa dipakai lewat stream HTTP:

```
https://<ip-pc>:8443/mjpeg/0     ← stream kamera slot 1 (MJPEG)
```

URL itu bisa dibuka di browser/VLC dan dipakai di OBS — lihat bagian
*OBS: menyatukan kamera* di bawah. Untuk OBS, pakai alamat loopback tanpa TLS
(`http://127.0.0.1:8080/obs/<slot>`) karena OBS menolak sertifikat self-signed.

### Kenapa hanya satu perangkat kamera untuk 8 HP?

Master **menerima 8 stream sekaligus** (grid, statistik, rekaman, `/mjpeg/<slot>` per
kamera) dan sumber untuk virtual camera bisa diganti **seketika** saat mengklik tile.
Tapi Windows hanya punya satu device `OBS Virtual Camera`, sehingga aplikasi lain
(Zoom, dsb.) melihat satu kamera yang isinya kamera terpilih. Menampilkan 8 device
kamera terpisah ke aplikasi lain memerlukan satu driver per device — itu di luar
cakupan proyek ini (dan bukan sesuatu yang bisa dilakukan aplikasi user-mode).

## OBS: menyatukan kamera untuk live streaming

OBS dipakai sebagai **penyusun** (layout, overlay, transisi) sekaligus **penyiar**
(YouTube/Twitch). Setiap kamera sudah punya feed sendiri, jadi tidak perlu driver
tambahan dan tidak perlu mengubah master:

1. Jalankan master seperti biasa (HTTPS di 8443).
2. Di OBS: **Sources → + → Browser Source**, lalu buat satu sumber per kamera:

   ```
   http://127.0.0.1:8080/obs/0     ← kamera slot 1
   http://127.0.0.1:8080/obs/1     ← kamera slot 2   (… sampai /obs/7)
   ```

   Lebar 1280, tinggi 720, dan centang *Shutdown source when not visible* bila
   ingin menghemat CPU saat sumber disembunyikan.
3. Susun di scene: grid 2×4, 3×3, atau satu kamera penuh yang berganti-ganti.
4. **Start Streaming** ke YouTube/Twitch — atau **Start Virtual Camera** kalau
   hasil komposisinya mau dipakai di Zoom/Meet.

Daftar cepat feed yang tersedia: buka `http://127.0.0.1:8080/obs`.

Kenapa port 8080 tanpa TLS: OBS (FFmpeg/CEF) menolak sertifikat self-signed.
Karena itu `/obs/<slot>` dan `/mjpeg/<slot>` dilayani **tanpa enkripsi khusus
untuk 127.0.0.1 saja**; permintaan dari perangkat lain di jaringan tetap
dialihkan ke HTTPS. Feed ini tidak memuat token atau kredensial — hanya gambar
kamera, dan hanya bisa dibaca dari komputer itu sendiri.

Halaman `/obs/<slot>` memakai kanvas hitam (siap di-chroma-key), `object-fit:
contain` (tidak gepeng saat ukuran sumber berbeda), dan **menyambung ulang sendiri**
bila HP berhenti mengirim (server menutup stream setelah 30 detik tanpa frame).

## Opsi baris perintah

| Opsi | Default | Keterangan |
|---|---|---|
| `--pin 123456` | acak | PIN tetap untuk pairing |
| `--max-cameras N` | 8 | jumlah maksimal kamera (maks. 8) |
| `--http-port N` | 8443 (TLS) / 8080 | port halaman HP + REST API + WebSocket |
| `--width / --height` | 1280 / 720 | resolusi keluaran virtual camera (harus genap) |
| `--fps` | 30 | frame rate keluaran virtual camera |
| `--no-tls` | mati | sajikan HTTP biasa (kamera HP akan diblokir browser, hanya untuk debugging) |
| `--no-vcam` | mati | jangan aktifkan virtual camera |
| `--headless` | mati | tanpa jendela desktop (server saja) |
| `--no-discovery` | mati | matikan penemuan otomatis (HP harus mengisi alamat manual) |
| `--discovery-port N` | 47777 | port UDP untuk penemuan otomatis |

Contoh resolusi 1080p:

```bash
python -m master.main --width 1920 --height 1080 --fps 30
```

## Firewall

Saat pertama dijalankan, Windows akan bertanya. Izinkan `python.exe` pada
**Private network**. Bila perlu manual (PowerShell sebagai admin):

```powershell
netsh advfirewall firewall add rule name="GigaCam HTTPS" dir=in action=allow protocol=TCP localport=8443
netsh advfirewall firewall add rule name="GigaCam HTTP"  dir=in action=allow protocol=TCP localport=8080
netsh advfirewall firewall add rule name="GigaCam Discovery" dir=in action=allow protocol=UDP localport=47777
```

Hanya satu port TCP perlu dibuka (8443); WebSocket ikut di port itu. Port UDP
47777 hanya untuk penemuan otomatis — kalau diblokir, alamat bisa diisi manual.

### Kalau HP tidak bisa membuka halaman padahal master jalan

Aplikasi HP bisa mencari PC sendiri (**Cari PC otomatis**), tapi kalau jaringan
memblokir siaran UDP, alamat harus diisi manual. Periksa berurutan:

1. **Alamat yang dipakai bukan adapter virtual.** PC dengan WSL, Hyper-V,
   VMware/VirtualBox, atau VPN punya alamat tambahan (biasanya `172.x` atau
   `100.x`) yang tidak bisa dijangkau HP. Master mengurutkan alamat yang dipakai
   rute default lebih dulu dan menampilkan **Alamat lain** di konsol; coba
   alamat itu (`/api/status` juga memuat daftarnya di `urls.alternates`).
2. **Alamat `169.254.x` berarti PC belum dapat IP** dari Wi-Fi/LAN (APIPA).
   Sambungkan ulang jaringan PC; HP tidak akan pernah bisa membuka alamat itu.
3. **Port harus ditulis.** `https://192.168.1.5:8443/` — tanpa `:8443` browser
   menembak port 443 yang kosong. Aplikasi HP menambahkan `:8443` sendiri bila
   Anda hanya mengetik IP.
4. **Skema harus cocok dengan mode server.** Default master = HTTPS 8443.
   Kalau sertifikat gagal dibuat atau Anda memakai `--no-tls`, server jalan di
   HTTP 8080, jadi buka `http://<ip-pc>:8080/`; `https://…:8080` akan gagal
   karena port itu bukan TLS. Di mode HTTP, browser memblokir kamera — pakai
   aplikasi HP.
5. **Firewall Windows** mengizinkan `python.exe`/`GigaCam.exe` di jaringan
   *Private* (lihat bagian di atas).
6. **Wi-Fi tamu / AP isolation** memblokir HP→PC. Pakai SSID yang sama tanpa
   isolasi klien.
7. Tes cepat dari browser HP: buka `https://<ip-pc>:8443/health`. Jawaban
   `{"ok": true, ...}` berarti jaringan dan TLS sudah benar; kalau ini gagal,
   masalahnya jaringan/alamat, bukan halaman kamera.

## Sertifikat HTTPS

Master membuat sertifikat self-signed otomatis di `data/certs/` dan memperbaruinya
bila IP komputer berubah. Untuk menghilangkan peringatan browser dan mengaktifkan
instalasi PWA ("Add to Home screen") sepenuhnya:

1. Kirim `data/certs/gigacam-cert.pem` dari PC ke HP (kabel USB atau Google
   Drive), lalu pasang sebagai sertifikat tepercaya di HP. Server hanya
   menyajikan halaman kamera, jadi berkas `.pem` diambil dari folder `data`.
2. Android: **Settings → Security → Encryption & credentials → Install a certificate
   → CA certificate**.
3. iOS: kirim file ke HP, **Settings → Profile Downloaded → Install**, lalu
   **Settings → General → About → Certificate Trust Settings → aktifkan**.

## Cara kerja (ringkas)

**Protokol master ↔ HP**

| Endpoint / pesan | Isi |
|---|---|
| `GET /api/info` | versi, `maxCameras`, presets resolusi, `wsUrl` |
| `POST /api/pair` | `{pin, deviceId, name}` → `{token, wsUrl}` |
| UDP `:47777` `{"type":"discover"}` | penemuan otomatis: master menjawab `url`, `version`, `hostname`, `alternates` (tanpa PIN) |
| WS → `{"type":"hello","token":…}` | dibalas `{"type":"welcome","slot":n}` |
| WS binary | satu pesan = satu JPEG (maks. 8 MB) |
| `{"type":"bye"}` | HP berhenti dengan rapi |
| `GET /mjpeg/<slot>` | stream multipart MJPEG satu kamera |
| `GET /obs/<slot>` | halaman pembungkus feed untuk Browser Source OBS |

WebSocket dilayani di **port yang sama** dengan halaman (`/ws`), bukan port
terpisah. Ini disengaja: browser menganggap port berbeda sebagai origin TLS lain,
sehingga HP kedua dan berikutnya harus memercayai sertifikat self-signed sekali
lagi — dan sebagian browser (iOS Safari) menolaknya tanpa pesan yang jelas.
Dengan satu origin, sertifikat yang sudah diterima untuk halaman otomatis berlaku
untuk streaming.

Master menghitung fps/bitrate per kamera (jendela 2 detik), menandai kamera "macet"
setelah 3 detik tanpa frame, dan mengosongkan slot saat socket ditutup. Token disimpan
di memori (berlaku 12 jam) dan dicabut saat **PIN baru** ditekan. Slot dipakai ulang
bila HP yang sama menyambung kembali.

**Virtual camera** menulis ke file mapping `OBSVirtualCamVideo` dengan layout
`queue_header` milik OBS (80 byte: `write_idx`, `read_idx`, `state`, `offsets[3]`,
`type`, `cx`, `cy`, `interval`) dan frame **NV12** dalam ring 3 slot. Kalau ada proses
lain yang sedang memakai mapping tersebut, master melaporkannya alih-alih menimpanya.

## Tes

```bash
python -m pytest -q
```

63 tes, mencakup: slot & batas 8 kamera, pairing/PIN, detach-per-sesi, API REST,
kanal WebSocket end-to-end (termasuk penolakan token salah dan kamera ke-9),
jalur HTTPS/WSS dengan sertifikat asli, konversi NV12, dan — yang penting —
**protokol shared memory OBS diverifikasi oleh pembaca terpisah** yang menghitung
offset frame sendiri persis seperti driver OBS, bukan sekadar "tidak error".

## Performa terukur (PC uji, 720p, JPEG q62 ±438 KB)

| Tahap | Hasil |
|---|---|
| decode JPEG + konversi NV12 | **24,3 ms/frame → kapasitas ±41 fps** |
| keluaran virtual camera (loop 30 fps, 1 sumber 720p) | **±25 fps terukur** (sisipan decode 24 ms/frame) |
| bandwidth per HP (720p, 24 fps, q62) | ±3–10 Mbps tergantung isi gambar |

Uji beban dengan 8 HP belum dijalankan (butuh 8 perangkat sungguhan); bagian yang
diskrit dan state-nya sudah diuji di atas.

## Troubleshooting

| Gejala | Penyebab & solusi |
|---|---|
| HP: "Kamera belum bisa dipakai" | Halaman dibuka lewat `http://`. Pakai `https://<ip>:8443` dan terima peringatan sertifikat |
| PIN ditolak | PIN berubah (tombol **PIN baru**) atau beda PC. Muat ulang halaman HP |
| HP kedua/berikutnya gagal, pesan "Token tidak valid" | Token lama hangus setiap master dijalankan ulang. Tekan **Ganti PIN** di halaman HP atau masukkan PIN lagi |
| Browser Source OBS hitam terus | Pakai alamat loopback `http://127.0.0.1:8080/obs/<slot>`, bukan `https://` — OBS menolak sertifikat self-signed. Cek juga HP-nya masih mengirim (tile di master bergerak) |
| Tile tidak muncul | Cek Wi-Fi sama, firewall, dan `ws://`/`wss://` tidak diblokir. Lihat pesan di status bar master |
| "Virtual camera: DRIVER tidak terdeteksi" | Pasang OBS Studio, klik **Start Virtual Camera** sekali |
| "Virtual camera sedang dipakai proses lain" | OBS sedang streaming virtual camera. Hentikan dulu di OBS, atau tutup OBS |
| Kamera tidak muncul di Zoom | Pilih device `OBS Virtual Camera`; kalau Zoom sudah terbuka sebelum master jalan, tutup–buka Zoom |
| Gambar pucat/kontras aneh | Sumber mengirim warna limited-range; coba ganti kualitas di halaman HP |
| fps drop berat | Turunkan resolusi ke 480p / 15 fps, atau dekatkan HP ke router |
| Virtual camera hanya ±25 fps padahal diset 30 | Batas proses CPU (decode + NV12). Turunkan `--width/--height` ke 960×540 agar loop penuh 30 fps |

## Keamanan & batasan

- **LAN saja.** Tidak ada data yang dikirim ke internet; master hanya mendengarkan di
  jaringan lokal dan HP harus memasukkan PIN.
- Sertifikat self-signed: siapa pun di Wi-Fi yang sama bisa menerima peringatan
  sertifikat dan membuka halaman, jadi **PIN adalah gerbang utama**. Jangan pakai di
  Wi-Fi publik.
- HP harus tetap di foreground dengan layar menyala; slave meminta *wake lock*
  otomatis. Mengunci layar atau pindah aplikasi akan menghentikan kamera (perilaku
  browser di Android & iOS).
- iOS: izin kamera hanya muncul setelah tombol **Mulai kirim** ditekan (butuh gesture).
- Streaming memakai JPEG lewat WebSocket, bukan WebRTC: sederhana dan jalan di semua
  browser, dengan latensi khas ±100–250 ms. Untuk latensi <100 ms diperlukan WebRTC
  dan pensinyalan tambahan.

## Struktur proyek

```
master/
  main.py     entry point + argumen CLI + banner
  hub.py      registry 8 kamera, token pairing, statistik (thread-safe)
  server.py   HTTP/HTTPS + REST + MJPEG + rute /ws
  wsserver.py WebSocket RFC 6455 di port yang sama (satu origin TLS)
  vcam.py     penulis shared memory OBS Virtual Camera (NV12)
  frames.py   parse JPEG, letterbox, konversi NV12 (jalur cepat)
  tls.py      sertifikat self-signed untuk IP lokal
  ui.py       jendela Tkinter: grid 8 kamera + status
slave/
  index.html app.js style.css manifest.webmanifest sw.js icon.svg
tests/
  test_hub.py test_server.py test_tls.py test_vcam.py
  test_frames.py test_ui.py test_main.py
  test_slave_assets.py test_ws_protocol.py
run_master.bat
requirements.txt
build_exe.bat            skrip build exe (PyInstaller)
GigaCam.spec       resep build exe (aset, ikon, biner cryptography)
launcher.py              titik masuk untuk exe
assets/gigacam.ico ikon aplikasi
tools/make_icons.py      pembuat ikon (.ico + mipmap Android)
android/                 proyek Android: satu Activity Java, tanpa dependensi
dist/                    hasil build (tidak masuk repo)
release/                 exe + apk siap pakai
```

## Aplikasi siap pakai: `.exe` dan `.apk`

Dua artefak yang bisa langsung dipakai ada di `release/`:

| Berkas | Untuk | Cara pakai |
|---|---|---|
| `GigaCam.exe` | PC Windows | Klik dua kali. Data dan sertifikat dibuat otomatis di folder `data` sebelah exe. Tanpa perlu Python. |
| `GigaCam-1.2.1.apk` | HP Android | Pasang sekali per HP (sideload), lalu masukkan alamat PC. |

### Master sebagai exe

- Python, Pillow, numpy, cryptography, dan halaman HP semuanya terbungkus dalam
  satu file (~34 MB). Folder `master/` dan `slave/` tidak perlu ikut disalin.
- Data pengguna (sertifikat HTTPS) disimpan di `data\certs` **di samping exe**,
  bukan di folder sementara, supaya HP tidak perlu menerima sertifikat baru
  setiap program dijalankan.
- Opsi baris perintah tetap sama (`--pin`, `--http-port`, `--no-vcam`,
  `--headless`), misalnya dari Command Prompt:
  `"GigaCam.exe" --pin 123456`.
- Windows SmartScreen akan memperingatkan karena exe tidak ditandatangani secara
  komersial: pilih **More info → Run anyway**.

### Slave sebagai APK

APK `GigaCam` adalah pembungkus native dari halaman yang sama yang disajikan
master. Setelah tersambung, tampilannya — PIN, pilih kamera depan/belakang,
resolusi, kualitas, fps, statistik — identik dengan versi browser, karena memang
halaman itu yang berjalan di dalamnya.

Yang ditambahkan pembungkusnya:

- Menyimpan alamat PC (mis. `192.168.100.111:8443`), jadi aplikasi langsung
  tersambung saat dibuka. Tombol Back kembali ke layar alamat (ganti PC), Back
  lagi keluar.
- Meminta izin kamera/mikrofon sebagai aplikasi Android biasa, sekali saat
  pertama jalan.
- Menerima sertifikat HTTPS buatan master **hanya** untuk alamat yang Anda
  masukkan, bukan mematikan pemeriksaan sertifikat secara global.
- Layar tetap menyala selama streaming.

#### Memasang di HP

1. Pindahkan `GigaCam-1.2.1.apk` ke HP (kabel USB, Google Drive, atau
   `adb install GigaCam-1.2.1.apk`).
2. Buka berkasnya dan izinkan **Instal dari sumber tidak dikenal** untuk aplikasi
   pengelola berkas.
3. Buka **GigaCam**, isi alamat PC yang tertera di jendela master, tekan
   **Sambungkan**, lalu izinkan kamera.
4. Masukkan PIN, tekan **Sambungkan**, lalu **Mulai kirim**.

Syarat: HP dan PC di Wi-Fi yang sama dan master sedang berjalan. APK ini
ditandatangani debug key — cukup untuk dipasang sendiri, belum untuk Play Store.

### Membangun ulang

```bat
build_exe.bat            :: -> dist\GigaCam.exe
android\build_apk.bat    :: -> dist\GigaCam-1.2.1.apk
```

- **exe**: butuh Python **3.14** + PyInstaller; `build_exe.bat` memasang
  dependensinya sendiri. Python 3.15 belum dipakai karena freeze `cryptography`
  50 di sana gagal (`DLL load failed while importing _rust`) sehingga aplikasi
  diam-diam turun ke HTTP tanpa TLS.
- **APK**: butuh JDK 17+ (`JAVA_HOME`) dan Android SDK (`ANDROID_HOME`, default
  `D:\android-sdk`). `gradlew` sudah disertakan; proyeknya Java murni tanpa
  dependensi eksternal sehingga build cepat (~45 detik).

### Rilis otomatis di GitHub

`.github/workflows/release.yml` membangun kedua artefak di runner GitHub pada
setiap push ke `main`, dan menerbitkan **GitHub Release** (beserta
`SHA256SUMS.txt`) saat tag `v*` didorong:

```bash
git tag v1.2.1 && git push origin v1.2.1
```

**Keystore rilis tidak disimpan sebagai berkas terbuka.** Yang masuk repo hanya
`keystore/gigacam-release.jks.enc` — keystore terenkripsi AES-256 (PBKDF2,
200.000 iterasi). Kunci pembukanya ada di Actions secret, bukan di repo:

| Secret | Isi |
|---|---|
| `GIGACAM_KEYSTORE_PASSPHRASE` | passphrase untuk membuka `.jks.enc` |
| `GIGACAM_STORE_PASSWORD` | password keystore |
| `GIGACAM_KEY_PASSWORD` | password key (alias `gigacam`) |

Workflow membuka keystore ke `android/keystore/release.jks` hanya di dalam
runner, memeriksanya dengan `keytool`, lalu membangun APK. Cara membuka secara
lokal ada di `keystore/README.md`. Untuk build lokal bertanda tangan rilis,
taruh `.jks` asli di `android/keystore/` dan buat `android/keystore.properties`
(keduanya diabaikan git); tanpa itu `build_apk.bat` memakai debug key.

Sertifikat rilis — catat untuk verifikasi: `CN=GigaCam`, RSA 4096,
berlaku sampai 23 Maret 2054, `SHA256:
FF:83:75:45:6C:BB:F2:33:F0:FA:B4:ED:0B:96:A5:04:72:11:7B:B2:E0:94:04:77:F9:B6:35:1F:9B:BB:91:3F`.
Simpan keystore-nya: APK yang sudah terpasang hanya bisa diperbarui dengan kunci
yang sama.
