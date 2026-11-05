# Keystore rilis (terenkripsi)

`gigacam-release.jks.enc` adalah keystore penandatangan APK rilis Giga MasterCam,
**disimpan terenkripsi** — bukan `.jks` terbuka.

- Algoritma: AES-256-CBC, PBKDF2 200.000 iterasi, salt acak.
- Sertifikat: `CN=Giga MasterCam, O=Giga MasterCam, C=ID`, RSA 4096, berlaku
  sampai 23 Maret 2054.
- Sidik jari SHA-256:
  `05:C0:97:F9:83:C2:2D:14:3A:1A:35:6B:A1:4F:47:D1:04:51:CE:4F:9D:CF:92:0B:36:A2:0B:13:EA:5E:E3:B1`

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
