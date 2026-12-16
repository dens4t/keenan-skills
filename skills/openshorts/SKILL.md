---
name: local-openshorts
description: Turn a long video (podcast, webinar, stream, interview) into vertical 9:16 clips with subtitles for TikTok, Instagram Reels and YouTube Shorts via OpenShorts (hosted MCP/cloud or self-hosted). Use when the user asks to clip a long video into shorts, find the best moments of a video, re-cut a clip, restyle captions, or automate a clipping pipeline — e.g. "clip this podcast episode into Shorts" or "buatkan klip dari video ini".
---

# OpenShorts (local hub)

OpenShorts adalah AI clip generator open source (MIT) — alternatif OpusClip.
Satu job: video long-form masuk, klip vertikal 9:16 (15–60 detik) dengan subtitle
bakar + reframe pelacakan wajah keluar. File skill upstream di
`skills/openshorts/` adalah **verbatim dari repo `mutonby/openshorts`** (commit
`4778676849f1c3a8e9330871f77d961b2befc9a7`, 10 Nov 2026, 7.641 star, MIT) dan
**tidak diedit**. Baca `skills/openshorts/SKILL.md` + `reference.md` sebelum
memakai. Aplikasi servernya sendiri (180 MB) **tidak** ikut disalin dan tidak
dijalankan di VM ini — yang dipasang hanya skill-nya (dokumen + skema API/MCP).

Scan keamanan 11 Nov 2026 (SkillSpector NVIDIA --no-llm + grep manual, laporan
di `~/workspace/openshorts-scan/`): skor mentah 100/100 CRITICAL seperti biasa
untuk repo aplikasi besar, tapi triase manual menemukan **tidak ada prompt
injection aktif, tidak ada kredensial hardcoded, tidak ada curl|sh, tidak ada
rm -rf berbahaya, tidak ada zero-width unicode, tidak ada base64 blob panjang**.
Satu CRITICAL dan sebagian besar HIGH adalah false positive / kode defensif
(lihat `SCAN.md`). Keputusan: **dipasang sebagai skill dokumen saja**.

## Kapan auto-invoke

- User minta klip video long-form jadi Shorts/Reels/TikTok 9:16.
- User minta cari momen terbaik, re-cut klip, ganti gaya subtitle, atau
  publish klip ke sosmed.
- Jangan auto-invoke untuk video cerita animasi / explainer buatan sendiri —
  itu ranah `story-animator` / Remotion lokal.

## Dua cara pakai (pilih yang tersedia)

### A. Hosted cloud / MCP (butuh akun pengguna)

- Endpoint MCP: `https://mcp.openshorts.app/mcp` (Streamable HTTP, OAuth 2.1,
  dynamic client registration — **tanpa API key di disk**). Terverifikasi hidup
  11 Nov 2026: GET mengembalikan 405 `Allow: POST`; POST initialize tanpa
  auth tidak mengembalikan sesi (auth-gated). **Belum ada akun / belum login —
  JANGAN login sendiri; akun dibuat pengguna.**
- Alternatif REST: `https://api.openshorts.app` dengan API key `osk_...` dari
  halaman akun (juga butuh pengguna; key tidak pernah ditulis di file/chat).
- Tools MCP: `process_video`, `create_upload`, `get_job_status`, `list_clips`,
  `get_quota`, `add_subtitles`, `recut_clip`, `publish_clip`.
- Alur: `get_quota` dulu → `process_video` (async, polling 30–60 detik atau
  webhook) → `list_clips` → `publish_clip` (lihat detail di skill upstream).
- Harga cloud (per README upstream, Okt 2026): gratis 20 menit/bulan dengan
  watermark; berbayar dari $12/bulan (100 menit, tanpa watermark). Satu job
  memakan durasi sumber dibulatkan ke atas, minimal 1 menit. HTTP 402
  `quota_exceeded` = berhenti, jangan retry / jangan pecah video.
