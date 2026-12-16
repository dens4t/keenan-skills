#!/usr/bin/env python3
"""Bagi nominal rupiah menjadi N bagian acak sesuai aturan pengguna.

Aturan:
- Setiap bagian < Rp500.000 (tidak boleh tepat 500.000)
- Tidak ada nilai sama secara berturut-turut
- Kelipatan 100
- Jumlah bagian minimum = ceil(total / 499.999)
- Kalau rata-rata bagian mepet plafon (> Rp450.000), jumlah bagian otomatis
  ditambah ~1,5x sampai rata-rata <= Rp450.000, supaya nilai tersebar dan
  skrip tidak macet (perbaikan 25 Nov 2026 atas kasus Rp6.480.000 yang
  menggantung pada 24 Nov 2026).

Usage: python3 bagi.py <nominal>
Contoh: python3 bagi.py 5640000
"""
import math
import random
import re
import sys

MAX_BAGIAN = 499_900
MIN_BAGIAN = 100_000


def parse_nominal(s):
    s = re.sub(r"[^\d]", "", s)
    if not s:
        raise ValueError("Nominal tidak valid")
    return int(s)


def bagi(total, seed=None):
    if total <= 0:
        raise ValueError("Nominal harus positif")
    n = max(1, math.ceil(total / 499_999))
    # Rata-rata mepet plafon (>450rb) bikin band nilai sempit dan skrip macet
    # (Rp6.480.000 -> rata-rata Rp498.462, menggantung 24 Nov 2026): tambah
    # bagian ~1,5x sampai rata-rata <= Rp450.000, sesuai aturan wider spread
    # di SKILL.md dan preferensi pengguna 24 Nov 2026 (nilai disebar, jangan
    # menempel di Rp49x.xxx).
    while n > 1 and total / n > 450_000:
        n = math.ceil(n * 1.5)
    if seed is not None:
        random.seed(seed)

    # kasus khusus: nominal sudah < 500.000 -> 1 bagian apa adanya
    if n == 1:
        return [total]

    # batas bawah dinamis agar distribusi merata
    low_bound = max(MIN_BAGIAN, total // n - 30_000)
    high_bound = min(MAX_BAGIAN, total // n + 30_000)
    if low_bound > high_bound:
        low_bound, high_bound = MIN_BAGIAN, MAX_BAGIAN

    for _attempt in range(200):
        parts = []
        sisa = total
        ok = True
        for i in range(n - 1):
            remaining = n - 1 - i
            lo = max(low_bound, sisa - remaining * high_bound)
            hi = min(high_bound, sisa - remaining * low_bound)
            lo = (lo + 99) // 100 * 100
            hi = hi // 100 * 100
            if lo > hi:
                ok = False
                break
            # Pilih satu nilai yang feasible; dibatasi 200 percobaan supaya
            # tidak menggantung selamanya saat satu-satunya nilai yang
            # mungkin sama dengan bagian sebelumnya (penyebab macet 24 Nov).
            chosen = None
            for _sel in range(200):
                v = random.randrange(lo, hi + 1, 100)
                if parts and v == parts[-1]:
                    continue
                s2 = sisa - v
                if s2 < remaining * low_bound or s2 > remaining * high_bound:
                    continue
                chosen = v
                break
            if chosen is None:
                ok = False
                break
            parts.append(chosen)
            sisa -= chosen
        if not ok:
            continue
        last = sisa
        if last < 100 or last > 499_999 or last % 100 != 0:
            continue
        if parts and last == parts[-1]:
            continue
        parts.append(last)
        if sum(parts) == total and all(p < 500_000 for p in parts):
            return parts
    raise RuntimeError("Gagal membagi nominal setelah 200 percobaan")


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 bagi.py <nominal>", file=sys.stderr)
        sys.exit(1)
    total = parse_nominal(sys.argv[1])
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else None
    parts = bagi(total, seed)
    for i, p in enumerate(parts, 1):
        print(f"{i}. Rp{p:,}".replace(",", "."))
    print(f"Total: Rp{total:,}".replace(",", "."))


if __name__ == "__main__":
    main()
