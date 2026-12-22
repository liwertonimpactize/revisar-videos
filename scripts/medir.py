"""Mede um vídeo pronto e monta as folhas que a revisão de vídeos usa.

  medir.py medir VIDEO --saida PASTA [--copy COPY.txt] [--sem-fala]
  medir.py quadros VIDEO T [T ...] --saida PASTA [--corte x,y,l,a]   (quadro em tamanho real; corte em fração 0-1)
  medir.py trecho VIDEO INICIO FIM --saida PASTA [--fps 10]          (sequência densa, para movimento)
  medir.py comparar PASTA_H1 PASTA_H2 [...]                          (corpo igual entre hooks e takes repetidos)
  medir.py audio PASTA_MEDICAO [--copy COPY.txt] [--trecho INI FIM]   (bateria de áudio; trecho: nível e tom a cada 0,25 s)
  medir.py marca VIDEO --saida PASTA                                 (marca d'água oficial ao lado do SCREEN, A08b)
  medir.py teste                                                     (autoteste com vídeo sintético)

Os alertas são candidatos: quem decide se é erro é a revisão, olhando o quadro.
"""
import argparse, difflib, json, re, subprocess, sys, tempfile
from pathlib import Path

import cv2
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
MARCA = Path.home() / "Videos/_ativos/marca_dagua"
W, H = 270, 480          # leitura de todos os quadros
PRETO, LISO = 14, 5      # luma média e desvio máximos de uma região preta
REGIOES = {"tela inteira": (0, 1, 0, 1), "metade de cima": (0, .5, 0, 1), "metade de baixo": (.5, 1, 0, 1),
           "metade esquerda": (0, 1, 0, .5), "metade direita": (0, 1, .5, 1),
           "faixa do topo": (0, .08, 0, 1), "faixa da base": (.92, 1, 0, 1),
           "faixa esquerda": (0, 1, 0, .06), "faixa direita": (0, 1, .94, 1)}


def fmt(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def rodar(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def sonda(v):
    r = rodar(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(v)])
    if r.returncode:
        sys.exit(f"não consegui abrir {v}: {r.stderr[-300:]}")
    d = json.loads(r.stdout)
    s = next((x for x in d["streams"] if x["codec_type"] == "video" and not x.get("disposition", {}).get("attached_pic")), None)
    if not s:
        sys.exit("arquivo sem vídeo")
    a, b = map(float, s["avg_frame_rate"].split("/"))
    rot = next((abs(int(x.get("rotation", 0))) for x in s.get("side_data_list", []) if "rotation" in x), 0)
    l, h = (s["height"], s["width"]) if rot in (90, 270) else (s["width"], s["height"])
    return dict(largura=l, altura=h, fps=a / b, duracao=float(d["format"]["duration"]),
                audio=any(x["codec_type"] == "audio" for x in d["streams"]), codec=s["codec_name"],
                mbps=round(int(d["format"].get("bit_rate", 0)) / 1e6, 1))


def ler(v, w, h):
    """gera todos os quadros, sem duplicar nem descartar"""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(v), "-map", "0:v:0", "-fps_mode", "passthrough",
                          "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    n = w * h * 3
    while len(b := p.stdout.read(n)) == n:
        yield np.frombuffer(b, np.uint8).reshape(h, w, 3)
    p.wait()


def corridas(ix, folga=1):
    r = []
    for i in ix:
        if r and i - r[-1][1] <= folga:
            r[-1][1] = i
        else:
            r.append([i, i])
    return r


def dhash(g):
    m = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA).astype(int)
    return int("".join("1" if x else "0" for x in (m[:, 1:] > m[:, :-1]).ravel()), 2)


def dist(a, b):
    return bin(a ^ b).count("1")


def imagem(v):
    """uma passada: preto por região, diferença entre quadros, assinatura"""
    preto = {k: [] for k in REGIOES}
    dif, ha, ant, n = [0.0], [], None, 0
    for f in ler(v, W, H):
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        for k, (a, b, c, d) in REGIOES.items():
            r = g[int(a * H):int(b * H), int(c * W):int(d * W)]
            if r.mean() < PRETO and r.std() < LISO:
                preto[k].append(n)
        p = cv2.resize(f, (54, 96), interpolation=cv2.INTER_AREA).astype(np.int16)
        if ant is not None:
            dif.append(float(np.abs(p - ant).mean()))
        ant = p
        ha.append(dhash(g[int(.1 * H):int(.62 * H)]))  # sem a área da legenda
        n += 1
    return preto, np.array(dif), ha, n


def cortes(dif):
    c = []
    for i in range(1, len(dif)):
        viz = np.r_[dif[max(1, i - 6):i], dif[i + 1:i + 7]]
        base = np.median(viz) if len(viz) else 0
        if dif[i] > 12 and dif[i] > 2.5 * base + 4 and (not c or i - c[-1] > 2):
            c.append(i)
    return c


