"""JadwalBot — bot Telegram jadwal kuliah dengan konfirmasi H-1.

Alur utama:
  * Jam 18:00 (H-1) bot mengirim pertanyaan konfirmasi ke admin: besok jadi/batal/diundur?
  * Jawaban admin (tombol inline) disimpan sebagai override tanggal itu, lalu di-broadcast ke grup.
  * Jam 06:30 (hari H) bot mengirim reminder ke grup — hanya kelas yang tidak batal.

Jalankan:  python bot.py   (token & admin diatur di file .env)
"""

import html
import logging
import os
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import db

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Makassar"))
NAMA_KELAS = os.getenv("NAMA_KELAS", "Kelas")

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]
EMOJI = {"jadi": "✅", "batal": "❌", "undur": "🕐"}
RE_JAM = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("jadwalbot")

# admin yang sedang ditunggu balasan jam barunya: {user_id: (tanggal, jadwal_id)}
pending_undur: dict[int, tuple[str, int]] = {}


# ── Util ─────────────────────────────────────────────────────

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def _parse_jam_cfg(key: str, bawaan: str) -> time:
    h, m = (os.getenv(key, bawaan) or bawaan).split(":")
    return time(int(h), int(m), tzinfo=TZ)


def tanggal_besok() -> str:
    return (datetime.now(TZ) + timedelta(days=1)).date().isoformat()


def hari_dari_tanggal(iso: str) -> int:
    return datetime.fromisoformat(iso).weekday()


def fmt_kelas(k, ov=None) -> str:
    """Format satu kelas + status override-nya."""
    jam = k["jam"]
    label = ""
    if ov:
        if ov["status"] == "batal":
            label = " — ❌ BATAL"
        elif ov["status"] == "undur":
            jam = ov["jam_baru"] or jam
            label = f" — 🕐 DIUNDUR ke {jam}"
        else:
            label = " — ✅ jadi"
    else:
        label = " — ⚠️ belum dikonfirmasi"
    ruang = f" · {k['ruang']}" if k["ruang"] else ""
    dosen = f" · {k['dosen']}" if k["dosen"] else ""
    return f"• <b>{k['matkul']}</b> {jam}{ruang}{dosen}{label}"


def daftar_kelas_tanggal(iso: str) -> str:
    kelas = db.kelas_pada_hari(hari_dari_tanggal(iso))
    if not kelas:
        return ""
    ovs = db.overrides_tanggal(iso)
    return "\n".join(fmt_kelas(k, ovs.get(k["id"])) for k in kelas)


async def broadcast(context: ContextTypes.DEFAULT_TYPE, teks: str) -> bool:
    grup = db.get_config("group_chat_id")
    if not grup:
        return False
    await context.bot.send_message(int(grup), teks, parse_mode="HTML")
    return True


def keyboard_konfirmasi(tanggal: str, jadwal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Jadi", callback_data=f"conf:{tanggal}:{jadwal_id}:jadi"),
        InlineKeyboardButton("❌ Batal", callback_data=f"conf:{tanggal}:{jadwal_id}:batal"),
        InlineKeyboardButton("🕐 Diundur", callback_data=f"conf:{tanggal}:{jadwal_id}:undur"),
    ]])


# ── Teks siap-salin ke WhatsApp ──────────────────────────

def teks_wa(iso: str, label_hari: str = "") -> str:
    """Bangun teks pengumuman berformat WhatsApp (*tebal*, _miring_)."""
    d = datetime.fromisoformat(iso)
    kelas = db.kelas_pada_hari(d.weekday())
    judul = f"📢 *INFO {NAMA_KELAS.upper()}*\n*{label_hari}{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1]} {d.year}*\n"
    if not kelas:
        return judul + "\n🎉 Tidak ada kelas."
    ovs = db.overrides_tanggal(iso)
    baris = []
    for k in kelas:
        ov = ovs.get(k["id"])
        ruang = f" · {k['ruang']}" if k["ruang"] else ""
        if ov and ov["status"] == "batal":
            baris.append(f"❌ *{k['matkul']}* — *BATAL*")
        elif ov and ov["status"] == "undur":
            baris.append(f"🕐 *{k['matkul']}* — diundur ke *{ov['jam_baru']}*{ruang}")
        elif ov:
            baris.append(f"✅ *{k['matkul']}* — JADI, {k['jam']}{ruang}")
        else:
            baris.append(f"⚠️ *{k['matkul']}* {k['jam']}{ruang} — _belum dikonfirmasi_")
    return judul + "\n" + "\n".join(baris)


