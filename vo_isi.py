#!/usr/bin/env python3
"""
VO isi dengan suara clone Naufal (keputusan Naufal 18 dan 22 Des 2026: "cukup aku take hook dan CTA-nya saja").

Naufal hanya merekam PEMBUKA (hook) dan PENUTUP (CTA) dalam satu file kamera.mp4, dengan jeda diam ±2 detik di antaranya.
Bagian tengah dibuat di sini dengan suara clone (OmniVoice, gratis, CPU) lalu disambung:
    [pembuka asli] + [VO clone, gambar = frame terakhir pembuka yang ditahan; ditutup cover] + [penutup asli]
Hasilnya diperlakukan edit_reel.py persis seperti kamera.mp4 biasa (cover, subtitle, efek wajah tidak berubah).

Spec edits/<ID>.json (mode "talking_head"):
  "vo_isi": {
    "kalimat": [                       # satu kalimat pendek per item (6-14 kata), bahasa lisan, urut
      "Yang pertama, shots.so.",
      {"ucap": "Aku sharing di es-vi-o Indonesia.", "teks": "Aku sharing di SVO Indonesia."}   # ucap = ejaan untuk mesin, teks = subtitle
    ],
    "kecepatan": 1.1,                  # opsional: percepat ucapan clone bila video melewati batas 60 dtk
    "buka": [0.0, 4.2], "tutup": [7.0, 10.5],   # opsional (detik di kamera.mp4): pakai bila pemisahan otomatis salah / ada take ganda
    "ref": "rekaman/<ID>/ref.wav", "ref_teks": "..."   # opsional: suara acuan lain; bawaan = rekaman pembuka+penutup itu sendiri
  }
Suara acuan bawaan diambil dari rekaman hari itu, jadi warna suara dan ruangannya sama dan tidak ada sampel suara yang disimpan di repo.
Laporan: aset/<ID>/<ID>_vo.txt (naskah vs yang terdengar per kalimat). Hanya untuk suara Naufal sendiri dan naskah yang ia setujui.
Label AI wajib saat terbit (BRAND.md bagian 12).
"""
import os, re, subprocess, difflib
import numpy as np

SR = 24000
JEDA = 0.18          # jeda antar kalimat VO
TEPI = 0.28          # ruang sebelum/sesudah ucapan asli


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return r.stdout


def _norm(t):
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def _toks(t):
    return [w for w in t.replace("\n", " ").split() if _norm(w)]


def _mirip(a, b):
    return difflib.SequenceMatcher(None, " ".join(_norm(w) for w in _toks(a)), " ".join(_norm(w) for w in _toks(b))).ratio()


def _rms(x):
    if not len(x):
        return 0.0
    a = np.abs(x); v = x[a > 0.1 * (a.max() + 1e-9)]
    return float(np.sqrt(np.mean(v ** 2))) if len(v) else 0.0


def _fade(x, n=240):
    if len(x) > 2 * n:
        x = x.copy(); r = np.linspace(0, 1, n, dtype=np.float32)
        x[:n] *= r; x[-n:] *= r[::-1]
    return x


def _pangkas(x):
    idx = np.where(np.abs(x) > 0.012)[0]
    return x if not len(idx) else x[max(0, idx[0] - 600): idx[-1] + 1400]


def pisah(words, total, vo):
    """-> (tA, tB, i): pembuka = kata 0..i (berakhir tA), penutup = kata i+1.. (mulai tB)."""
    if vo.get("buka") and vo.get("tutup"):
        a0, a1 = map(float, vo["buka"]); b0, b1 = map(float, vo["tutup"])
        i = max([k for k, w in enumerate(words) if w["e"] <= a1 + 0.05] or [-1])
        return a0, a1, b0, b1, i
    if len(words) < 3:
        raise SystemExit("vo_isi: rekaman hampir tanpa ucapan; butuh PEMBUKA, jeda diam ±2 detik, lalu PENUTUP dalam satu file")
    gaps = [(words[k + 1]["s"] - words[k]["e"], k) for k in range(len(words) - 1)]
    g, i = max(gaps)
    if g < 0.7:
        raise SystemExit(f"vo_isi: tidak ketemu jeda antara PEMBUKA dan PENUTUP (jeda terpanjang {g:.2f} dtk). "
                         "Rekam ulang dengan diam ±2 detik di antaranya, atau isi vo_isi.buka/tutup (detik) di spec")
    pad = min(TEPI, g / 2 - 0.02)
    return max(0.0, words[0]["s"] - 0.35), words[i]["e"] + pad, words[i + 1]["s"] - pad, min(total, words[-1]["e"] + 0.45), i