def som(v):
    e = rodar(["ffmpeg", "-hide_banner", "-nostats", "-i", str(v), "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr
    res = e[e.rfind("Summary:"):]
    pega = lambda p: float(m.group(1)) if (m := re.search(p, res)) else None
    return pega(r"I:\s+(-?[\d.]+) LUFS"), pega(r"Peak:\s+(-?[\d.]+) dBFS")


def pcm(v):
    b = subprocess.run(["ffmpeg", "-v", "error", "-i", str(v), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(b, np.float32)


def transcrever(a):
    from faster_whisper import WhisperModel
    m = WhisperModel("mobiuslabsgmbh/faster-whisper-large-v3-turbo", device="cpu", compute_type="int8")
    seg, _ = m.transcribe(a, language="en", word_timestamps=True, condition_on_previous_text=False)
    return [dict(i=round(w.start, 2), f=round(w.end, 2), t=w.word.strip(), p=round(w.probability, 2)) for s in seg for w in s.words]


def limpa(t):
    t = t.lower().replace("’", "'").replace("‘", "'")
    return re.sub(r"[^a-z0-9%$' ]", " ", t.replace("-", " ").replace("\n", " ")).split()


def comparar_copy(pal, copy):
    fala = [(x, p["i"]) for p in pal for x in limpa(p["t"])]
    a, b = limpa(copy), [x for x, _ in fala]
    out = []
    for op, i, j, k, l in difflib.SequenceMatcher(None, a, b, False).get_opcodes():
        if op != "equal" and "".join(a[i:j]) != "".join(b[k:l]):
            t = fala[min(k, len(fala) - 1)][1] if fala else 0
            out.append(dict(t=t, copy=" ".join(a[i:j]), fala=" ".join(b[k:l])))
    return out


def texto(img, linhas, alt):
    """faixa preta embaixo com o tempo e a fala"""
    h, w = img.shape[:2]
    fx = np.zeros((alt, w, 3), np.uint8)
    for n, (s, cor) in enumerate(linhas):
        cv2.putText(fx, s.encode("ascii", "replace").decode(), (4, 15 + 15 * n), 0, .42, cor, 1, cv2.LINE_AA)
    return np.vstack([img, fx])


def quebra(s, n, linhas):
    o = [""]
    for p in s.split():
        if len(o[-1]) + len(p) + 1 > n:
            o.append("")
        o[-1] = (o[-1] + " " + p).strip()
    return o[:linhas]


def folhas(cels, cols, lins, pasta, nome):
    n = cols * lins
    out = []
    for k in range(0, len(cels), n):
        g = cels[k:k + n]
        while len(g) % cols:
            g.append(np.zeros_like(g[0]))
        m = np.vstack([np.hstack(g[i:i + cols]) for i in range(0, len(g), cols)])
        p = pasta / f"{nome}_{k // n + 1:02d}.jpg"
        p.write_bytes(cv2.imencode(".jpg", m, [1, 86])[1].tobytes())
        out.append(p.name)
    return out


def mesmo_take(a, b):
    """pontos da imagem que batem com a mesma geometria: pega reenquadre e outra janela do clipe"""
    (ka, da), (kb, db) = a, b
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return 0
    m = [x[0] for x in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2) if len(x) == 2 and x[0].distance < .75 * x[1].distance]
    if len(m) < 15:
        return 0
    _, ok = cv2.estimateAffinePartial2D(np.float32([ka[x.queryIdx].pt for x in m]), np.float32([kb[x.trainIdx].pt for x in m]), method=cv2.RANSAC, ransacReprojThreshold=6)
    return 0 if ok is None else int(ok.sum())


def repetidos(pl, pontos):
    out, visto = [], set()
    for i, p in enumerate(pl):
        if p["n"] in visto:
            continue
        qs = [q for q in pl[i + 1:] if max(mesmo_take(a, b) for a in pontos[p["n"]] for b in pontos[q["n"]]) >= 15]
        if qs:
            visto |= {q["n"] for q in qs}
            out.append((p, qs))
    return out


AM, BR = (0, 255, 255), (255, 255, 255)


def medir(a):
    v, o = Path(a.video), Path(a.saida)
    o.mkdir(parents=True, exist_ok=True)
    for x in o.glob("folha_*.jpg"):
        x.unlink()
    s = sonda(v)
    fps = s["fps"]
    preto, dif, ha, n = imagem(v)
    seg = lambda i: i / fps
    ct = cortes(dif)
    piscas = [(x, y) for x, y in zip(ct, ct[1:]) if y - x <= 5]   # flash ou resto de take: avisa, mas não conta como plano
    ct = [c for c in ct if c not in {y for _, y in piscas}]
    b = [0, *ct, n]
    pl = [dict(n=k + 1, q0=x, q1=y, i=round(seg(x), 2), f=round(seg(y), 2), dur=round(seg(y - x), 2))
          for k, (x, y) in enumerate(zip(b, b[1:]))]
    al = []
    avisa = lambda item, t, msg: al.append(dict(item=item, t=round(t, 2), msg=msg))

    sempre = [k for k in REGIOES if k.startswith("faixa") and len(preto[k]) > .9 * n]
    if sempre:
        avisa("A04", 0, f"{', '.join(sempre)} preta no vídeo inteiro: barra preta?")
    onde = {}
    for k in REGIOES:
        for q in preto[k] if k not in sempre else ():
            onde.setdefault(q, []).append(k)
    for x, y in corridas(sorted(onde)):   # um alerta por ocorrência, com a pior área
        rs = {k for q in range(x, y + 1) for k in onde.get(q, ())}
        item, area = (("A01", "tela inteira") if "tela inteira" in rs else
                      ("A01", "tela quase toda (só sobra texto ou elemento no meio)") if sum(k.startswith("faixa") for k in rs) == 4 else
                      ("A03", ", ".join(k for k in REGIOES if k in rs and "metade" in k)) if any("metade" in k for k in rs) else
                      ("A04", ", ".join(k for k in REGIOES if k in rs)))
        avisa(item, seg(x), f"{area} preta por {y - x + 1} quadro(s), até {fmt(seg(y))} (quadro {x})")
    r = s["largura"] / s["altura"]
    if abs(r - 9 / 16) > .01:
        avisa("A06", 0, f"proporção {s['largura']}x{s['altura']} não é 9:16")
    for x, y in corridas([i for i in range(1, n) if dif[i] < .02]):
        if y - x + 1 >= .5 * fps:
            avisa("A07/A12", seg(x), f"imagem congelada por {seg(y - x + 1):.2f} s")
    for x, y in piscas:
        avisa("A10", seg(x), f"{y - x} quadro(s) entre dois cortes: flash de transição ou resto de take (quadro {x})")
    for p in pl:
        d = dif[p["q0"] + 1:p["q1"]]
        if p["dur"] < 1.2:
            avisa("A13", p["i"], f"plano {p['n']} curto: {p['dur']:.2f} s")
        elif p["dur"] > 5:
            avisa("B38", p["i"], f"plano {p['n']} acima de 5 s: {p['dur']:.2f} s, dividir com take no meio")
        elif p["dur"] > 4:
            avisa("A13", p["i"], f"plano {p['n']} longo: {p['dur']:.2f} s")
        if len(d) > 12:
            rep = float((d < .06).mean())
            if .12 < rep < .75 and np.percentile(d, 80) > .5:
                avisa("A12", p["i"], f"plano {p['n']}: {rep:.0%} de quadros repetidos, possível câmera lenta")
    if len(pl) > 1 and pl[0]["dur"] > 1.5:
        avisa("B36", 0, f"primeiro corte só em {pl[0]['dur']:.2f} s")
    pal, dcopy, lufs, pico = [], [], None, None
    if s["audio"]:
        lufs, pico = som(v)
        if lufs is not None and abs(lufs + 14) > 1:
            avisa("A38", 0, f"volume {lufs} LUFS, alvo -14")
        if pico is not None and pico > -1:
            avisa("A38", 0, f"pico {pico} dBTP, limite -1")
        x = pcm(v)
        if not a.sem_fala:
            pal = transcrever(x)
            for p, q in zip(pal, pal[1:]):
                if q["i"] - p["f"] > .6:
                    avisa("A30", p["f"], f"pausa de {q['i'] - p['f']:.2f} s na voz, entre '{p['t']}' e '{q['t']}'")
            niv = []
            for k in range(0, len(pal) - 5, 6):
                z = x[int(pal[k]["i"] * 16000):int(pal[k + 5]["f"] * 16000)]
                niv.append((pal[k]["i"], 20 * np.log10(np.sqrt((z ** 2).mean()) + 1e-6) if len(z) else -90))
            if niv:
                med = float(np.median([y for _, y in niv]))
                for t, y in niv:
                    if abs(y - med) > 5:
                        avisa("A30", t, f"som {y - med:+.1f} dB em relação ao resto da fala")
            if a.copy:
                dcopy = comparar_copy(pal, Path(a.copy).read_text(encoding="utf-8-sig"))
            if pal and s["duracao"] - pal[-1]["f"] < .15:
                avisa("A07", pal[-1]["f"], "vídeo acaba colado na última palavra: conferir se cortou a fala")
    else:
        avisa("A30", 0, "arquivo sem áudio")
    diz = lambda i, f: " ".join(p["t"] for p in pal if p["f"] > i and p["i"] < f)
    for p in pl:
        p["fala"] = " ".join(w["t"] for w in pal if p["i"] <= (w["i"] + w["f"]) / 2 < p["f"])

    # segunda passada: guarda só os quadros das folhas
    lw, lh = 288, 512
    quer = {}
    for p in pl:
        d = p["q1"] - p["q0"]
        for j, fr in enumerate((.08, .36, .64, .92)):
            quer.setdefault(p["q0"] + min(d - 1, int(d * fr)), []).append(("plano", p["n"], j))
    for c in ct:
        for j in range(-3, 4):
            if 0 <= c + j < n:
                quer.setdefault(c + j, []).append(("emenda", c, j))
    for k in range(int(seg(n) / .5) + 1):
        if int(k * .5 * fps) < n:
            quer.setdefault(int(k * .5 * fps), []).append(("legenda", k, 0))
    for k in range(20):
        if int(k * .25 * fps) < n:
            quer.setdefault(int(k * .25 * fps), []).append(("hook", k, 0))
    for k in range(6):
        quer.setdefault(max(0, n - 1 - k), []).append(("fim", 5 - k, 0))
    pega, pontos, orb = {}, {}, cv2.ORB_create(400)
    for i, f in enumerate(ler(v, lw, lh)):
        for c in quer.get(i, ()):
            t = seg(i)
            if c[0] == "plano":
                p = pl[c[1] - 1]
                pontos.setdefault(c[1], []).append(orb.detectAndCompute(cv2.cvtColor(f[int(.03 * lh):int(.64 * lh)], cv2.COLOR_BGR2GRAY), None))   # sem a legenda
                ls = [(f"{c[1]} | {fmt(t)}" + (f" | {p['dur']:.2f}s" if c[2] == 0 else ""), AM)]
                fala = quebra(p["fala"], 152, 3) if c[2] == 0 else []
                im = texto(f, ls, 20)
                pega[c] = (im, fala)
            elif c[0] == "legenda":
                im = texto(f[int(.12 * lh):int(.9 * lh)], [(fmt(t), AM)] + [(z, BR) for z in quebra(diz(t - .15, t + .15), 38, 1)], 36)
                pega[c] = (im, None)
            else:
                pega[c] = (texto(f, [(fmt(t) + (f" ({c[2]:+d})" if c[0] == "emenda" else ""), AM)], 20), None)
    for p, qs in repetidos(pl, pontos):
        avisa("B29", p["i"], f"plano {p['n']} volta em " + ", ".join(f"{q['n']} ({fmt(q['i'])})" for q in qs) + ": take repetido, ou só o avatar voltando")
    cel = []
    for p in pl:   # 4 quadros do plano e a fala embaixo
        q = [pega[("plano", p["n"], j)] for j in range(4)]
        cel.append(texto(np.hstack([x[0] for x in q]), [(z, BR) for z in q[0][1]], 50))
    F = {"planos": folhas(cel, 2, 2, o, "folha_planos"),
         "hook": folhas([pega[("hook", k, 0)][0] for k in range(20) if ("hook", k, 0) in pega], 7, 3, o, "folha_hook"),
         "legendas": folhas([pega[k][0] for k in sorted(x for x in pega if x[0] == "legenda")], 7, 3, o, "folha_legendas"),
         "emendas": folhas([pega.get(("emenda", c, j), (np.zeros((lh + 20, lw, 3), np.uint8),))[0] for c in ct for j in range(-3, 4)], 7, 3, o, "folha_emendas"),
         "fim": folhas([pega[k][0] for k in sorted(x for x in pega if x[0] == "fim")], 6, 1, o, "folha_fim")}
    al.sort(key=lambda x: (x["t"], x["item"]))
    J = dict(video=str(v.resolve()), info=s, quadros=n, lufs=lufs, pico=pico, planos=pl, alertas=al, copy=dcopy, palavras=pal, folhas=F, assinatura=ha)
    (o / "medicao.json").write_text(json.dumps(J, ensure_ascii=False), encoding="utf-8")
    m = [f"# Medição: {v.name}", "",
         f"- {s['largura']}x{s['altura']}, {fps:.3f} fps, {n} quadros, {fmt(seg(n))}, {s['codec']} {s['mbps']} Mb/s",
         f"- Som: {lufs} LUFS, pico {pico} dBTP" if s["audio"] else "- Sem áudio",
         f"- {len(pl)} planos, média {seg(n) / len(pl):.2f} s", "", "## Alertas (candidatos, conferir no quadro)", ""]
    m += [f"- {fmt(x['t'])} **{x['item']}** {x['msg']}" for x in al] or ["- nenhum"]
    m += ["", "## Copy x fala", ""]
    m += [f"- {fmt(x['t'])} copy: \"{x['copy']}\" | fala: \"{x['fala']}\"" for x in dcopy] or ["- igual" if a.copy and pal else "- não comparado (sem copy ou sem fala)"]
    m += ["", "## Planos", "", "| Nº | Início | Fim | Dur. | Fala |", "|---|---|---|---|---|"]
    m += [f"| {p['n']} | {fmt(p['i'])} | {fmt(p['f'])} | {p['dur']:.2f} | {p['fala']} |" for p in pl]
    m += ["", "## Folhas", ""] + [f"- {k}: {', '.join(x)}" for k, x in F.items()]
    (o / "medicao.md").write_text("\n".join(m) + "\n", encoding="utf-8")
    print(f"{o / 'medicao.md'}: {len(pl)} planos, {len(al)} alertas, {len(dcopy)} diferenças de copy, {sum(map(len, F.values()))} folhas")
    return J


def quadros(a):
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    vf = []
    if a.corte:
        x, y, l, h = map(float, a.corte.split(","))
        vf = ["-vf", f"crop=iw*{l}:ih*{h}:iw*{x}:ih*{y},scale='max(iw,900)':-2:flags=lanczos"]
    fps = sonda(a.video)["fps"]
    for x in a.t:   # "q426" é número de quadro; 14.2 é tempo, levado ao quadro mais próximo
        q = int(x[1:]) if x.startswith("q") else round(float(x) * fps)
        t = q / fps
        p = o / f"{Path(a.video).stem}_{t:07.2f}_q{q}{'_corte' if a.corte else ''}.jpg"
        r = rodar(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0, (q - .5) / fps):.5f}", "-i", a.video, "-frames:v", "1", *vf, "-q:v", "2", str(p)])
        print(p if p.exists() and not r.returncode else f"FALHOU {t}: {r.stderr[-200:]}")


def trecho(a):
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    fps = sonda(a.video)["fps"]
    q0, passo = round(a.inicio * fps), max(1, round(fps / a.fps))
    with tempfile.TemporaryDirectory() as d:
        r = rodar(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0, (q0 - .5) / fps):.5f}", "-i", a.video, "-vf", f"select='not(mod(n,{passo}))',scale=288:-2",
                   "-fps_mode", "passthrough", "-frames:v", str(int((a.fim - a.inicio) * fps / passo) + 1), f"{d}/%05d.png"])
        fs = sorted(Path(d).glob("*.png"))
        if not fs:
            sys.exit(f"nenhum quadro: {r.stderr[-300:]}")
        c = [texto(cv2.imdecode(np.fromfile(f, np.uint8), 1), [(fmt((q0 + i * passo) / fps), AM)], 20) for i, f in enumerate(fs)]
    for n in folhas(c, 7, 3, o, f"trecho_{Path(a.video).stem}_{a.inicio:.2f}"):
        print(o / n)