async def kirim_salinan_wa(context: ContextTypes.DEFAULT_TYPE, chat_id: int,
                           iso: str, label_hari: str = ""):
    """Kirim blok teks WA ke chat — di Telegram, blok <pre> tinggal di-tap untuk tersalin."""
    isi = html.escape(teks_wa(iso, label_hari))
    try:
        await context.bot.send_message(
            chat_id,
            f"📋 Tap teks di bawah untuk menyalin, lalu tempel ke grup WA:\n\n<pre>{isi}</pre>",
            parse_mode="HTML",
        )
    except Exception as e:
        log.warning("Gagal kirim salinan WA ke %s: %s", chat_id, e)


# ── Command umum ─────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Halo! Aku <b>JadwalBot</b> — pengingat jadwal kuliah dengan konfirmasi H-1.\n\n"
        "📋 <b>Semua orang:</b>\n"
        "/jadwal — jadwal seminggu\n"
        "/hariini — kelas hari ini + status\n"
        "/besok — kelas besok + status\n"
        "/salin — teks pengumuman siap-tempel ke grup WA\n"
        "/id — lihat ID Telegram-mu\n\n"
        "🛡️ <b>Khusus admin:</b>\n"
        "/daftargrup — jadikan grup ini target pengumuman\n"
        "/jadi /batal — konfirmasi kelas besok\n"
        "/undur [matkul] [jam] — undur kelas besok\n"
        "/info [pesan] — broadcast pesan ke grup\n"
        "/tambah Hari;Jam;Matkul;Ruang;Dosen — tambah jadwal\n"
        "/hapus [id] — hapus jadwal (lihat id di /jadwal)",
        parse_mode="HTML",
    )


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    await update.message.reply_text(
        f"ID kamu: <code>{u.id}</code>\n(masukkan ke ADMIN_IDS di file .env untuk jadi admin)",
        parse_mode="HTML",
    )


async def cmd_jadwal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.semua_jadwal()
    if not rows:
        await update.message.reply_text("Jadwal masih kosong. Admin bisa /tambah.")
        return
    baris = ["📅 <b>Jadwal Kuliah Mingguan</b>\n"]
    for h in range(7):
        kelas = [r for r in rows if r["hari"] == h]
        if not kelas:
            continue
        baris.append(f"<b>{HARI[h]}</b>")
        for k in kelas:
            ruang = f" · {k['ruang']}" if k["ruang"] else ""
            baris.append(f"  <code>#{k['id']}</code> {k['jam']} {k['matkul']}{ruang}")
    await update.message.reply_text("\n".join(baris), parse_mode="HTML")


async def _kirim_status_hari(update: Update, iso: str, judul: str):
    isi = daftar_kelas_tanggal(iso)
    if not isi:
        await update.message.reply_text(f"{judul}: tidak ada kelas. 🎉")
        return
    await update.message.reply_text(f"📌 <b>{judul}</b>\n{isi}", parse_mode="HTML")


async def cmd_hariini(update: Update, context: ContextTypes.DEFAULT_TYPE):
    iso = datetime.now(TZ).date().isoformat()
    await _kirim_status_hari(update, iso, f"Hari ini ({HARI[hari_dari_tanggal(iso)]})")


async def cmd_besok(update: Update, context: ContextTypes.DEFAULT_TYPE):
    iso = tanggal_besok()
    await _kirim_status_hari(update, iso, f"Besok ({HARI[hari_dari_tanggal(iso)]})")


