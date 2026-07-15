# JadwalBot 🔔

Bot Telegram pengingat jadwal kuliah dengan **konfirmasi H-1** — dirancang untuk alur nyata
kelas kampus: admin kelas dapat kabar dari dosen sore hari, tinggal tap satu tombol,
seluruh grup langsung tahu besok kuliah **jadi, batal, atau diundur**.

## Alur Kerja

1. **Jam 18:00 (H-1)** — bot bertanya ke admin kelas untuk tiap kelas besok:
   _"Besok Sistem Terdistribusi jam 08:00 — jadi?"_ dengan tombol **[✅ Jadi] [❌ Batal] [🕐 Diundur]**
2. Admin tap tombol → status tersimpan → bot **mengumumkan otomatis ke grup kelas**
3. **Jam 06:30 (hari H)** — bot mengirim reminder pagi ke grup, kelas yang batal ditandai coret
4. Kelas yang belum dikonfirmasi tetap diingatkan dengan label _⚠️ belum dikonfirmasi_

## Mode Hybrid WhatsApp 📱

Grup kelas di WhatsApp? Tidak masalah — setiap kali admin selesai konfirmasi, bot langsung
mengirim **teks pengumuman berformat WhatsApp** (pakai `*tebal*` khas WA) dalam blok yang
tinggal **di-tap sekali untuk tersalin**, lalu tempel ke grup WA:

```
📢 *INFO KELAS 4D*
*Besok — Kamis, 16 Juli 2026*

✅ *Sistem Terdistribusi* — JADI, 09:00
❌ *Riset Operasional* — *BATAL*
🕐 *Prak. Sistem Terdistribusi* — diundur ke *15:00*
```

Bisa juga dipanggil manual kapan saja dengan `/salin` (besok) atau `/salin hariini`.
Judul pengumuman diatur lewat `NAMA_KELAS` di `.env`.

> Kenapa tidak bot WhatsApp langsung? API resmi WA tidak mendukung pengiriman ke grup,
> dan library tidak resmi berisiko membuat nomor diblokir permanen. Mode hybrid ini
> 100% aman dengan usaha ekstra ±5 detik.

## Perintah

| Perintah                              | Siapa | Fungsi                                        |
| ------------------------------------- | ----- | --------------------------------------------- |
| `/jadwal`                             | semua | Jadwal seminggu penuh                         |
| `/hariini` · `/besok`                 | semua | Kelas + status konfirmasi                     |
| `/salin` · `/salin hariini`           | semua | Teks pengumuman siap-tempel ke grup WA        |
| `/id`                                 | semua | Lihat ID Telegram (untuk setup admin)         |
| `/daftargrup`                         | admin | Daftarkan grup sebagai target pengumuman      |
| `/jadi` · `/batal [matkul]`           | admin | Konfirmasi kelas besok                        |
| `/undur [matkul] [jam]`               | admin | Undur kelas besok, mis. `/undur sistem 10:00` |
| `/info [pesan]`                       | admin | Broadcast bebas ke grup                       |
| `/tambah Hari;Jam;Matkul;Ruang;Dosen` | admin | Tambah jadwal                                 |
| `/hapus [id]`                         | admin | Hapus jadwal                                  |

## Setup (5 menit)

1. Chat **@BotFather** di Telegram → `/newbot` → salin token
2. ```bash
   git clone https://github.com/AndiRasyihan/jadwal-bot.git
   cd jadwal-bot
   pip install -r requirements.txt
   copy .env.example .env              # lalu isi BOT_TOKEN
   copy jadwal.example.json jadwal.json  # lalu isi jadwal kelasmu
   ```
3. Edit `jadwal.json` dengan jadwal kelasmu (hari: 0=Senin … 6=Minggu)
4. Jalankan: `python bot.py`
5. Chat bot → `/id` → masukkan ID-mu ke `ADMIN_IDS` di `.env` → restart bot
6. Tambahkan bot ke grup kelas → ketik `/daftargrup` di grup

> **Keamanan & privasi:** token bot (`.env`), jadwal kelasmu (`jadwal.json`), dan database
> (`*.db`) semuanya di-gitignore — tidak pernah ikut ke repository. Yang publik hanya
> kode dan file contoh.

## Teknologi

Python · [python-telegram-bot](https://python-telegram-bot.org/) (JobQueue) · SQLite · zona waktu WITA

## Hosting Gratis

- **Termux (HP Android bekas)**: `pkg install python && pip install -r requirements.txt && python bot.py`
- **PythonAnywhere / VPS**: jalankan sebagai proses always-on
- Selama proses hidup, jadwal konfirmasi & reminder berjalan otomatis

---

© 2026 Andi Rasyihan Jawahir