def comparar(a):
    M = [(Path(p).name, json.loads((Path(p) / "medicao.json").read_text(encoding="utf-8"))) for p in a.pastas]
    n0, r = M[0]
    hr, ini = r["assinatura"], {}
    for nome, m in M[1:]:   # corpo comum: alinhado pelo fim
        h, k, ruim, ult = m["assinatura"], 0, 0, 0
        difs = []
        for k in range(1, min(len(h), len(hr)) + 1):
            # até 3 quadros de desencontro entre exportações não é diferença
            if min(dist(h[-k], hr[-j]) for j in range(max(1, k - 3), min(len(hr), k + 3) + 1)) > 12:
                ruim += 1
                difs.append(k)
                if ruim > 45:
                    break
            else:
                ruim, ult = 0, k
        fps = m["info"]["fps"]
        ini[nome] = len(h) - ult
        ini[n0] = min(ini.get(n0, len(hr)), len(hr) - ult)
        meio = [len(h) - x for x in difs if x < ult]
        print(f"{nome} x {n0}: corpo comum a partir de {fmt((len(h) - ult) / fps)} ({ult / fps:.1f} s)" if ult > fps else f"{nome} x {n0}: nenhum corpo comum alinhado pelo fim")
        for x, y in corridas(sorted(meio), 3):
            if y - x < 2:   # 1 ou 2 quadros: preto e piscada já saem nos alertas de cada arquivo
                continue
            print(f"  diferente dentro do corpo: {fmt(x / fps)} a {fmt(y / fps)}")
    for i, (na, ma) in enumerate(M):
        for nb, mb in M[i + 1:]:
            for p in ma["planos"]:
                if p["q0"] >= ini.get(na, 0) or p["dur"] < .3:
                    continue
                hp = ma["assinatura"][(p["q0"] + p["q1"]) // 2]
                for q in mb["planos"]:
                    if q["q0"] < ini.get(nb, 0) and q["dur"] >= .3 and min(dist(hp, z) for z in mb["assinatura"][q["q0"]:q["q1"]:3]) <= 5:
                        print(f"  B29 take parecido nos hooks: {na} {fmt(p['i'])} e {nb} {fmt(q['i'])}")


def pegar(v, qs, larg):
    """quadros exatos, por número"""
    fps = sonda(v)["fps"]
    out = {}
    for q in qs:
        b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, (q - .5) / fps):.5f}", "-i", str(v), "-frames:v", "1", "-vf", f"scale={larg}:-2", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True).stdout
        if b:
            out[q] = cv2.imdecode(np.frombuffer(b, np.uint8), 1)
    return out


