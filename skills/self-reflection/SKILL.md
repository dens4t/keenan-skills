---
name: local-self-reflection
description: Self-reflection skill (museai-eight Original, ai-research) — teach an agent to critique and improve its own outputs via reflection loops, Reflexion-style memory, and verbal reinforcement. Use after substantial work and before handing over complex tasks; keep the critic grounded in objective evidence.
---

# local-self-reflection

Hub lokal untuk skill **self-reflection** dari katalog "Awesome Muse Skills"
(museai-eight.vercel.app). Skill asli ditulis untuk Muse; dipasang di sini
sebagai salinan lokal verbatim.

- **Sumber katalog:** https://museai-eight.vercel.app/skills/self-reflection
- **Sumber GitHub:** https://github.com/aicodedecode/awesome-muse-skills
  (folder `skills/self-reflection`, Original, kategori ai-research)
- **Lisensi:** MIT (Copyright (c) 2026 Awesome Muse Skills contributors)
- **Commit:** `faf37c0` (sparse checkout, `--depth 1`, hanya folder skill)
- **Tanggal pasang:** 2026-11-10

## Isi

- `skills/self-reflection/SKILL.md` — satu-satunya skill (114 baris, frontmatter
  `name: self-reflection` + description + `category: ai-research`).
  Isinya: Overview, When to use, Core concepts (generator–critic split, grounded
  critique, Reflexion-style episodic memory, reflection depth, critic calibration,
  verbal reinforcement, self-consistency, termination signals), Practical workflow
  (7 langkah: generate → gather ground truth → critique → revise → loop dengan
  budget → persist lessons → measure delta) + checklist, Common pitfalls
  (8 jebakan: ungrounded self-grading, reflection theater, over-reflection,
  critic–generator collusion, unbounded lesson memory, no measurement, critic
  tanpa standar, reflecting on the wrong object).
- `LICENSE` — lisensi MIT repo sumber (disalin dari root repo).

## Cara pakai

- Auto-invoke (GLOBAL + DEFAULT, keputusan pengguna 10 Nov 2026): dipakai setelah
  pekerjaan substansial dan sebelum penyerahan akhir tugas kompleks — satu
  putaran kritik-perbaiki dengan kritik yang di-grounding bukti objektif
  (hasil tes, output tool, dokumen sumber), maksimal 1–3 ronde, berhenti saat
  kritik tidak menemukan masalah substantif.
- Aturan kunci: kritik harus di-grounding (bukan menilai "vibes" sendiri);
  revisi harus menjawab tiap poin kritik secara eksplisit; pelajaran yang
  berulang dipangkas berkala agar tidak memenuhi konteks.
- Biaya: refleksi menambah 2–4x token — ukur delta kualitas per ronde; kalau
  ronde ke-2+ tidak menambah apa-apa, kirim hasil ronde pertama.

## Catatan instalasi

- Diambil dari repo GitHub sumber (bukan copy-paste dari halaman katalog);
  isi SKILL.md identik dengan yang ditampilkan halaman katalog
  (diff bersih antara hasil clone dan folder terpasang).
- Scan keamanan: 0 prompt injection di semua file `.md`.
- Koreksi hitungan baris: laporan riset katalog menyebut "212 baris" — file
  SKILL.md sebenarnya 114 baris (angka 212 kemungkinan menghitung teks
  halaman katalog, bukan file SKILL.md).
- Tidak ada script bawaan yang dijalankan; instalasi hanya copy file + baca.
