# Keystore rilis (terenkripsi)

`gigacam-release.jks.enc` adalah keystore penandatangan APK rilis GigaCam,
**disimpan terenkripsi** — bukan `.jks` terbuka.

- Algoritma: AES-256-CBC, PBKDF2 200.000 iterasi, salt acak.
- Sertifikat: `CN=GigaCam, O=GigaCam, C=ID`, RSA 4096, berlaku
  sampai 23 Maret 2054.
- Sidik jari SHA-256:
  `FF:83:75:45:6C:BB:F2:33:F0:FA:B4:ED:0B:96:A5:04:72:11:7B:B2:E0:94:04:77:F9:B6:35:1F:9B:BB:91:3F`

## Kunci pembuka

Passphrase enkripsi dan password keystore **tidak ada di repo**. Ketiganya
adalah Actions secret repositori ini:

| Secret | Fungsi |
|---|---|
| `GIGACAM_KEYSTORE_PASSPHRASE` | membuka `gigacam-release.jks.enc` |
| `GIGACAM_STORE_PASSWORD` | password keystore |
| `GIGACAM_KEY_PASSWORD` | password key (alias `gigacam`) |

Workflow `.github/workflows/release.yml` membuka berkas ini hanya di dalam
runner, memverifikasinya dengan `keytool`, lalu menghapusnya bersama runner.

## Membuka secara lokal

```bash
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -in keystore/gigacam-release.jks.enc \
  -out android/keystore/gigacam-release.jks \
  -pass env:GIGACAM_KEYSTORE_PASSPHRASE
```

Lalu buat `android/keystore.properties`:

```properties
storeFile=keystore/gigacam-release.jks
storePassword=<GIGACAM_STORE_PASSWORD>
keyAlias=gigacam
keyPassword=<GIGACAM_KEY_PASSWORD>
```

Keduanya diabaikan git, sehingga `android/build_apk.bat` akan menandatangani APK
dengan kunci rilis tanpa pernah menyentuh repo.

## Penting

- **Simpan cadangan keystore dan password-nya di luar GitHub.** APK yang sudah
  terpasang di HP hanya bisa diperbarui dengan kunci yang sama; kalau kunci
  hilang, pengguna harus mencopot aplikasi lalu memasang ulang.
- Bila repositori ini suatu saat dijadikan publik, berkas `.enc` ikut terlihat.
  Passphrase-nya tetap rahasia, tetapi rotasi kunci lebih aman.

## Riwayat kunci

Kunci ini dibuat ulang pada rilis **v1.1.0**, saat aplikasi berganti nama dari
"Giga MasterCam" menjadi **GigaCam** (subjek sertifikat menjadi
`CN=GigaCam, O=GigaCam, C=ID`). APK v1.0.1 ditandatangani kunci lama, sehingga
APK lama dan baru tidak bisa saling memperbarui — pasang sekali lagi bila masih
ada APK lama di HP. Passphrase dan password tidak berubah, jadi Actions secret
tetap sama dan workflow tidak perlu diubah.