def virada(a):
    """hook -> corpo: 10 quadros antes e depois, e o som em volta"""
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    fps = sonda(a.video)["fps"]
    c = round(a.t * fps)
    q = [x for x in range(c - 10, c + 11) if x >= 0]
    ims = pegar(a.video, q, 288)
    for n in folhas([texto(ims[x], [(f"{fmt(x / fps)} ({x - c:+d})", AM)], 20) for x in q if x in ims], 7, 3, o, f"virada_{Path(a.video).stem}"):
        print(o / n)
    b = subprocess.run(["ffmpeg", "-v", "error", "-i", a.video, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(b, np.float32)
    if not len(x):
        print("som: sem áudio"); return
    def db(i, f):
        z = x[max(0, int(i * 16000)):max(0, int(f * 16000))]
        return 20 * np.log10(np.sqrt((z ** 2).mean()) + 1e-6) if len(z) else -120.0
    j = [(a.t + k * .05, db(a.t + k * .05, a.t + k * .05 + .05)) for k in range(-20, 20) if a.t + k * .05 >= 0]
    baixo = [t for t, v in j if v < -40]
    print(f"som: {db(a.t - 3, a.t):.1f} dB nos 3 s antes, {db(a.t, a.t + 3):.1f} dB nos 3 s depois; "
          + (f"{len(baixo) * .05:.2f} s de quase silêncio em volta da virada, desde {fmt(baixo[0])}" if baixo else "sem buraco de som"))


def provas(a):
    """AJUSTES.json: id, arquivo, quadro, titulo, pt; opcionais fim (último quadro), outros [quadros], marca [x,y,l,a em fração 0-1]"""
    import textwrap, unicodedata
    from PIL import Image, ImageDraw, ImageFont
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    L = json.loads(Path(a.json).read_text(encoding="utf-8"))
    ids = [c["id"] for c in L]
    if len(set(ids)) != len(ids):
        sys.exit("há id repetido em AJUSTES.json")
    ft = lambda n, b="": ImageFont.truetype(f"C:/Windows/Fonts/arial{b}.ttf", n)
    for c in L:
        v = Path(a.videos) / c["arquivo"]
        fps = sonda(v)["fps"]
        q, fim = c["quadro"], c.get("fim")
        qs = [q, *c.get("outros", [])][:6] if fim is None else sorted({round(x) for x in np.linspace(q, fim, min(6, fim - q + 1))})
        ims = pegar(v, qs, 540 if len(qs) == 1 else 400)
        if len(ims) != len(qs):
            sys.exit(f"{c['id']}: quadro fora do vídeo {c['arquivo']}")
        h, w = next(iter(ims.values())).shape[:2]
        tempo = fmt(q / fps) + (f" a {fmt(fim / fps)}" if fim is not None else "")
        pw = w + 10   # vão entre quadros: telas pretas lado a lado não viram uma só
        lt = max(len(qs) * pw, 1000)
        corpo = textwrap.wrap(c["pt"], int(lt / 13.5))
        cab = 120 + 32 * len(corpo)
        im = Image.new("RGB", (lt, cab + h + 40), (24, 24, 24)); d = ImageDraw.Draw(im)
        d.rectangle((0, 0, lt, 58), fill=(190, 20, 30))
        d.text((16, 11), f"{c['id']}  |  {tempo}  |  {c['titulo']}", font=ft(30, "bd"), fill="white")
        d.text((16, 70), f"{c['arquivo']}  |  quadro {q}" + (f" a {fim}" if fim is not None else ""), font=ft(22), fill=(190, 190, 190))
        for n, l in enumerate(corpo):
            d.text((16, 104 + 32 * n), l, font=ft(26), fill="white")
        d.rectangle((0, cab, lt, cab + h), fill=(90, 90, 90))
        x0 = (lt - len(qs) * pw) // 2 + 5
        for n, k in enumerate(qs):
            im.paste(Image.fromarray(cv2.cvtColor(ims[k], cv2.COLOR_BGR2RGB)), (x0 + n * pw, cab))
            if c.get("marca") and (n == 0 or fim is not None):
                x, y, l, al = c["marca"]
                d.rectangle((x0 + n * pw + x * w, cab + y * h, x0 + n * pw + (x + l) * w, cab + (y + al) * h), outline=(255, 30, 40), width=6)
            d.text((x0 + n * pw + 8, cab + h + 6), fmt(k / fps), font=ft(24, "bd"), fill=(255, 225, 0))
            if c.get("audio") or c["id"].startswith("OUVIDO") or c["titulo"].upper().startswith("SOM:"):   # ajuste de som: tag no quadro exato do take
                bx, by = x0 + n * pw + 12, cab + 12
                d.rounded_rectangle((bx, by, bx + 190, by + 52), 10, fill=(255, 140, 0), outline="white", width=3)
                d.text((bx + 14, by + 9), "♪ ÁUDIO", font=ft(30, "bd"), fill="black")
        slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", c["titulo"].lower()).encode("ascii", "ignore").decode()).strip("-")[:40]
        p = o / f"{c['id']}_{fmt(q / fps).replace(':', 'm').replace('.', 's')}_{slug}.jpg"
        im.save(p, quality=90)
        print(p)
    # item de ouvido só na mensagem, sem imagem, já escapou duas vezes: a entrega só sai com OUVIDO-xx no JSON
    j = Path(a.json)
    irmaos = {j, *j.parent.glob(j.name.replace("AJUSTES", "DUVIDAS")), *j.parent.glob(j.name.replace("DUVIDAS", "AJUSTES"))}
    if not any(c["id"].startswith("OUVIDO") for x in irmaos for c in json.loads(x.read_text(encoding="utf-8"))):
        sys.exit("FALTA OUVIDO: nenhum item OUVIDO-xx no JSON. Todo ponto de ouvido precisa de imagem com a tag ÁUDIO. Não entregue assim.")


SR = 48000


def db(z):
    return 20 * np.log10(np.sqrt((z ** 2).mean()) + 1e-9) if len(z) else -99.0


def canais(v):
    return int(rodar(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels", "-of", "csv=p=0", str(v)]).stdout.strip() or 1)


def pcm48(v, ini=0.0, dur=None):
    c = ["ffmpeg", "-v", "error", "-ss", str(ini), "-i", str(v)] + (["-t", str(dur)] if dur else []) + ["-map", "0:a:0", "-af", "pan=mono|c0=0.5*c0+0.5*c1" if canais(v) > 1 else "anull", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(c, capture_output=True).stdout, np.float32)


def analisar_audio(x, cortes_s, pal, copy=None, sr=SR):
    """alertas de áudio: estalo e salto de fundo no corte, corte em palavra, buraco, fundo x voz, frase repetida, pronúncia (estouro: pico do medir)"""
    al = []
    avisa = lambda item, t, msg: al.append(dict(item=item, t=round(float(t), 2), msg=msg))
    fala = lambda a, b: any(w["i"] < b and w["f"] > a for w in pal)
    d = np.abs(np.diff(x, prepend=x[:1]))
    for t in cortes_s:
        c = int(t * sr)
        if c < sr // 4 or c > len(x) - sr // 4:
            continue
        perto = d[c - int(.004 * sr):c + int(.004 * sr)].max()
        base = np.percentile(d[c - sr // 5:c + sr // 5], 99) + 1e-4
        estalo = perto > 6 * base and perto > .05
        if estalo:
            avisa("A30", t, f"estalo no corte ({perto / base:.0f}x o normal)")
        a, b = db(x[c - int(.3 * sr):c - int(.02 * sr)]), db(x[c + int(.02 * sr):c + int(.3 * sr)])
        if not fala(t - .3, t + .3) and abs(a - b) > 9 and max(a, b) > -40:
            avisa("A30", t, f"fundo muda seco no corte: {a:.0f} -> {b:.0f} dB (música ou ambiente cortado junto com o take)")
        w = next((w for w in pal if w["i"] + .06 < t < w["f"] - .06), None)
        if w and estalo:
            avisa("A30", t, f"corte no meio da palavra '{w['t']}'")
    n = int(.1 * sr)
    lv = np.array([db(x[i:i + n]) for i in range(0, len(x) - n, n)])
    for i0, i1 in corridas([i for i in range(5, len(lv) - 5) if lv[i] < -55]):
        if i1 - i0 + 1 >= 3:
            avisa("A30", i0 / 10, f"buraco de silêncio de {(i1 - i0 + 1) / 10:.1f} s")
    ehfala = np.zeros(len(lv), bool)
    for w in pal:
        ehfala[int(w["i"] * 10):int(w["f"] * 10) + 1] = True
    ehfala = ehfala[:len(lv)]
    for b0 in range(0, len(lv), 100):
        v, f = lv[b0:b0 + 100][ehfala[b0:b0 + 100]], lv[b0:b0 + 100][~ehfala[b0:b0 + 100]]
        if len(v) > 10 and len(f) > 10 and np.median(f) > np.median(v) - 3:
            avisa("A32", b0 / 10, f"fundo ({np.median(f):.0f} dB) quase tão alto quanto a voz ({np.median(v):.0f} dB) neste bloco de 10 s")
    ws = [limpa(w["t"]) for w in pal]
    flat = [(y, w["i"]) for k, w in zip(ws, pal) for y in k]
    cp = " ".join(limpa(copy)) if copy else None
    visto = set()
    for k in range(len(flat) - 3):
        g = " ".join(y for y, _ in flat[k:k + 4])
        for j in range(k + 4, len(flat) - 3):
            if flat[j][1] - flat[k][1] > 20:
                break
            if " ".join(y for y, _ in flat[j:j + 4]) == g and g not in visto:
                if cp is None or cp.count(g) < 2:
                    avisa("A30", flat[j][1], f"frase repetida no áudio: '{g}' (já dita em {fmt(flat[k][1])}): áudio duplicado?")
                visto.add(g)
    for w in pal:
        if w.get("p", 1) < .45 and len(limpa(w["t"])) and len(limpa(w["t"])[0]) > 2:
            avisa("A31", w["i"], f"palavra '{w['t']}' com baixa confiança ({w['p']:.2f}): ouvir a pronúncia")
    al.sort(key=lambda z: (z["t"], z["item"]))
    return al


def agudos(x, sr=SR):
    """energia de 8 a 12 kHz em relação ao total acima de 100 Hz, em dB, só nos blocos mais altos. Voz abafada fica muito abaixo de -45"""
    n = 4096
    if len(x) < n * 10:
        return None
    m = x[:len(x) // n * n].reshape(-1, n)
    e = (m ** 2).mean(1)
    m = m[e >= np.percentile(e, 40)]
    P, q = (np.abs(np.fft.rfft(m * np.hanning(n))) ** 2).mean(0), np.fft.rfftfreq(n, 1 / sr)
    total = P[q > 100].sum()
    return None if total <= 0 else float(10 * np.log10(P[(q >= 8000) & (q < 12000)].sum() / total + 1e-12))


def audio(a):
    o = Path(a.pasta)
    J = json.loads((o / "medicao.json").read_text(encoding="utf-8"))
    v = Path(J["video"])
    if a.trecho:
        i, f = a.trecho
        z, q = pcm48(v, i, f - i), SR // 4
        for k in range(0, len(z) - q, q):
            S = np.abs(np.fft.rfft(z[k:k + q] * np.hanning(q))) + 1e-9
            fl = np.exp(np.log(S).mean()) / S.mean()
            print(f"{fmt(i + k / SR)}  {db(z[k:k + q]):6.1f} dB  {'tom (música/nota)' if fl < .15 else 'ruído/ambiente' if fl > .45 else 'misto/voz'}  pico {np.argmax(S[20:]) * SR / q + 80:.0f} Hz")
        return
    pal = J["palavras"]
    if pal and "p" not in pal[0]:
        pal = J["palavras"] = transcrever(pcm(v))
        (o / "medicao.json").write_text(json.dumps(J, ensure_ascii=False), encoding="utf-8")
    copy = Path(a.copy).read_text(encoding="utf-8-sig") if a.copy else None
    x = pcm48(v)
    al = analisar_audio(x, [p["i"] for p in J["planos"][1:]], pal, copy)
    ag = agudos(x)
    # limite medido em 22/12/2026: UGC109 (voz ruim) deu -55 dB, os outros 10 vídeos medidos ficaram entre -17 e -33 dB
    if ag is not None and ag < -45:
        al.insert(0, dict(item="A52", t=0.0, msg=f"voz com baixa qualidade: quase nada acima de 8 kHz ({ag:.0f} dB; normal: -17 a -33)"))
    m = [f"# Bateria de áudio: {v.name}", "", f"- {J['lufs']} LUFS, pico {J['pico']} dBTP" + (f", agudos {ag:.0f} dB" if ag is not None else ""), "", "## Alertas (candidatos, ouvir no tempo)", ""]
    m += [f"- {fmt(x['t'])} **{x['item']}** {x['msg']}" for x in al] or ["- nenhum"]
    (o / "audio.md").write_text("\n".join(m) + "\n", encoding="utf-8")
    print(f"{o / 'audio.md'}: {len(al)} alertas")


def sinal_marca(fs, ref):
    """semelhança (-1 a 1) entre o detalhe médio da área e o logo do SCREEN"""
    fino = lambda z: z - cv2.GaussianBlur(z, (0, 0), 6)
    a, b = np.mean([fino(f.astype(np.float32)) for f in fs], 0), fino(ref.astype(np.float32))
    return float((a * b).sum() / max(np.sqrt((a ** 2).sum() * (b ** 2).sum()), 1e-6))


def marca(a):
    """cada aparição da marca oficial: quadro inteiro, área do logo e a mesma área do SCREEN"""
    o = Path(a.saida); o.mkdir(parents=True, exist_ok=True)
    s = sonda(a.video)
    r = s["largura"] / s["altura"]
    nome, l, h = min((("9x16", 1080, 1920), ("4x5", 1080, 1350)), key=lambda x: abs(x[1] / x[2] - r))
    if abs(l / h - r) > .02:
        sys.exit(f"{s['largura']}x{s['altura']}: a marca só existe em 9:16 e 4:5")
    scr = MARCA / f"marca_watermark_{nome}_SCREEN.mp4"
    if not scr.exists():
        sys.exit(f"não achei {scr}")

    def ler_cinza(v, ini, dur, fps, lw, lh, cor=False):
        n = 3 if cor else 1
        b = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ini:.3f}", "-t", f"{dur:.3f}", "-i", str(v), "-vf", f"fps={fps},scale={lw}:{lh}",
                            "-f", "rawvideo", "-pix_fmt", "bgr24" if cor else "gray", "-"], capture_output=True).stdout
        return np.frombuffer(b, np.uint8).reshape(-1, lh, lw, n)

    v = np.r_[0, (ler_cinza(scr, 0, min(300, s["duracao"]), 10, 270, 270 * h // l).max((1, 2, 3)) > 40).astype(int), 0]
    ix = np.flatnonzero(np.diff(v)) / 10
    cels, sinais = [], []
    for i, f in zip(ix[::2], ix[1::2]):
        if f - i < .8:      # o vídeo acaba enquanto o logo ainda surge
            continue
        q = ler_cinza(a.video, i + .4, max(.2, f - i - .8), 5, l, h, True)
        m = ler_cinza(scr, (i + f) / 2, .2, 5, l, h)[0, ..., 0]
        if not len(q):
            continue
        y, x = np.where(m > 25)
        c = np.s_[max(0, y.min() - 40):y.max() + 40, max(0, x.min() - 40):x.max() + 40]
        sinais.append((i, f, sinal_marca([cv2.cvtColor(z, cv2.COLOR_BGR2GRAY)[c] for z in q], m[c])))
        z = q[len(q) // 2]
        peca = [cv2.resize(z, (int(320 * l / h), 320), interpolation=cv2.INTER_AREA)]
        for k in (z[c], cv2.cvtColor(m[c], cv2.COLOR_GRAY2BGR)):
            e = min(236 / k.shape[1], 312 / k.shape[0]); k = cv2.resize(k, None, fx=e, fy=e)
            cx = np.full((320, 244, 3), 90, np.uint8); y0, x0 = (320 - k.shape[0]) // 2, (244 - k.shape[1]) // 2
            cx[y0:y0 + k.shape[0], x0:x0 + k.shape[1]] = k; peca.append(cx)
        cels.append(texto(np.hstack(peca), [(f"{fmt(i)} a {fmt(f)} | sinal {sinais[-1][2]:.2f} | video, area, SCREEN", AM)], 20))
    if not cels:
        sys.exit("vídeo curto demais para a marca aparecer")
    for n in folhas(cels, 3, 4, o, f"folha_marca_{Path(a.video).stem}"):
        print(o / n)
    fraco = [f"{fmt(i)} ({z:.2f})" for i, _, z in sinais if z < .3]
    print(f"{len(sinais)} aparições; sinal fraco em {len(fraco)}: {', '.join(fraco) or '-'}. Candidatos: conferir no olho (A08b).")
    if s["duracao"] > 300:
        print("a marca oficial cobre só até 5:00; o resto não foi conferido")
    return sinais


def teste(_):
    r0 = np.random.default_rng(3); logo = np.zeros((120, 300), np.uint8); cv2.putText(logo, "MarcaTeste", (20, 70), 0, 1.4, 140, 3)
    fundo = [cv2.GaussianBlur(r0.integers(60, 180, logo.shape, np.uint8), (0, 0), 3) for _ in range(5)]
    assert sinal_marca([cv2.add(z, logo // 2) for z in fundo], logo) > .3 > sinal_marca(fundo, logo)
    with tempfile.TemporaryDirectory() as d:
        rng = np.random.default_rng(1)
        ta = [cv2.resize(rng.integers(40, 230, (12, 7, 3), np.uint8), (1080, 1920), interpolation=cv2.INTER_CUBIC) for _ in range(3)]
        p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1080x1920", "-r", "30", "-i", "-", "-pix_fmt", "yuv420p", f"{d}/t.mp4"], stdin=subprocess.PIPE)
        for i in range(210):
            f = np.roll(ta[0 if i < 60 else 1 if i < 150 else 2], i * 6, 1).copy()
            if i in (60, 61):
                f[:] = 0
            if 100 <= i < 103:
                f[960:] = 0
            p.stdin.write(f.tobytes())
        p.stdin.close(); p.wait()
        J = medir(argparse.Namespace(video=f"{d}/t.mp4", saida=f"{d}/o", copy=None, sem_fala=True))
        it = [(x["item"], x["t"], x["msg"]) for x in J["alertas"]]
        quadros(argparse.Namespace(video=f"{d}/t.mp4", saida=f"{d}/q", t=["q59", "q60", "2.03", "q62"], corte=None))
        Path(f"{d}/a.json").write_text(json.dumps([dict(id="H1-01", arquivo="t.mp4", quadro=60, titulo="Tela preta", pt="Há tela preta.", marca=[.1, .1, .3, .3]),
                                                   dict(id="CORPO-01", arquivo="t.mp4", quadro=100, fim=102, titulo="Metade", pt="x"),
                                                   dict(id="CORPO-02", arquivo="t.mp4", quadro=30, titulo="SOM: estalo", pt="x"),
                                                   dict(id="OUVIDO-01", arquivo="t.mp4", quadro=30, titulo="Ouvir", pt="x")]), encoding="utf-8")
        provas(argparse.Namespace(json=f"{d}/a.json", videos=d, saida=f"{d}/p"))
        assert {x.name for x in Path(f"{d}/p").iterdir()} == {"H1-01_0m02s00_tela-preta.jpg", "CORPO-01_0m03s33_metade.jpg", "CORPO-02_0m01s00_som-estalo.jpg", "OUVIDO-01_0m01s00_ouvir.jpg"}
        Path(f"{d}/b.json").write_text(json.dumps([dict(id="H1-01", arquivo="t.mp4", quadro=60, titulo="x", pt="x")]), encoding="utf-8")
        try:
            provas(argparse.Namespace(json=f"{d}/b.json", videos=d, saida=f"{d}/p2"))
        except SystemExit as e:
            assert "FALTA OUVIDO" in str(e), e
        else:
            raise AssertionError("provas aceitou entrega sem item de ouvido")
        tag = cv2.imdecode(np.fromfile(f"{d}/p/CORPO-02_0m01s00_som-estalo.jpg", np.uint8), 1)
        assert any(((tag[y, :, 2] > 200) & (tag[y, :, 1] > 100) & (tag[y, :, 1] < 180) & (tag[y, :, 0] < 60)).sum() > 100 for y in range(150, 400)), "tag ÁUDIO ausente"
        lum = [cv2.imdecode(np.fromfile(x, np.uint8), 0).mean() for x in sorted(Path(f"{d}/q").glob("*.jpg"))]
        assert len(lum) == 4 and lum[0] > 40 and lum[1] < 5 and lum[2] < 5 and lum[3] > 40, lum
        assert J["quadros"] == 210, J["quadros"]
        assert any(i == "A01" and t == 2.0 and "2 quadro" in m for i, t, m in it), it
        assert any(i == "A03" and abs(t - 3.33) < .01 and "metade de baixo" in m and "3 quadro" in m for i, t, m in it), it
        assert any(abs(p["i"] - 5) < .01 for p in J["planos"]), J["planos"]
    w = lambda t: [dict(i=k, f=k + 1, t=x) for k, x in enumerate(t.split())]
    assert comparar_copy(w("Lick, lick your paws"), "lick lick, your paws") == []
    x = comparar_copy(w("week 3 on treats"), "week 3 on drops")
    assert x == [dict(t=3, copy="drops", fala="treats")], x
    r = np.random.default_rng(2); sr = 8000
    x = (np.sin(np.arange(6 * sr) * 2 * np.pi * 220 / sr) * .2).astype(np.float32) + r.normal(0, .002, 6 * sr).astype(np.float32)
    x[2 * sr] = .9; x[4 * sr:6 * sr] *= .05; x[int(1.0 * sr):int(1.5 * sr)] = 0
    pal = w("one two three four five one two three four six")
    pal[2]["p"] = .2
    al = [(z["item"], z["t"], z["msg"]) for z in analisar_audio(x, [2.0, 4.0], pal, "one two three four five six", sr)]
    assert any(m.startswith("estalo") and t == 2.0 for _, t, m in al), al
    rng = np.random.default_rng(0).normal(0, .1, SR * 3).astype(np.float32)
    F = np.fft.rfft(rng); F[np.fft.rfftfreq(len(rng), 1 / SR) > 7500] = 0
    assert agudos(rng) > -45 > agudos(np.fft.irfft(F, len(rng))), "voz abafada não detectada"
    assert any("fundo muda seco" in z["msg"] and z["t"] == 4.0 for z in analisar_audio(x, [4.0], [], None, sr))
    assert any("buraco" in m for _, _, m in al), al
    assert any("frase repetida" in m for _, _, m in al), al
    assert any(i == "A31" and "three" in m for i, _, m in al), al
    print("autoteste ok")


def main():
    p = argparse.ArgumentParser(); s = p.add_subparsers(dest="c", required=True)
    x = s.add_parser("medir"); x.add_argument("video"); x.add_argument("--saida", required=True); x.add_argument("--copy"); x.add_argument("--sem-fala", action="store_true"); x.set_defaults(fn=medir)
    x = s.add_parser("quadros"); x.add_argument("video"); x.add_argument("t", nargs="+"); x.add_argument("--saida", required=True); x.add_argument("--corte"); x.set_defaults(fn=quadros)
    x = s.add_parser("trecho"); x.add_argument("video"); x.add_argument("inicio", type=float); x.add_argument("fim", type=float); x.add_argument("--saida", required=True); x.add_argument("--fps", type=float, default=10); x.set_defaults(fn=trecho)
    x = s.add_parser("comparar"); x.add_argument("pastas", nargs="+"); x.set_defaults(fn=comparar)
    x = s.add_parser("virada"); x.add_argument("video"); x.add_argument("t", type=float); x.add_argument("--saida", required=True); x.set_defaults(fn=virada)
    x = s.add_parser("provas"); x.add_argument("json"); x.add_argument("--videos", required=True); x.add_argument("--saida", required=True); x.set_defaults(fn=provas)
    x = s.add_parser("audio"); x.add_argument("pasta"); x.add_argument("--copy"); x.add_argument("--trecho", nargs=2, type=float); x.set_defaults(fn=audio)
    x = s.add_parser("marca"); x.add_argument("video"); x.add_argument("--saida", required=True); x.set_defaults(fn=marca)
    s.add_parser("teste").set_defaults(fn=teste)
    a = p.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
