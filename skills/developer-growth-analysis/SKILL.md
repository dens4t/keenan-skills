---
name: local-developer-growth-analysis
description: Developer Growth Analysis — analyzes a developer's recent coding work from chat history to identify patterns, gaps, and learning opportunities, and produces a personalized growth report. Use when the user asks for feedback on their recent coding work, growth patterns, or areas to improve. Partially usable in Muse (see caveats).
---

# local-developer-growth-analysis

Hub lokal untuk skill `developer-growth-analysis` dari katalog museai-eight.

## Sumber

- Halaman katalog: https://museai-eight.vercel.app/skills/imported/developer-growth-analysis
- Repo sumber (tautan yang tercantum di halaman katalog): https://github.com/aicodedecode/awesome-muse-skills — jalur `skills-imported/developer-growth-analysis`
- Repo upstream asli yang diklaim katalog: chrisw68/Claude-Code-Skills (tautan langsung ke repo itu TIDAK tercantum di halaman katalog, jadi instalasi memakai salinan dari repo katalog)
- Commit terpasang: `faf37c0859ebf627bfcb5225e8057d088691e0ae` (2026-10-10, "Catalog 2,648: kw port on website + README counts")
- Lisensi: MIT (Copyright (c) 2026 Awesome Muse Skills contributors)

## Isi

- `skills/developer-growth-analysis/SKILL.md` — satu-satunya skill, verbatim dari sumber (322 baris). Frontmatter: name `developer-growth-analysis`, description lengkap. Scan keamanan 2026-11-10: 0 pola prompt injection.

## Cara pakai

Skill ini menganalisis riwayat chat coding 24–48 jam terakhir dalam 6 langkah: (1) baca chat history, (2) identifikasi pola kerja, (3) deteksi area perbaikan (3–5, spesifik dan berbasis bukti), (4) buat laporan pertumbuhan, (5) cari materi belajar dari HackerNews, (6) sajikan laporan lengkap, (7) kirim ke Slack DM pengguna. Pemicu: "Analyze my developer growth from my recent chats".

## Caveat (penting)

1. **Yang dianalisis adalah developer (pengguna), bukan perilaku agen itu sendiri.** Skill ini memberi umpan balik pertumbuhan coding pengguna dari riwayat kerjanya — bukan audit cara kerja dedek.
2. **Butuh Rube MCP / Slack yang belum tentu tersedia di Muse.** Langkah 5 (cari materi via Rube MCP) dan langkah 7 (kirim laporan ke Slack DM via Rube MCP) tidak bisa jalan tanpa koneksi Rube MCP + Slack. Langkah 1 juga membaca `~/.claude/history.jsonl` (format Claude Code), yang tidak ada di lingkungan Muse — analisis riwayat harus memakai sumber riwayat lain yang tersedia atau dilewati. Jadi di Muse skill ini hanya sebagian bisa dipakai: analisis pola + laporan masih bisa dilakukan dari konteks percakapan yang tersedia, pencarian materi belajar diganti dengan pencarian web biasa, dan pengiriman Slack diganti dengan penyampaian langsung di chat.

## Catatan instalasi

- Dipasang 2026-11-10 via sparse checkout repo katalog (hanya jalur skill yang diambil). File upstream tidak diedit (diff bersih).
- Tidak ada script bawaan yang dijalankan; instalasi hanya copy file + baca.
- File `~/.claude/history.jsonl` atau riwayat chat apa pun TIDAK dibaca selama instalasi.