- CLI: `uvx openshorts process <url> --wait` (butuh `OPENSHORTS_API_KEY`).

### B. Self-host via Docker (gratis, tapi TIDAK bisa di VM ini)

- `git clone https://github.com/mutonby/openshorts.git && docker compose up --build`,
  dashboard di `http://localhost:5175`, MCP di `http://localhost:8000/mcp`
  (tanpa key). Butuh Docker + 8 GB RAM + Gemini API key (moment picker) atau
  LLM lokal via Ollama (`LLM_BASE_URL`); ElevenLabs key hanya untuk dubbing,
  fal.ai hanya untuk AI Shorts.
- **Status VM ini (11 Nov 2026): `docker` TIDAK terpasang — self-host tidak
  bisa dijalankan di sini.** Opsi: jalankan di laptop pengguna (Hackintosh, ada
  GPU) atau pakai cloud (cara A). Jangan install Docker di VM tanpa izin pengguna.

## Aturan lokal (wajib, proyek clipper pengguna)

1. **Hanya klip materi yang ada izinnya.** Untuk kampanye Content Rewards
   (mis. Michael Sartain's Clipper Army): hanya footage dari folder/brief
   kampanye yang sudah di-join pengguna, hanya platform yang dibayar kampanye,
   dan hanya setelah pengguna join kampanye itu. Jangan klip episode podcast
   Sartain (atau podcast lain) sebelum join resmi.
2. **Jangan posting tanpa izin pengguna.** `publish_clip` itu publik dan tidak
   bisa dibatalkan — konfirmasi platform + caption + judul ke pengguna dulu,
   setiap kali.
3. **Jangan klaim penghasilan di judul/caption.** Kampanye finansial melarang
   klaim penghasilan / janji return; wajib disclosure paid-promotion yang
   jelas di dalam video, bukan hanya di deskripsi.
4. **Jangan pakai uang tanpa izin.** Batas Rp0: jangan upgrade plan, jangan
   beli menit, jangan isi API key berbayar. Free tier saja sampai pengguna bilang.
5. **Hak cipta:** hanya submit video yang pengguna punya haknya / yang diizinkan
   kampanye (`confirm_rights`). Musik intro / lagu di dalam episode bisa
   tetap kena Content ID dari pemilik lain — itu di luar kendali skill ini.
6. **Kualitas:** `needs_confirmation` (resolusi sumber di bawah quality gate)
   = tanya pengguna dulu, jangan resubmit otomatis dengan `force_low_quality`.
   Klip 30–60 detik, hook di 2 detik pertama, subtitle terbaca.

## Fallback lokal (kalau OpenShorts belum bisa dipakai)

- Potong manual dengan ffmpeg + faster-whisper (pola `story-animator`):
  transkrip → pilih momen → `ffmpeg` crop 9:16 + subtitle bakar → Remotion
  bila perlu grafis. Ini yang dipakai untuk video Gibran
  (`~/workspace/gibran-impeachment-reels/`) dan sudah terbukti jalan di VM.
- Jangan jadikan fallback sebagai alasan untuk mengklip materi tanpa izin —
  aturan 1–5 tetap berlaku.

## Yang belum teruji (jujur)

- Belum ada satu pun job klip OpenShorts yang benar-benar dijalankan:
  cloud butuh akun + menit pengguna, self-host butuh Docker (tidak ada di VM).
  Yang terverifikasi: endpoint MCP hidup + auth-gated, skill upstream
  verbatim, scan keamanan lolos triase.
- Uji pertama yang disarankan (setelah pengguna buat akun / join Sartain):
  1 video pendek lokal yang sudah ada (mis. `~/workspace/duri-episode-01/out/film.mp4`)
  diproses jadi 1 klip 9:16 — BUKAN episode Sartain.

## Available connectors

- [OpenShorts](~/workspace/custom-connectors/custom.openshorts/CONNECTOR.md)