def _muat_model():
    import torch
    from omnivoice import OmniVoice
    torch.set_num_threads(os.cpu_count() or 2)
    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    return OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=dev,
                                     dtype=torch.float16 if dev != "cpu" else torch.float32)


def susun(spec, P, tmp, out_dir, transcribe, prompt=None, model=None):
    """-> (path kamera gabungan, words di garis waktu gabungan, peringatan)"""
    import soundfile as sf
    vo = spec["vo_isi"]
    kal = [k if isinstance(k, dict) else {"ucap": k} for k in vo.get("kalimat", [])]
    kal = [k for k in kal if (k.get("ucap") or "").strip()]
    if not kal:
        raise SystemExit("vo_isi: 'kalimat' kosong")
    cam = P(spec["camera"])
    wav16 = os.path.join(tmp, "cam16.wav"); wav24 = os.path.join(tmp, "cam24.wav")
    _run(["ffmpeg", "-y", "-i", cam, "-vn", "-ac", "1", "-ar", "16000", wav16])
    _run(["ffmpeg", "-y", "-i", cam, "-vn", "-ac", "1", "-ar", str(SR), wav24])
    a_cam, _ = sf.read(wav24, dtype="float32")
    total = len(a_cam) / SR
    def dengar_(path):   # larik numpy, bukan path: tidak bergantung pada pustaka dekoder
        x, _ = sf.read(path, dtype="float32")
        return transcribe(x, prompt)
    words = dengar_(wav16)
    a0, tA, tB, b1, i = pisah(words, total, vo)
    warns = []
    buka = [w for w in words[: i + 1] if w["s"] >= a0 - 0.05]
    tutup = [w for w in words[i + 1:] if w["e"] <= b1 + 0.05]
    if len(buka) < 2 or len(tutup) < 2:
        warns.append(f"vo_isi: pembuka {len(buka)} kata, penutup {len(tutup)} kata; cek pemisahan (isi vo_isi.buka/tutup bila salah)")
    A = a_cam[int(a0 * SR): int(tA * SR)]; B = a_cam[int(tB * SR): int(b1 * SR)]

    # suara acuan: rekaman hari itu (pembuka, ditambah penutup bila pendek), kecuali spec menunjuk file lain
    if vo.get("ref"):
        ref, ref_teks = P(vo["ref"]), vo.get("ref_teks", "")
    else:
        r = A if len(A) / SR >= 5 else np.concatenate([A, np.zeros(int(0.3 * SR), np.float32), B])
        rw = buka if len(A) / SR >= 5 else buka + tutup
        r = r[: 14 * SR]
        ref = os.path.join(tmp, "ref.wav"); sf.write(ref, r, SR)
        ref_teks = " ".join(w["w"] for w in rw)

    model = model or _muat_model()
    kw = {"speed": float(vo["kecepatan"])} if vo.get("kecepatan") else {}   # mis. 1.1 bila DURASI lewat batas
    lap, potong, vwords, t = [], [], [], TEPI
    for n, k in enumerate(kal, 1):
        ucap, teks = k["ucap"].strip(), (k.get("teks") or k["ucap"]).strip()
        terbaik = None
        for coba in range(2):   # hasil model tidak selalu sama: ulang sekali bila ucapan melenceng dari naskah
            au = np.asarray(model.generate(text=ucap, language="id", ref_audio=ref, ref_text=ref_teks, **kw)[0], dtype=np.float32)
            au = _pangkas(au)
            p = os.path.join(tmp, f"vo{n}.wav")
            sf.write(p, au, SR)
            p16 = os.path.join(tmp, f"vo{n}_16.wav")
            _run(["ffmpeg", "-y", "-i", p, "-ac", "1", "-ar", "16000", p16])
            ww = dengar_(p16)
            dengar = " ".join(w["w"] for w in ww)
            skor = max(_mirip(dengar, teks), _mirip(dengar, ucap))
            if terbaik is None or skor > terbaik[0]:
                terbaik = (skor, au, ww, dengar)
            if skor >= 0.8:
                break
        skor, au, ww, dengar = terbaik
        tk = _toks(teks)
        if len(ww) == len(tk):                       # jumlah kata sama: subtitle memakai ejaan naskah, waktunya dari ucapan
            sw = [{"w": tk[j], "s": ww[j]["s"], "e": ww[j]["e"]} for j in range(len(tk))]
        elif "teks" in k or skor < 0.8 or not ww:     # naskah sengaja beda ejaan / ucapan melenceng: sebar kata naskah menurut panjangnya
            s0 = ww[0]["s"] if ww else 0.05; e0 = ww[-1]["e"] if ww else len(au) / SR
            pj = np.cumsum([0] + [len(x) + 1 for x in tk]); pj = pj / pj[-1]
            sw = [{"w": tk[j], "s": s0 + (e0 - s0) * pj[j], "e": s0 + (e0 - s0) * pj[j + 1]} for j in range(len(tk))]
        else:
            sw = ww
        if skor < 0.8:
            warns.append(f"vo_isi kalimat {n}: ucapan clone mungkin kurang jelas (mirip {skor:.2f}). Naskah: '{teks}' | terdengar: '{dengar}'. "
                         "Ubah ejaan di 'ucap' (eja singkatan, ganti kata) lalu render ulang")
        au = _fade(au / (np.abs(au).max() + 1e-9) * 0.9)
        vwords += [{"w": w["w"], "s": round(t + w["s"], 3), "e": round(t + w["e"], 3)} for w in sw]
        potong.append((t, au)); t += len(au) / SR + JEDA
        lap.append(f"{n}. {len(au)/SR:.1f} dtk | mirip {skor:.2f}\n   naskah   : {teks}\n   terdengar: {dengar}")
    D = t - JEDA + TEPI
    V = np.zeros(int(D * SR) + 1, np.float32)
    for st, au in potong:
        s = int(st * SR); V[s: s + len(au)] += au[: len(V) - s]
    g = _rms(np.concatenate([A, B])) / (_rms(V) + 1e-9)      # samakan keras-pelan clone dengan suara asli
    V = np.clip(V * g, -0.98, 0.98)
    mix = np.concatenate([_fade(A), V, _fade(B)])
    wmix = os.path.join(tmp, "vo_gabung.wav"); sf.write(wmix, mix, SR)

    out = os.path.join(tmp, "kamera_vo.mp4")
    la, lb = len(A) / SR, len(B) / SR
    _run(["ffmpeg", "-y", "-i", cam, "-i", wmix, "-filter_complex",
          f"[0:v]fps=30,split[x][y];"
          f"[x]trim=start={a0:.3f}:end={a0 + la:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={len(V)/SR:.3f}[va];"
          f"[y]trim=start={tB:.3f}:end={tB + lb:.3f},setpts=PTS-STARTPTS[vb];[va][vb]concat=n=2:v=1:a=0,format=yuv420p[v]",
          "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
          "-c:a", "aac", "-b:a", "192k", "-shortest", out])

    geser = la + len(V) / SR - tB
    semua = ([{"w": w["w"], "s": round(w["s"] - a0, 3), "e": round(w["e"] - a0, 3)} for w in buka]
             + [{"w": w["w"], "s": round(la + w["s"], 3), "e": round(la + w["e"], 3)} for w in vwords]
             + [{"w": w["w"], "s": round(w["s"] + geser, 3), "e": round(w["e"] + geser, 3)} for w in tutup])
    open(os.path.join(out_dir, f"{spec['id']}_vo.txt"), "w", encoding="utf-8").write(
        f"VO isi suara clone (OmniVoice). Pembuka asli 0-{la:.1f} dtk, VO clone {la:.1f}-{la + len(V)/SR:.1f} dtk, penutup asli sampai {len(mix)/SR:.1f} dtk.\n"
        f"Pembuka terdengar: {' '.join(w['w'] for w in buka)}\nPenutup terdengar: {' '.join(w['w'] for w in tutup)}\n"
        + "\n".join(lap) + "\nLABEL AI: wajib dinyalakan saat terbit.\n")
    return out, semua, warns
