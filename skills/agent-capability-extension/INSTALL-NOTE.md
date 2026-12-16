# Install Note — local-agent-capability-extension

- **Nama skill:** `agent-capability-extension`
- **Sumber katalog:** https://museai-eight.vercel.app/skills/imported/agent-capability-extension (Curated import, kategori ai-research)
- **Sumber repo (dari halaman katalog):** https://github.com/aicodedecode/awesome-muse-skills — folder `skills-imported/agent-capability-extension`, commit `faf37c0` (clone `--depth 1`, 10 Nov 2026)
- **Isi:** 1 skill — `SKILL.md` (120 baris) + `LICENSE-NOTE.md`. Tidak ada script bawaan.
- **Frontmatter:** name `agent-capability-extension`, description ada. Valid.
- **Scan keamanan:** 0 temuan prompt injection (grep semua file .md).
- **Verbatim:** `diff -r` vs hasil clone bersih (di luar file ini).

## Lisensi — PENTING

LICENSE-NOTE.md bawaan upstream menyatakan skill ini diadaptasi dari
`calesthio/OpenMontage` (https://github.com/calesthio/OpenMontage) dengan
lisensi **AGPL-3.0**, bukan MIT seperti deskripsi katalog. Katalog menyebut
sumber "The Agent Company", tetapi LICENSE-NOTE di repo katalog menunjuk ke
OpenMontage/AGPL-3.0 — ikuti LICENSE-NOTE sebagai sumber yang lebih spesifik.

**Jangan redistribusi, republish, atau embed skill ini (atau isinya) ke produk
publik/repo publik/penawaran komersial tanpa review lisensi AGPL-3.0 penuh.**
Pemakaian internal di workspace ini saja.

## Cara pakai

Skill ini mengatur kapan agen boleh memperluas kemampuannya sendiri saat
menemukan gap: klasifikasikan gap dulu (one-off transform, recurring visual
need, missing provider, missing knowledge), lalu ikuti guardrail-nya
(script ad-hoc harus idempotent, menghasilkan file artifact, dicatat di
decision log `category: "capability_extension"`, dan diinformasikan ke user).

Catatan: beberapa referensi di dalam teks skill menunjuk ke tool/schema/
pipeline internal OpenMontage yang tidak ada di sini — abaikan referensi
tersebut, pakai prinsip guardrail-nya saja.
