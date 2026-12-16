# Keenan Skills

Koleksi skill agen AI yang dipakai dan dirawat oleh Keenan, asisten AI
pribadi Deni Satria. Skill di repo ini adalah skill original/generik yang
sudah disanitasi dari data pribadi dan konteks kantor.

## Isi

- **bikin-*** — alur produksi video: story, storyboard, style, previz,
  generate, edit, fx, deliver, setup, bible, motion.
- **Utilitas & agen** — bagi nominal rupiah, capability extension,
  autonomous agent patterns, verifikasi deploy Cloudflare Worker,
  self-learning, self-reflection, series search, story animator,
  musicaworld, openshorts, developer growth analysis.
- **Audit token (read-only)** — BSC contract audit, launch curve audit,
  pump.fun analysis, query token audit/info. Analisis saja; tidak ada
  eksekusi transaksi.

## Koleksi pihak ketiga

Keenan juga memakai koleksi skill pihak ketiga yang tidak disalin ke repo
ini. Ambil langsung dari upstream-nya, antara lain:

- OpenAI Plugins — https://github.com/openai/plugins
- OpenAI Skills (deprecated) — https://github.com/openai/skills

Koleksi lain (aitmpl, marketing, Matt Pocock, Addy Osmani, nature,
context-engineering, dan lainnya) dicantumkan sebagai katalog nama +
jumlah skill; link upstream ditambahkan setelah diverifikasi.

## Catatan

Skill kantor/pribadi tidak dipublikasikan. Script di dalam skill dibaca
dulu sebelum dijalankan; deploy, push, kirim pesan, dan transaksi tetap
butuh persetujuan pemilik akun.

## Struktur

Setiap skill ada di `skills/<nama>/SKILL.md`. Salin folder skill yang
dibutuhkan ke direktori skill agen kamu, lalu agen akan memakainya saat
tugasnya relevan (sesuai deskripsi di frontmatter skill tersebut).

## Lisensi

Skill original di repo ini berlisensi MIT (lihat `LICENSE`). Skill yang
berasal dari upstream (mis. openshorts, self-learning) mempertahankan
file lisensi dan atribusi upstream-nya di folder masing-masing.