async def cmd_salin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Teks pengumuman siap-tempel ke grup WhatsApp. /salin = besok, /salin hariini = hari ini."""
    if context.args and context.args[0].lower() in ("hariini", "ini", "today"):
        iso, label = datetime.now(TZ).date().isoformat(), ""
    else:
        iso, label = tanggal_besok(), "Besok — "
    await kirim_salinan_wa(context, update.effective_chat.id, iso, label)


# ── Command admin ────────────────────────────────────────────

async def _tolak_nonadmin(update: Update) -> bool:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Maaf, perintah ini khusus admin kelas. 🙏")
        return True
    return False


async def cmd_daftargrup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _tolak_nonadmin(update):
        return
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        await update.message.reply_text("Jalankan perintah ini di dalam grup kelas.")
        return
    db.set_config("group_chat_id", str(chat.id))
    await update.message.reply_text("✅ Grup ini terdaftar sebagai target pengumuman JadwalBot!")


def _cari_kelas_besok(kata: str | None):
    """Cari kelas besok; jika kata None dan kelas cuma satu, pakai itu."""
    kelas = db.kelas_pada_hari(hari_dari_tanggal(tanggal_besok()))
    if not kelas:
        return None, "Besok tidak ada kelas."
    if kata:
        cocok = [k for k in kelas if kata.lower() in k["matkul"].lower()]
        if not cocok:
            return None, f"Tidak ada kelas besok yang cocok dengan '{kata}'."
        if len(cocok) > 1:
            return None, "Kata kunci cocok dengan lebih dari satu kelas, perjelas lagi."
        return cocok[0], None
    if len(kelas) == 1:
        return kelas[0], None
    return None, "Besok ada beberapa kelas — sebutkan matkulnya, contoh: /batal sistem"


async def _konfirmasi_via_command(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                  status: str, jam_baru: str | None = None):
    if await _tolak_nonadmin(update):
        return
    kata = " ".join(context.args) if context.args else None
    if status == "undur" and context.args:
        # jam adalah argumen terakhir: /undur sistem 10:00
        if RE_JAM.match(context.args[-1]):
            jam_baru = context.args[-1].replace(".", ":")
            kata = " ".join(context.args[:-1]) or None
        else:
            await update.message.reply_text("Format: /undur [matkul] [jam], contoh: /undur sistem 10:00")
            return
    kelas, err = _cari_kelas_besok(kata)
    if err:
        await update.message.reply_text(err)
        return
    await _terapkan_konfirmasi(context, tanggal_besok(), kelas["id"], status,
                               jam_baru, update.effective_user.first_name,
                               update.effective_user.id)
    await update.message.reply_text("Siap, tersimpan & diumumkan ke grup. 👍")


async def cmd_jadi(update, context):
    await _konfirmasi_via_command(update, context, "jadi")


async def cmd_batal(update, context):
    await _konfirmasi_via_command(update, context, "batal")


async def cmd_undur(update, context):
    await _konfirmasi_via_command(update, context, "undur")


async def cmd_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _tolak_nonadmin(update):
        return
    if not context.args:
        await update.message.reply_text("Format: /info [pesan], contoh: /info Besok bawa laptop!")
        return
    pesan = " ".join(context.args)
    ok = await broadcast(context, f"📢 <b>Info dari admin:</b>\n{pesan}")
    await update.message.reply_text("Terkirim ke grup. ✅" if ok else "Grup belum terdaftar — jalankan /daftargrup di grup dulu.")


async def cmd_tambah(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _tolak_nonadmin(update):
        return
    teks = " ".join(context.args)
    bagian = [b.strip() for b in teks.split(";")]
    if len(bagian) < 3:
        await update.message.reply_text(
            "Format: /tambah Hari;Jam;Matkul;Ruang;Dosen\n"
            "Contoh: /tambah Senin;08:00;Sistem Terdistribusi;B203;Pak Andi"
        )
        return
    try:
        hari = HARI.index(bagian[0].capitalize())
    except ValueError:
        await update.message.reply_text(f"Hari tidak dikenal: {bagian[0]}. Pakai: {', '.join(HARI)}")
        return
    if not RE_JAM.match(bagian[1]):
        await update.message.reply_text("Jam tidak valid, contoh: 08:00")
        return
    jid = db.tambah_jadwal(hari, bagian[1].replace(".", ":"), bagian[2],
                           bagian[3] if len(bagian) > 3 else "",
                           bagian[4] if len(bagian) > 4 else "")
    await update.message.reply_text(f"✅ Tersimpan sebagai #{jid}: {HARI[hari]} {bagian[1]} {bagian[2]}")


async def cmd_hapus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _tolak_nonadmin(update):
        return
    if not context.args or not context.args[0].lstrip("#").isdigit():
        await update.message.reply_text("Format: /hapus [id] — lihat id di /jadwal")
        return
    jid = int(context.args[0].lstrip("#"))
    await update.message.reply_text("✅ Jadwal terhapus." if db.hapus_jadwal(jid) else "Id tidak ditemukan.")


# ── Konfirmasi (tombol & penerapan) ──────────────────────────

async def _terapkan_konfirmasi(context: ContextTypes.DEFAULT_TYPE, tanggal: str,
                               jadwal_id: int, status: str, jam_baru: str | None,
                               oleh: str, admin_id: int | None = None):
    db.set_override(tanggal, jadwal_id, status, jam_baru,
                    oleh, datetime.now(TZ).strftime("%H:%M"))
    k = db.get_jadwal(jadwal_id)
    hari = HARI[hari_dari_tanggal(tanggal)]
    if status == "batal":
        teks = f"📢 <b>{hari} besok</b>: ❌ <b>{k['matkul']}</b> BATAL\n<i>dikonfirmasi {oleh}</i>"
    elif status == "undur":
        teks = (f"📢 <b>{hari} besok</b>: 🕐 <b>{k['matkul']}</b> DIUNDUR ke <b>{jam_baru}</b>"
                f"\n<i>dikonfirmasi {oleh}</i>")
    else:
        ruang = f" · {k['ruang']}" if k["ruang"] else ""
        teks = (f"📢 <b>{hari} besok</b>: ✅ <b>{k['matkul']}</b> JADI, {k['jam']}{ruang}"
                f"\n<i>dikonfirmasi {oleh}</i>")
    await broadcast(context, teks)
    # kirim teks siap-salin WA ke admin yang barusan konfirmasi
    if admin_id:
        await kirim_salinan_wa(context, admin_id, tanggal, "Besok — ")


async def tombol_konfirmasi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_admin(q.from_user.id):
        await q.answer("Khusus admin kelas.", show_alert=True)
        return
    await q.answer()
    _, tanggal, jadwal_id, aksi = q.data.split(":")
    jadwal_id = int(jadwal_id)
    k = db.get_jadwal(jadwal_id)
    if not k:
        await q.edit_message_text("Jadwal ini sudah dihapus.")
        return
    if aksi == "undur":
        pending_undur[q.from_user.id] = (tanggal, jadwal_id)
        await q.edit_message_text(
            f"🕐 <b>{k['matkul']}</b> diundur — kirim jam barunya (contoh: <code>10:00</code>)",
            parse_mode="HTML",
        )
        return
    await _terapkan_konfirmasi(context, tanggal, jadwal_id, aksi, None,
                               q.from_user.first_name, q.from_user.id)
    await q.edit_message_text(
        f"{EMOJI[aksi]} <b>{k['matkul']}</b> ({k['jam']}) → <b>{aksi.upper()}</b> — "
        f"tersimpan & diumumkan ke grup.",
        parse_mode="HTML",
    )


async def teks_jam_undur(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in pending_undur:
        return
    teks = update.message.text.strip()
    if not RE_JAM.match(teks):
        await update.message.reply_text("Format jam tidak valid — contoh: 10:00")
        return
    tanggal, jadwal_id = pending_undur.pop(uid)
    jam_baru = teks.replace(".", ":")
    await _terapkan_konfirmasi(context, tanggal, jadwal_id, "undur",
                               jam_baru, update.effective_user.first_name, uid)
    await update.message.reply_text(f"🕐 Tersimpan — diundur ke {jam_baru} & diumumkan ke grup.")


# ── Job terjadwal ────────────────────────────────────────────

async def job_konfirmasi_h1(context: ContextTypes.DEFAULT_TYPE):
    """H-1 sore: tanya admin, besok jadi atau tidak (satu pesan per kelas)."""
    tanggal = tanggal_besok()
    kelas = db.kelas_pada_hari(hari_dari_tanggal(tanggal))
    if not kelas or not ADMIN_IDS:
        return
    hari = HARI[hari_dari_tanggal(tanggal)]
    for k in kelas:
        ruang = f" · {k['ruang']}" if k["ruang"] else ""
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    admin_id,
                    f"🔔 <b>Konfirmasi H-1</b>\nBesok <b>{hari}</b>: "
                    f"<b>{k['matkul']}</b> jam {k['jam']}{ruang}\n\nJadi atau tidak?",
                    parse_mode="HTML",
                    reply_markup=keyboard_konfirmasi(tanggal, k["id"]),
                )
            except Exception as e:  # admin belum pernah chat bot, dsb.
                log.warning("Gagal kirim konfirmasi ke %s: %s", admin_id, e)


async def job_reminder_pagi(context: ContextTypes.DEFAULT_TYPE):
    """Hari H pagi: reminder ke grup — kelas yang batal tidak ditampilkan sebagai jadi."""
    iso = datetime.now(TZ).date().isoformat()
    kelas = db.kelas_pada_hari(hari_dari_tanggal(iso))
    if not kelas:
        return
    ovs = db.overrides_tanggal(iso)
    aktif = [k for k in kelas if not (ovs.get(k["id"]) and ovs[k["id"]]["status"] == "batal")]
    batal = [k for k in kelas if ovs.get(k["id"]) and ovs[k["id"]]["status"] == "batal"]
    baris = [f"☀️ <b>Selamat pagi! Kuliah {HARI[hari_dari_tanggal(iso)]} ini:</b>"]
    baris += [fmt_kelas(k, ovs.get(k["id"])) for k in aktif]
    if batal:
        baris.append("")
        baris += [f"• <s>{k['matkul']} {k['jam']}</s> ❌ batal" for k in batal]
    if not aktif:
        baris = [f"😴 Semua kelas {HARI[hari_dari_tanggal(iso)]} ini <b>batal</b> — selamat menikmati hari!"]
    await broadcast(context, "\n".join(baris))


# ── Main ─────────────────────────────────────────────────────

def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN belum diisi — salin .env.example jadi .env lalu isi tokennya.")
    db.init()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("jadwal", cmd_jadwal))
    app.add_handler(CommandHandler("hariini", cmd_hariini))
    app.add_handler(CommandHandler("besok", cmd_besok))
    app.add_handler(CommandHandler("salin", cmd_salin))
    app.add_handler(CommandHandler("daftargrup", cmd_daftargrup))
    app.add_handler(CommandHandler("jadi", cmd_jadi))
    app.add_handler(CommandHandler("batal", cmd_batal))
    app.add_handler(CommandHandler("undur", cmd_undur))
    app.add_handler(CommandHandler("info", cmd_info))
    app.add_handler(CommandHandler("tambah", cmd_tambah))
    app.add_handler(CommandHandler("hapus", cmd_hapus))
    app.add_handler(CallbackQueryHandler(tombol_konfirmasi, pattern=r"^conf:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, teks_jam_undur))

    app.job_queue.run_daily(job_konfirmasi_h1, _parse_jam_cfg("JAM_KONFIRMASI", "18:00"),
                            name="konfirmasi_h1")
    app.job_queue.run_daily(job_reminder_pagi, _parse_jam_cfg("JAM_REMINDER", "06:30"),
                            name="reminder_pagi")

    log.info("JadwalBot berjalan (zona waktu %s)…", TZ)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
